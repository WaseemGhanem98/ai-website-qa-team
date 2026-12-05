"""Operator-composed isolated workers. No default API registration.

Each attempt runs a fresh detector under bubblewrap. The detector holds no credential: it
reaches the model and the browser only through a broker in this, the supervisor's, process.
The Cart workers run the original isolated Cart attempt with a mock or an external broker.
`IsolatedEvaluationWorker` runs any of the evaluation's journeys with the live model.
"""

import json
import subprocess
import sys
import sysconfig
from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from uuid import UUID

import httpx

from benchmark.shop.controls import SHOP_CONTROLS
from benchmark.shop.detector import SECRETS
from src.browser.gateway import Scope
from src.browser.tools import GatewayTools, gateway_factory
from src.control_plane.attempts import Attempt
from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.isolated_journey import (
    IsolatedJourney,
    cart_journey,
    evaluation_journey,
)
from src.control_plane.mock_broker import AttemptBroker, CartAttemptBroker, MockAttemptBroker
from src.control_plane.model_run import ModelRunApproval
from src.control_plane.models import DetectorLabel, Job, Result
from src.control_plane.process_worker import ProcessWorker
from src.control_plane.store import Store
from src.control_plane.worker_diagnostic import WorkerFailure
from src.harnesses.brokered_openai_model import BrokeredOpenAIModel
from src.harnesses.budgeted_model import BudgetedModel
from src.harnesses.contracts import Assignment, Pricing
from src.harnesses.detector_ipc import DetectorConfig, Endpoint
from src.harnesses.live_openai import LiveOpenAIModel
from src.harnesses.live_shop import TENANT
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
        # x86_64 Ubuntu has /usr/lib64. arm64 Ubuntu has none, and reaches its loader through
        # this symlink outside the multiarch directory. Each is mounted only where it exists.
        "--ro-bind-try",
        "/usr/lib64",
        "/usr/lib64",
        "--ro-bind-try",
        "/usr/lib/ld-linux-aarch64.so.1",
        "/usr/lib/ld-linux-aarch64.so.1",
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


def project_runtime(destination: Path) -> Path:
    """Stage only the detector's code. Neither the broker nor the benchmark tree is mounted."""
    checkout = Path(__file__).resolve().parents[2]
    for source in _RUNTIME:
        target = destination / source
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(checkout / source, target)
    return destination


def detector_config(
    endpoint: Endpoint, journey: IsolatedJourney, assignment: Assignment, pricing: Pricing
) -> DetectorConfig:
    """What the sandboxed detector is told: its endpoint, journey, limits and nothing else."""
    return DetectorConfig(
        job=endpoint.job,
        run=endpoint.run,
        attempt=endpoint.attempt,
        token=endpoint.token,
        origin=assignment.origin,
        objective=journey.objective,
        controls=journey.controls,
        assertions=journey.assertions,
        turns=journey.max_turns,
        actions=journey.max_actions,
        seconds=assignment.timeout_seconds,
        max_input_tokens=pricing.max_input_tokens,
        max_output_tokens=pricing.max_output_tokens,
    )


def detector_command(code: Path, config: Path, socket: Path) -> list[str]:
    """The sandbox plus exactly three capability mounts: code, config and the broker socket."""
    return [
        *detector_sandbox_command(),
        "--ro-bind",
        str(code),
        "/app",
        "--ro-bind",
        str(config),
        "/config",
        "--ro-bind",
        str(socket),
        "/broker",
        detector_python(),
        "-SP",
        "-m",
        "src.harnesses.detector_entry",
    ]


def _record_failure(trace: Path, code: str | None) -> None:
    """The broker's reason, written by the supervisor where the evaluation looks for it."""
    if code is None:
        return
    trace.parent.mkdir(parents=True, exist_ok=True)
    with trace.open("x", encoding="utf-8") as record:
        record.write(json.dumps({"event": "failed", "code": code}) + "\n")


