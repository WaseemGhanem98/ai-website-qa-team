"""Control-plane worker for the Codex CLI production harness (issue #5). Explicit use only.

It follows ExperimentalProductionWorker's attempt checks: the saved request, a live lease and
the deadline are checked before launch, around every gateway action and before the result is
recorded. The cost on the result comes from the ledger: settled requests at their actual cost
plus any hold that did not settle.
"""

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from benchmark.shop.controls import SHOP_CONTROLS
from src.browser.gateway import Scope
from src.browser.tools import gateway_factory
from src.control_plane.attempts import live_attempt
from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.models import DetectorLabel, Job, Result
from src.control_plane.process_worker import ProcessWorker
from src.control_plane.store import Store
from src.control_plane.worker_diagnostic import WorkerFailure
from src.harnesses.agent import AgentHarness
from src.harnesses.codex_cli import (
    BrokerPolicy,
    CodexBinary,
    LaunchPlan,
    Upstream,
    bundled_catalog,
    codex_catalog,
    codex_prompt,
    gateway_tools,
    launch_codex,
)
from src.harnesses.contracts import Assignment, BrowserTools, HarnessError, Limits, Observation
from src.harnesses.detector_ipc import CART_ASSERTION, CART_OBJECTIVE
from src.harnesses.fake_codex_transport import CART_STEPS
from src.harnesses.team_worker import project_team_result

LABEL: DetectorLabel = "Codex CLI: OpenAI gpt-5.4-mini"


@dataclass(frozen=True)
class CodexReceipt:
    """What the supervisor recorded about one Codex attempt. No raw CLI output."""

    attempt: int
    session_id: str | None
    requests: int
    holds: tuple[str, ...]
    exit_code: int | None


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


class CodexProductionWorker(ProcessWorker):
    name = "production-codex"

    def __init__(
        self,
        *,
        store: Store,
        origin: str,
        artifacts: Path,
        binary: CodexBinary,
        upstream: Upstream,
        ledger: BudgetLedger,
        account_for: Callable[[Job], Account],
        max_requests: int = 12,
    ):
        super().__init__(self.name, factory="unused:unused", config={}, artifacts=artifacts)
        self._store = store
        self._scope = Scope(origin=origin)
        self._binary = binary
        self._upstream = upstream
        self._ledger = ledger
        self._account_for = account_for
        self._max_requests = max_requests
        self._catalog = codex_catalog(bundled_catalog(binary))
        self._states: dict[str, str] = {}
        self._receipts: dict[str, CodexReceipt] = {}
        self._codes: dict[str, str] = {}

    async def _start_attempt(self, task: Job) -> Result:
        if (
            task.request.journey != "cart"
            or task.request.target_url != self._scope.origin
            or task.request.timeout_seconds > 120
        ):
            raise HarnessError("codex_task_scope")
        record = self._store.watch(task.id)
        if task.request != record.job.request:
            raise HarnessError("codex_task_scope")
        attempt = next(
            (
                row
                for row in record.attempts
                if row.number == task.attempt and row.worker == self.name
            ),
            None,
        )
        if attempt is None:
            raise HarnessError("codex_attempt_stale")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + task.request.timeout_seconds

        def authorize() -> None:
            if loop.time() >= deadline:
                raise TimeoutError("codex_attempt_deadline")
            with self._store.connect() as db:
                if not live_attempt(db, attempt, time.time()):
                    raise HarnessError("codex_attempt_stale")

        authorize()
        account = self._account_for(task)
        tools = gateway_tools(CART_STEPS, (CART_ASSERTION,))
        plan = LaunchPlan(
            binary=self._binary,
            catalog=self._catalog,
            prompt=codex_prompt(CART_OBJECTIVE),
            tools=tools,
        )
        policy = BrokerPolicy(
            ledger=self._ledger,
            account=account,
            attempt=attempt,
            tools=frozenset(str(tool["name"]) for tool in tools),
            max_requests=self._max_requests,
        )
        self._states[task.id] = "running"
        self._receipts.pop(task.id, None)
        self._codes.pop(task.id, None)
        session = None
        try:
            async with asyncio.timeout_at(deadline):
                async with launch_codex(plan, self._upstream, policy, authorize) as session:
                    gateway = gateway_factory(
                        scope=self._scope,
                        artifacts=self.artifacts,
                        controls={name: SHOP_CONTROLS["cart"][name] for name in CART_STEPS},
                        secrets={},
                        isolate_network=True,
                    )

                    @asynccontextmanager
                    async def browser(assignment: Assignment) -> AsyncIterator[BrowserTools]:
                        async with gateway(assignment) as tools_:
                            yield _LeasedBrowser(tools_, authorize)

                    harness = AgentHarness(
                        model=session,
                        browser=browser,
                        origin=self._scope.origin,
                        controls=CART_STEPS,
                        limits=Limits(turns=10, actions=8),
                        trace_root=self.artifacts,
                        assertion_properties=(CART_ASSERTION,),
                    )
                    result = await harness.run(
                        Assignment(
                            job_id=UUID(task.id),
                            attempt=task.attempt,
                            origin=self._scope.origin,
                            objective=CART_OBJECTIVE,
                            timeout_seconds=max(deadline - loop.time(), 0.001),
                        )
                    )
                    await session.finish()
                authorize()
                usage = self._ledger.job_usage(account)
                projected = project_team_result(task, result, self.artifacts)
                projected.detector_label = LABEL
                projected.cost_microusd = usage.settled_microusd + usage.uncertain_microusd
                projected.input_tokens = usage.input_tokens
                projected.output_tokens = usage.output_tokens
        except asyncio.CancelledError:
            self._states[task.id] = "cancelled"
            raise
        except TimeoutError:
            self._states[task.id] = "timed_out"
            raise
        except (HarnessError, WorkerFailure) as error:
            self._states[task.id] = "failed"
            self._codes[task.id] = str(error)
            raise
        finally:
            if session is not None:
                self._receipts[task.id] = CodexReceipt(
                    attempt=task.attempt,
                    session_id=session.monitor.session_id,
                    requests=session.broker.requests,
                    holds=tuple(session.broker.holds),
                    exit_code=session.process.returncode,
                )
        self._states[task.id] = "completed"
        return projected

    async def status(self, job_id: str) -> str:
        return self._states.get(job_id, "unknown")

    async def resume(self, job_id: str) -> None:
        # A Codex attempt is never resumed: an interrupted request may already have cost money.
        raise HarnessError("codex_resume_refused")

    def receipt(self, job_id: str) -> CodexReceipt | None:
        return self._receipts.get(job_id)

    def failure_code(self, job_id: str) -> str | None:
        return self._codes.get(job_id)
