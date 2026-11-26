"""Provider-neutral lifecycle and V1 result boundary for an injected offline backend."""

import asyncio
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from pydantic import Field, ValidationError

from src.control_plane.models import Job, JobRequest, Result
from src.harnesses.contracts import HarnessError, Strict


@dataclass(frozen=True)
class ProductionRequest:
    job_id: UUID
    attempt: int
    journey: Literal["login"]
    timeout_seconds: float


@dataclass(frozen=True)
class Evidence:
    """Material resolved by the trusted caller for this attempt."""

    expected: str
    observed: str
    steps: tuple[str, ...]
    artifact: str


class Completion(Strict):
    session_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,96}$")
    outcome: Literal["passed", "bug_candidate"]
    evidence_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,96}$")
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost_microusd: int = Field(ge=0)


class BackendSession(Protocol):
    async def wait(self) -> object: ...


type BackendFactory = Callable[[ProductionRequest], AbstractAsyncContextManager[BackendSession]]
type EvidenceResolver = Callable[[ProductionRequest, str], Evidence | None]


class ProductionWorker:
    """Normalize an offline session result. Live transport is intentionally not registered."""

    name = "production-harness-prep"

    def __init__(self, *, origin: str, backend: BackendFactory, resolve_evidence: EvidenceResolver):
        self.origin = JobRequest(target_url=origin, authorized=True).target_url
        self._backend = backend
        self._resolve = resolve_evidence
        self._active: dict[str, asyncio.Task[object]] = {}
        self._status: dict[str, str] = {}
        self._receipts: dict[str, Completion] = {}

    async def start(self, task: Job) -> Result:
        if task.request.target_url != self.origin:
            raise HarnessError("target_out_of_scope")
        if task.request.journey != "login":
            raise HarnessError("production_journey_unsupported")
        if task.id in self._active:
            raise HarnessError("attempt_already_running")
        current = asyncio.current_task()
        assert current is not None
        self._active[task.id] = current
        self._status[task.id] = "running"
        self._receipts.pop(task.id, None)
        try:
            request = ProductionRequest(
                UUID(task.id), task.attempt, task.request.journey, task.request.timeout_seconds
            )
            clock = asyncio.get_running_loop()
            deadline = clock.time() + request.timeout_seconds
            async with asyncio.timeout_at(deadline) as timer:
                async with self._backend(request) as session:
                    raw = await session.wait()
            if timer.expired() or clock.time() >= deadline:
                raise TimeoutError("production_deadline")
            if current.cancelling():
                raise asyncio.CancelledError
            try:
                completion = Completion.model_validate(raw)
            except ValidationError:
                raise HarnessError("invalid_production_completion") from None
            if completion.cost_microusd:
                raise HarnessError("v1_result_requires_zero_cost")
            evidence = self._resolve(request, completion.evidence_id)
            if evidence is None:
                raise HarnessError("production_evidence_unavailable")
            result = Result(
                outcome=completion.outcome,
                expected=evidence.expected,
                observed=evidence.observed,
                reproduction_steps=list(evidence.steps),
                severity="high" if completion.outcome == "bug_candidate" else "none",
                artifacts=[evidence.artifact],
                input_tokens=completion.input_tokens,
                output_tokens=completion.output_tokens,
            )
        except asyncio.CancelledError:
            self._status[task.id] = "cancelled"
            raise
        except TimeoutError:
            self._status[task.id] = "timed_out"
            raise
        except HarnessError:
            self._status[task.id] = "failed"
            raise
        except Exception:
            self._status[task.id] = "failed"
            raise HarnessError("production_backend_failed") from None
        else:
            self._receipts[task.id] = completion
            self._status[task.id] = "completed"
            return result
        finally:
            self._active.pop(task.id, None)

    async def cancel(self, job_id: str) -> None:
        task = self._active.get(job_id)
        if task is not None and not task.cancelling():
            task.cancel()

    async def resume(self, job_id: str) -> None:
        if job_id in self._active:
            raise HarnessError("attempt_already_running")
        self._receipts.pop(job_id, None)
        self._status[job_id] = "ready_to_restart"

    async def status(self, job_id: str) -> str:
        return self._status.get(job_id, "unknown")

    def receipt(self, job_id: str) -> Completion | None:
        return self._receipts.get(job_id)
