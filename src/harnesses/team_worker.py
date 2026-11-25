"""Project team harness results onto the V2 supervisor and verifier contracts."""

import asyncio
from collections.abc import Callable
from pathlib import Path
from uuid import UUID

from src.control_plane.evidence import EvidenceError, attempt_file
from src.control_plane.models import DetectorLabel, Finding, Job, Result
from src.harnesses.agent import AgentHarness
from src.harnesses.contracts import Assignment, AttemptResult, HarnessError
from src.verification.candidates import CandidateError, candidate_from_evidence


class TeamAgentWorker:
    name = "team-agent"

    def __init__(
        self,
        harness: AgentHarness | Callable[[Job], AgentHarness],
        *,
        gateway_artifacts: Path | None = None,
        detector_label: DetectorLabel | None = None,
    ):
        if gateway_artifacts is None and (
            callable(harness) or harness.model.pricing.reservation or harness.limits.cost_microusd
        ):
            raise ValueError("v1_result_requires_zero_cost")
        self.harness = harness
        self._detector_label = detector_label
        self._gateway_artifacts = gateway_artifacts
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
            harness = self.harness(task) if callable(self.harness) else self.harness
            result = await harness.run(
                Assignment(
                    job_id=UUID(task.id),
                    attempt=task.attempt,
                    origin=task.request.target_url,
                    objective={
                        "login": "Exercise login with the preauthorized test account.",
                        "search": "Exercise search and inspect the results.",
                        "cart": "Exercise the cart and inspect totals and quantities.",
                    }[task.request.journey],
                    timeout_seconds=task.request.timeout_seconds,
                )
            )
            projected = project_team_result(task, result, self._gateway_artifacts)
            projected.detector_label = self._detector_label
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


def project_team_result(task: Job, result: AttemptResult, root: Path | None) -> Result:
    artifacts = [result.evidence_ref, result.trace_ref]
    findings: list[Finding] = []
    if root is not None:
        try:
            screenshot, trace = _checked_artifacts(root, task, result)
            artifacts = [str(screenshot), str(trace)]
        except (CandidateError, EvidenceError):
            raise HarnessError("invalid_team_evidence") from None
        if result.outcome == "bug_candidate":
            findings.append(
                Finding(
                    finding_id="f1",
                    journey=task.request.journey,
                    title=f"{task.request.journey.capitalize()} candidate",
                    claim=result.observed[:500],
                    evidence_ref=result.evidence_ref,
                    assertion=result.assertion,
                )
            )
    elif result.cost_microusd:
        raise HarnessError("v1_result_requires_zero_cost")
    return Result(
        journey=task.request.journey,
        outcome=result.outcome,
        expected=result.expected,
        observed=result.observed,
        reproduction_steps=list(result.steps),
        severity="high" if findings or result.outcome == "bug_candidate" else "none",
        artifacts=artifacts,
        findings=findings,
        cost_microusd=result.cost_microusd,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
    )


def _checked_artifacts(root: Path, task: Job, result: AttemptResult) -> tuple[Path, Path]:
    candidate = candidate_from_evidence(
        artifacts=root,
        job_id=task.id,
        attempt=task.attempt,
        finding_id="f1",
        journey=task.request.journey,
        title="Team harness evidence",
        claim=result.observed[:500],
        evidence_ref=result.evidence_ref,
    )
    shot = attempt_file(root, task.id, task.attempt, root / candidate.evidence[0].path)
    trace = attempt_file(root, task.id, task.attempt, Path(result.trace_ref))
    if trace != root.resolve() / task.id / str(task.attempt) / "agent.jsonl":
        raise EvidenceError("invalid_agent_trace")
    return shot, trace
