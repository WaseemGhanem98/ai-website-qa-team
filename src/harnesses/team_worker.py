"""Zero-cost compatibility bridge for the existing Login Worker and Result."""

import asyncio
from uuid import UUID

from src.control_plane.models import Job, Result
from src.harnesses.agent import AgentHarness
from src.harnesses.contracts import Assignment, HarnessError


class TeamAgentWorker:
    name = "team-agent-login"

    def __init__(self, harness: AgentHarness):
        if harness.model.pricing.reservation or harness.limits.cost_microusd:
            raise ValueError("v1_result_requires_zero_cost")
        self.harness = harness
        self._active: dict[str, asyncio.Task[object]] = {}
        self._states: dict[str, str] = {}

    async def start(self, task: Job) -> Result:
        if task.id in self._active:
            raise HarnessError("attempt_already_running")
        current = asyncio.current_task()
        assert current is not None
        self._active[task.id] = current
        self._states[task.id] = "running"
        try:
            result = await self.harness.run(
                Assignment(
                    job_id=UUID(task.id),
                    attempt=task.attempt,
                    origin=task.request.target_url,
                    objective="Exercise login with the preauthorized test account. Expect access.",
                    timeout_seconds=task.request.timeout_seconds,
                )
            )
            if result.cost_microusd:
                raise HarnessError("v1_result_requires_zero_cost")
            projected = Result(
                outcome=result.outcome,
                expected=result.expected,
                observed=result.observed,
                reproduction_steps=list(result.steps),
                severity="high" if result.outcome == "bug_candidate" else "none",
                artifacts=[result.evidence_ref, result.trace_ref],
            )
        except asyncio.CancelledError:
            self._states[task.id] = "cancelled"
            raise
        except TimeoutError:
            self._states[task.id] = "timed_out"
            raise
        except Exception:
            self._states[task.id] = "failed"
            raise
        else:
            self._states[task.id] = "completed"
            return projected
        finally:
            self._active.pop(task.id, None)

    async def status(self, job_id: str) -> str:
        return self._states.get(job_id, "unknown")

    async def cancel(self, job_id: str) -> None:
        task = self._active.get(job_id)
        if task is not None and not task.cancelling():
            task.cancel()

    async def resume(self, job_id: str) -> None:
        if job_id in self._active:
            raise HarnessError("attempt_already_running")
        self._states[job_id] = "ready_to_restart"