class _IsolatedWorker(ProcessWorker):
    """One sandboxed detector per attempt, driven only through a supervisor-side broker."""

    detector_label: DetectorLabel | None = None
    _scope_denied = "isolated_scope_denied"

    def __init__(
        self,
        name: str,
        *,
        store: Store,
        origin: str,
        artifacts: Path,
        secrets: Mapping[str, str] | None = None,
    ):
        # The sandbox's entry point takes no process config: nothing here reaches it.
        super().__init__(
            name,
            factory="src.harnesses.detector_entry:main",
            config={},
            artifacts=artifacts,
        )
        self.store = store
        self.scope = Scope(origin=origin)
        self._secrets = dict(secrets or {})

    def _journey(self, task: Job) -> IsolatedJourney:
        """The journey this worker may run for `task`. Raises for anything out of scope."""
        raise NotImplementedError

    def _approval(self, attempt: Attempt) -> ModelRunApproval | None:
        return None

    def _make_broker(
        self,
        task: Job,
        attempt: Attempt,
        journey: IsolatedJourney,
        browser: GatewayTools,
        seconds: float,
        approval: ModelRunApproval | None,
    ) -> AttemptBroker:
        raise NotImplementedError

    def _browser_factory(
        self, journey: IsolatedJourney
    ) -> Callable[[Assignment], AbstractAsyncContextManager[GatewayTools]]:
        return gateway_factory(
            scope=self.scope,
            artifacts=self.artifacts,
            secrets=self._secrets,
            controls=journey.shop_controls(),
            isolate_network=True,
        )

    async def _start_attempt(self, task: Job) -> Result:
        journey = self._journey(task)
        (attempt,) = self.store.watch(task.id).attempts
        if attempt.worker != self.name:
            raise ValueError(self._scope_denied)
        approval = self._approval(attempt)
        assignment = Assignment(
            job_id=UUID(task.id),
            attempt=task.attempt,
            origin=self.scope.origin,
            objective=journey.objective,
            timeout_seconds=task.request.timeout_seconds,
        )
        trace = self.artifacts / task.id / str(task.attempt) / "agent.jsonl"
        with TemporaryDirectory(prefix="qa-iso-") as directory:
            scratch = Path(directory)
            code = project_runtime(scratch / "code")
            async with self._browser_factory(journey)(assignment) as browser:
                broker = self._make_broker(
                    task, attempt, journey, browser, assignment.timeout_seconds, approval
                )
                async with broker.listen(scratch / "socket") as endpoint:
                    config = scratch / "config"
                    config.write_text(
                        detector_config(
                            endpoint, journey, assignment, broker.model.pricing
                        ).model_dump_json()
                    )
                    try:
                        await self._run_process(*detector_command(code, config, endpoint.path))
                    except WorkerFailure:
                        _record_failure(trace, broker.failure_code())
                        raise
            if not broker.completed:
                _record_failure(trace, broker.failure_code())
            result = project_team_result(task, broker.attempt_result(trace), self.artifacts)
        result.detector_label = self.detector_label
        return result

    async def resume(self, job_id: str) -> None:
        raise ValueError("isolated_mock_retry_disabled")


class _IsolatedCartWorker(_IsolatedWorker):
    _scope_denied = "isolated_cart_scope_denied"

    def __init__(
        self,
        name: str,
        *,
        store: Store,
        ledger: BudgetLedger,
        account: Account,
        origin: str,
        artifacts: Path,
        approval_for: Callable[[Attempt], ModelRunApproval] | None,
    ):
        super().__init__(name, store=store, origin=origin, artifacts=artifacts)
        self.ledger = ledger
        self.account = account
        self._approval_for = approval_for
        self._controls = SHOP_CONTROLS["cart"]

    def _journey(self, task: Job) -> IsolatedJourney:
        if (
            task.attempt != 1
            or task.id != self.account.job
            or task.request.journey != "cart"
            or task.request.target_url != self.scope.origin
            or task.request.timeout_seconds > 60
        ):
            raise ValueError("isolated_cart_scope_denied")
        return cart_journey(tuple(self._controls))

    def _approval(self, attempt: Attempt) -> ModelRunApproval | None:
        return self._approval_for(attempt) if self._approval_for else None

    def _make_broker(
        self,
        task: Job,
        attempt: Attempt,
        journey: IsolatedJourney,
        browser: GatewayTools,
        seconds: float,
        approval: ModelRunApproval | None,
    ) -> CartAttemptBroker:
        return self._cart_broker(attempt, browser, seconds, approval)

    def _cart_broker(
        self,
        attempt: Attempt,
        browser: GatewayTools,
        seconds: float,
        approval: ModelRunApproval | None,
    ) -> CartAttemptBroker:
        raise NotImplementedError


class IsolatedCartWorker(_IsolatedCartWorker):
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
            store=store,
            ledger=ledger,
            account=account,
            origin=origin,
            artifacts=artifacts,
            approval_for=approval_for,
        )
        self._transport = transport
        self._credential = credential

    def _cart_broker(
        self,
        attempt: Attempt,
        browser: GatewayTools,
        seconds: float,
        approval: ModelRunApproval | None,
    ) -> MockAttemptBroker:
        return MockAttemptBroker(
            store=self.store,
            ledger=self.ledger,
            account=self.account,
            attempt=attempt,
            controls=tuple(self._controls),
            browser=browser,
            transport=self._transport,
            credential=self._credential,
            seconds=seconds,
            approval=approval,
        )


