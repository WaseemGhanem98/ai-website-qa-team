import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from src.control_plane.models import Job, JobRequest, Result, State


class Store:
    """SQLite queue with transactional claim. One dispatcher process is supported."""

    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, request TEXT NOT NULL, state TEXT NOT NULL,
                attempt INTEGER NOT NULL DEFAULT 0, worker TEXT, error_code TEXT,
                result TEXT, trace TEXT NOT NULL)""")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def event(name: str) -> dict[str, str]:
        return {"event": name, "utc": datetime.now(UTC).isoformat()}

    def create(self, request: JobRequest) -> Job:
        identifier = uuid.uuid4().hex
        with self.connect() as db:
            db.execute(
                "INSERT INTO jobs (id,request,state,trace) VALUES (?,?,?,?)",
                (
                    identifier,
                    request.model_dump_json(),
                    State.PENDING,
                    json.dumps([self.event("queued")]),
                ),
            )
        return self.get(identifier)

    def get(self, identifier: str) -> Job:
        with self.connect() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise KeyError(identifier)
        return self._job_from_row(row)

    @staticmethod
    def _job_from_row(row: sqlite3.Row) -> Job:
        return Job(
            id=row["id"],
            request=json.loads(row["request"]),
            state=row["state"],
            attempt=row["attempt"],
            worker=row["worker"],
            error_code=row["error_code"],
            result=json.loads(row["result"]) if row["result"] else None,
            trace=json.loads(row["trace"]),
        )

    def claim(self, worker: str) -> Job | None:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM jobs WHERE state=? ORDER BY rowid LIMIT 1", (State.PENDING,)
            ).fetchone()
            if row is None:
                return None
            trace = json.loads(row["trace"]) + [self.event("dispatched")]
            db.execute(
                "UPDATE jobs SET state=?,worker=?,attempt=attempt+1,trace=? WHERE id=?",
                (State.RUNNING, worker, json.dumps(trace), row["id"]),
            )
        return self.get(row["id"])

    def transition(
        self,
        identifier: str,
        state: State,
        *,
        result: Result | None = None,
        error: str | None = None,
        preserve_cancelled: bool = False,
    ) -> Job:
        allowed = {
            State.PENDING: {State.CANCELLED},
            State.RUNNING: {State.COMPLETED, State.FAILED, State.TIMED_OUT, State.CANCELLED},
            State.FAILED: {State.PENDING},
            State.TIMED_OUT: {State.PENDING},
            State.CANCELLED: {State.PENDING},
            State.COMPLETED: set(),
        }
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM jobs WHERE id=?", (identifier,)).fetchone()
            if row is None:
                raise KeyError(identifier)
            current = State(row["state"])
            if preserve_cancelled and current == State.CANCELLED:
                return self._job_from_row(row)
            if state not in allowed[current]:
                raise ValueError("invalid_state_transition")
            if state == State.COMPLETED and result is None:
                raise ValueError("completion_requires_result")
            trace = json.loads(row["trace"]) + [self.event(state.lower())]
            db.execute(
                "UPDATE jobs SET state=?,result=?,error_code=?,trace=? WHERE id=?",
                (
                    state,
                    result.model_dump_json() if result else None,
                    error,
                    json.dumps(trace),
                    identifier,
                ),
            )
        return self.get(identifier)
