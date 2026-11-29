import sqlite3
from dataclasses import dataclass
from enum import StrEnum

from src.control_plane.models import Job, Result, State


@dataclass(frozen=True)
class Attempt:
    job_id: str
    number: int
    worker: str
    owner: str
    state: State
    started_at: float
    lease_until: float
    finished_at: float | None
    stopped_at: float | None
    error_code: str | None
    result: Result | None


def live_attempt(db: sqlite3.Connection, attempt: Attempt, now: float) -> bool:
    return (
        db.execute(
            """SELECT 1 FROM attempts AS a JOIN jobs AS j ON j.id = a.job_id
           WHERE a.job_id = ? AND a.number = ? AND a.owner = ? AND a.worker = ?
             AND a.state = ? AND a.lease_until > ?
             AND j.attempt = a.number AND j.worker = a.worker AND j.state = ?""",
            (
                attempt.job_id,
                attempt.number,
                attempt.owner,
                attempt.worker,
                State.RUNNING,
                now,
                State.RUNNING,
            ),
        ).fetchone()
        is not None
    )


class Outcome(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INCONCLUSIVE = "inconclusive"


@dataclass(frozen=True)
class TaskRecord:
    job: Job
    attempts: tuple[Attempt, ...]

    @property
    def outcome(self) -> Outcome:
        if self.job.state == State.CANCELLED:
            return Outcome.CANCELLED
        if self.job.state == State.COMPLETED:
            return Outcome.SUCCEEDED
        if self.job.state == State.TIMED_OUT or self.job.error_code == "lease_expired":
            return Outcome.INCONCLUSIVE
        return Outcome(self.job.state.lower())


@dataclass(frozen=True)
class Batch:
    id: str
    tasks: tuple[TaskRecord, ...]

    @property
    def done(self) -> bool:
        return all(task.outcome not in {Outcome.PENDING, Outcome.RUNNING} for task in self.tasks)
