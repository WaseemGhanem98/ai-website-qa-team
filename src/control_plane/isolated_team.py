"""Operator-composed mock Cart worker. No API registration or real transport is exposed."""

import json
import subprocess
import sys
import sysconfig
from collections.abc import Callable
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from uuid import UUID

import httpx

from benchmark.shop.controls import SHOP_CONTROLS
from src.browser.gateway import Scope
from src.browser.tools import gateway_factory
from src.control_plane.attempts import Attempt
from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.mock_broker import MockAttemptBroker
from src.control_plane.model_run import ModelRunApproval
from src.control_plane.models import Job, Result
from src.control_plane.process_worker import ProcessWorker
from src.control_plane.store import Store
from src.harnesses.contracts import Assignment
from src.harnesses.detector_ipc import CART_OBJECTIVE
from src.harnesses.team_worker import project_team_result

_RUNTIME = (
    "src/control_plane/attempts.py",
    "src/control_plane/budget.py",
    "src/control_plane/models.py",
    "src/control_plane/policy_db.py",
    "src/harnesses/agent.py",
    "src/harnesses/budgeted_model.py",
    "src/harnesses/contracts.py",
    "src/harnesses/detector_entry.py",
    "src/harnesses/detector_ipc.py",
)
_BWRAP = "/usr/bin/bwrap"


def detector_sandbox_command() -> list[str]:
    """Only a runtime and a fresh filesystem. The caller supplies explicit capability mounts."""
    purelib = Path(sysconfig.get_path("purelib"))
    packages = (
        "pydantic",
        "pydantic_core",
        "annotated_types",
        "typing_inspection",
        "typing_extensions.py",
    )
    package_mounts = [
        entry
        for name in packages
        for entry in ("--ro-bind", str(purelib / name), f"/packages/{name}")
    ]
    return [
        "/usr/bin/prlimit",
        "--core=0:0",
        "--nofile=64:64",
        "--as=536870912:536870912",
        "--",
        _BWRAP,
        "--unshare-all",
        "--unshare-user",
        "--disable-userns",
        "--assert-userns-disabled",
        "--die-with-parent",
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--size",
        "8388608",
        "--tmpfs",
        "/tmp",
        "--ro-bind",
        sys.base_prefix,
        "/runtime",
        "--ro-bind",
        f"/usr/lib/{sysconfig.get_config_var('MULTIARCH')}",
        f"/usr/lib/{sysconfig.get_config_var('MULTIARCH')}",
        "--ro-bind",
        "/usr/lib64",
        "/usr/lib64",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        *package_mounts,
        "--setenv",
        "PYTHONPATH",
        "/app:/packages",
        "--setenv",
        "PYTHONDONTWRITEBYTECODE",
        "1",
        "--setenv",
        "HOME",
        "/tmp",
    ]


def detector_python() -> str:
    return f"/runtime/bin/python{sys.version_info.major}.{sys.version_info.minor}"


def detector_sandbox_available() -> bool:
    try:
        return (
            subprocess.run(
                [*detector_sandbox_command(), detector_python(), "-SP", "-c", "pass"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            ).returncode
            == 0
        )
    except (OSError, subprocess.TimeoutExpired):
        return False


class IsolatedCartWorker(ProcessWorker):
    def __init__(
        self,
        *,
        store: Store,
        ledger: BudgetLedger,
        account: Account,
        origin: str,
        artifacts: Path,
        transport: httpx.MockTransport,
        credential: str,
        approval_for: Callable[[Attempt], ModelRunApproval] | None = None,
    ):
        if not isinstance(transport, httpx.MockTransport):
            raise ValueError("mock_transport_required")
        super().__init__(
            "isolated-mock-cart",
            factory="src.harnesses.detector_entry:main",
            config={},
            artifacts=artifacts,
        )
        self.store = store
        self.ledger = ledger
        self.account = account
        self.scope = Scope(origin=origin)
        self._transport = transport
        self._credential = credential
        self._approval_for = approval_for

    async def _start_attempt(self, task: Job) -> Result:
        if (
            task.attempt != 1
            or task.id != self.account.job
            or task.request.journey != "cart"
            or task.request.target_url != self.scope.origin
            or task.request.timeout_seconds > 60
        ):
            raise ValueError("isolated_cart_scope_denied")
        (attempt,) = self.store.watch(task.id).attempts
        if attempt.worker != self.name:
            raise ValueError("isolated_cart_scope_denied")
        approval = self._approval_for(attempt) if self._approval_for else None
        controls = SHOP_CONTROLS["cart"]
        browser_factory = gateway_factory(
            scope=self.scope,
            artifacts=self.artifacts,
            secrets={},
            controls=controls,
            isolate_network=True,
        )
        assignment = Assignment(
            job_id=UUID(task.id),
            attempt=task.attempt,
            origin=self.scope.origin,
            objective=CART_OBJECTIVE,
            timeout_seconds=task.request.timeout_seconds,
        )
        with TemporaryDirectory(prefix="qa-iso-") as directory:
            scratch = Path(directory)
            # Stage only detector code. Neither the broker nor the benchmark tree is mounted.
            checkout = Path(__file__).resolve().parents[2]
            projected = scratch / "code"
            for source in _RUNTIME:
                destination = projected / source
                destination.parent.mkdir(parents=True, exist_ok=True)
                copyfile(checkout / source, destination)
            async with browser_factory(assignment) as browser:
                broker = MockAttemptBroker(
                    store=self.store,
                    ledger=self.ledger,
                    account=self.account,
                    attempt=attempt,
                    controls=tuple(controls),
                    browser=browser,
                    transport=self._transport,
                    credential=self._credential,
                    seconds=assignment.timeout_seconds,
                    approval=approval,
                )
                async with broker.listen(scratch / "socket") as endpoint:
                    config = scratch / "config"
                    config.write_text(
                        json.dumps(
                            {
                                "job": endpoint.job,
                                "run": endpoint.run,
                                "attempt": endpoint.attempt,
                                "token": endpoint.token,
                                "origin": assignment.origin,
                                "controls": list(controls),
                                "seconds": assignment.timeout_seconds,
                            }
                        )
                    )
                    await self._run_process(
                        *detector_sandbox_command(),
                        "--ro-bind",
                        str(projected),
                        "/app",
                        "--ro-bind",
                        str(config),
                        "/config",
                        "--ro-bind",
                        str(endpoint.path),
                        "/broker",
                        detector_python(),
                        "-SP",
                        "-m",
                        "src.harnesses.detector_entry",
                    )
            trace = self.artifacts / task.id / str(task.attempt) / "agent.jsonl"
            return project_team_result(task, broker.attempt_result(trace), self.artifacts)

    async def resume(self, job_id: str) -> None:
        raise ValueError("isolated_mock_retry_disabled")
