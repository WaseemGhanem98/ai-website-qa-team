"""Opt-in Cart prototype that runs the bundled fake inside the existing detector sandbox."""

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

from benchmark.shop.controls import SHOP_CONTROLS
from src.browser.gateway import Scope
from src.browser.tools import gateway_factory
from src.control_plane.attempts import live_attempt
from src.control_plane.models import Job, Result
from src.control_plane.process_worker import ProcessWorker
from src.control_plane.store import Store
from src.harnesses.agent import AgentHarness
from src.harnesses.contracts import Assignment, BrowserTools, HarnessError, Limits, Observation
from src.harnesses.detector_ipc import CART_ASSERTION, CART_OBJECTIVE
from src.harnesses.fake_codex_transport import (
    CART_REPORT as CART_REPORT,
)
from src.harnesses.fake_codex_transport import (
    CART_STEPS as CART_STEPS,
)
from src.harnesses.fake_codex_transport import (
    FAKE_SCRIPT as FAKE_SCRIPT,
)
from src.harnesses.fake_codex_transport import (
    ExecutionIdentity,
    launch_fake,
)
from src.harnesses.fake_codex_transport import (
    FakeExecutable as FakeExecutable,
)
from src.harnesses.fake_codex_transport import (
    FakeSession as FakeSession,
)
from src.harnesses.team_worker import project_team_result


@dataclass(frozen=True)
class SyntheticReceipt:
    run: str
    session_id: str
    worker: str
    attempt: int
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class _LeasedBrowser:
    browser: BrowserTools
    authorize: Callable[[], None]

    async def observe(self) -> Observation | dict[str, str | None]:
        self.authorize()
        observation = await self.browser.observe()
        self.authorize()
        return observation

    async def activate(self, control: str) -> Observation | dict[str, str | None]:
        self.authorize()
        observation = await self.browser.activate(control)
        self.authorize()
        return observation


class ExperimentalProductionWorker(ProcessWorker):
    """Explicit synthetic injection only, with no API or default registration."""

    def __init__(self, *, store: Store, origin: str, artifacts: Path, executable: FakeExecutable):
        super().__init__(
            "experimental-fake-codex", factory="unused:unused", config={}, artifacts=artifacts
        )
        if not isinstance(executable, FakeExecutable):
            raise ValueError("fake_executable_required")
        self._store = store
        self._scope = Scope(origin=origin)
        self._executable = executable
        self._run_id = uuid4().hex
        self._states: dict[str, str] = {}
        self._receipts: dict[str, SyntheticReceipt] = {}
        self._uncertain_stop: set[str] = set()

    async def _start_attempt(self, task: Job) -> Result:
        if (
            task.request.journey != "cart"
            or task.request.target_url != self._scope.origin
            or task.request.timeout_seconds > 60
            or task.id in self._uncertain_stop
        ):
            raise HarnessError("fake_task_scope")
        try:
            record = self._store.watch(task.id)
        except KeyError:
            raise HarnessError("fake_attempt_stale") from None
        if task.request != record.job.request:
            raise HarnessError("fake_task_scope")
        attempt = next(
            (
                row
                for row in record.attempts
                if row.number == task.attempt and row.worker == self.name
            ),
            None,
        )
        if attempt is None:
            raise HarnessError("fake_attempt_stale")

        loop = asyncio.get_running_loop()
        deadline = loop.time() + task.request.timeout_seconds

        def authorize() -> None:
            if loop.time() >= deadline:
                raise TimeoutError("fake_attempt_deadline")
            with self._store.connect() as db:
                if not live_attempt(db, attempt, time.time()):
                    raise HarnessError("fake_attempt_stale")

        authorize()
        identity = ExecutionIdentity.create(self._run_id, task.id, task.attempt)
        self._states[task.id] = "running"
        self._receipts.pop(task.id, None)
        try:
            async with asyncio.timeout_at(deadline):
                async with launch_fake(self._executable, identity, authorize) as model:
                    gateway = gateway_factory(
                        scope=self._scope,
                        artifacts=self.artifacts,
                        controls={name: SHOP_CONTROLS["cart"][name] for name in CART_STEPS},
                        secrets={},
                        isolate_network=True,
                    )

                    @asynccontextmanager
                    async def browser(assignment: Assignment) -> AsyncIterator[BrowserTools]:
                        async with gateway(assignment) as tools:
                            yield _LeasedBrowser(tools, authorize)

                    harness = AgentHarness(
                        model=model,
                        browser=browser,
                        origin=self._scope.origin,
                        controls=CART_STEPS,
                        limits=Limits(turns=4, actions=3),
                        trace_root=self.artifacts,
                        assertion_properties=(CART_ASSERTION,),
                    )
                    remaining = deadline - loop.time()
                    if remaining <= 0:
                        raise TimeoutError("fake_attempt_deadline")
                    result = await harness.run(
                        Assignment(
                            job_id=UUID(task.id),
                            attempt=task.attempt,
                            origin=self._scope.origin,
                            objective=CART_OBJECTIVE,
                            timeout_seconds=remaining,
                        )
                    )
                current = asyncio.current_task()
                assert current is not None
                if current.cancelling():
                    raise asyncio.CancelledError
                if loop.time() >= deadline:
                    raise TimeoutError("fake_attempt_deadline")
                authorize()
                projected = project_team_result(task, result, self.artifacts)
                projected.detector_label = "scripted, knows expected values"
                with self._store.connect() as db:
                    db.execute("BEGIN IMMEDIATE")
                    if not live_attempt(db, attempt, time.time()):
                        raise HarnessError("fake_attempt_stale")
                    self._receipts[task.id] = SyntheticReceipt(
                        identity.run,
                        identity.session,
                        identity.worker,
                        identity.attempt,
                        projected.input_tokens,
                        projected.output_tokens,
                    )
        except asyncio.CancelledError:
            self._states[task.id] = "cancelled"
            raise
        except TimeoutError:
            self._states[task.id] = "timed_out"
            raise
        except Exception as error:
            self._states[task.id] = "failed"
            if isinstance(error, HarnessError) and str(error) == "fake_cleanup_unconfirmed":
                self._uncertain_stop.add(task.id)
            raise
        self._states[task.id] = "completed"
        return projected

    async def status(self, job_id: str) -> str:
        return self._states.get(job_id, "unknown")

    async def resume(self, job_id: str) -> None:
        await super().resume(job_id)
        if job_id in self._uncertain_stop:
            raise HarnessError("fake_cleanup_unconfirmed")
        self._receipts.pop(job_id, None)
        self._states[job_id] = "ready_to_restart"

    def receipt(self, job_id: str) -> SyntheticReceipt | None:
        return self._receipts.get(job_id)