class BrokeredCartWorker(_IsolatedCartWorker):
    """Explicit trusted composition with an external, receipt-gated broker."""

    def __init__(
        self,
        *,
        store: Store,
        ledger: BudgetLedger,
        account: Account,
        origin: str,
        artifacts: Path,
        model: BrokeredOpenAIModel,
        approval_for: Callable[[Attempt], ModelRunApproval],
    ):
        super().__init__(
            "isolated-brokered-cart",
            store=store,
            ledger=ledger,
            account=account,
            origin=origin,
            artifacts=artifacts,
            approval_for=approval_for,
        )
        self._model = model
        self._controls = {
            name: self._controls[name]
            for name in ("find_ceramic_mug", "add_ceramic_mug", "set_mug_quantity_two")
        }

    def _cart_broker(
        self,
        attempt: Attempt,
        browser: GatewayTools,
        seconds: float,
        approval: ModelRunApproval | None,
    ) -> CartAttemptBroker:
        if approval is None:
            raise ValueError("brokered_cart_approval_required")
        return CartAttemptBroker(
            store=self.store,
            ledger=self.ledger,
            account=self.account,
            attempt=attempt,
            controls=tuple(self._controls),
            browser=browser,
            seconds=seconds,
            approval=approval,
            model=BudgetedModel(
                self._model,
                self.ledger,
                self.account,
                self._model.rate_card,
                attempt=attempt,
                approval=approval,
                broker_receipts=self._model.receipts,
            ),
        )


class IsolatedEvaluationWorker(_IsolatedWorker):
    """One journey of the AI-model evaluation, with the detector under bubblewrap.

    The supervisor holds `model`, which read the provider key in this process. The sandboxed
    detector gets no key, no key path and no environment: only its code, a config naming its
    journey and limits, and one socket to the broker. The broker composes each prompt from the
    journey's test plan, reserves the call in the run's ledger before sending it and settles
    it after, exactly as the in-process live worker does (`live_shop.live_factory`). On
    `credit_basis="replay_assertion"` it offers the journey's public properties, as that
    worker does on the same basis.
    """

    detector_label: DetectorLabel | None = "AI model: OpenAI gpt-5.4-mini"

    def __init__(
        self,
        *,
        store: Store,
        ledger: BudgetLedger,
        origin: str,
        artifacts: Path,
        model: LiveOpenAIModel,
        job_cap: int,
        run_cap: int,
        credit_basis: str = "journey_oracle",
    ):
        if not 0 < job_cap <= run_cap:
            raise ValueError("invalid_ai_caps")
        if credit_basis not in {"journey_oracle", "replay_assertion"}:
            raise ValueError("invalid_credit_basis")
        super().__init__(
            "isolated-ai-model", store=store, origin=origin, artifacts=artifacts, secrets=SECRETS
        )
        self.ledger = ledger
        self._model = model
        self._job_cap = job_cap
        self._run_cap = run_cap
        # On replay_assertion the broker offers the journey's public properties.
        self._credit_basis = credit_basis

    def _journey(self, task: Job) -> IsolatedJourney:
        journey = evaluation_journey(task.request.journey, self._credit_basis)
        if (
            task.attempt != 1
            or task.request.target_url != self.scope.origin
            or task.request.timeout_seconds > journey.max_seconds
        ):
            raise ValueError("isolated_scope_denied")
        return journey

    def _make_broker(
        self,
        task: Job,
        attempt: Attempt,
        journey: IsolatedJourney,
        browser: GatewayTools,
        seconds: float,
        approval: ModelRunApproval | None,
    ) -> AttemptBroker:
        # The account the in-process live worker uses, so the evaluation reads the same spend.
        # The run's ledger is its own file, so these holds are not bound to the job store's
        # attempt lease; the broker checks the lease itself before and after every call.
        account = Account(TENANT, task.id, f"live-{self._run_cap}")
        self.ledger.configure(account, job_cap=self._job_cap, run_cap=self._run_cap)
        return AttemptBroker(
            store=self.store,
            account=account,
            attempt=attempt,
            journey=journey,
            browser=browser,
            model=BudgetedModel(self._model, self.ledger, account, self._model.rate_card),
            seconds=seconds,
            cost_limit_microusd=self._job_cap,
        )
