import json
import math
import sqlite3
import time
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from src.control_plane.attempts import Attempt, Batch, TaskRecord
from src.control_plane.escalation import Escalations
from src.control_plane.models import Job, JobRequest, Result, State

MAX_ATTEMPTS = 2

TERMINAL = frozenset({State.COMPLETED, State.FAILED, State.TIMED_OUT, State.CANCELLED})


class Store:
    """Durable queue and attempt history. All ownership changes use SQLite write transactions."""

    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, request TEXT NOT NULL, state TEXT NOT NULL,
                attempt INTEGER NOT NULL DEFAULT 0, worker TEXT, error_code TEXT,
                result TEXT, trace TEXT NOT NULL)""")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}
            if "retry_safe" not in columns:
                db.execute("ALTER TABLE jobs ADD COLUMN retry_safe INTEGER NOT NULL DEFAULT 0")
            if "batch_id" not in columns:
                db.execute("ALTER TABLE jobs ADD COLUMN batch_id TEXT")
            db.execute("""CREATE TABLE IF NOT EXISTS attempts (
                job_id TEXT NOT NULL REFERENCES jobs(id), number INTEGER NOT NULL,
                worker TEXT NOT NULL, owner TEXT NOT NULL, state TEXT NOT NULL,
                started_at REAL NOT NULL, lease_until REAL NOT NULL,
                finished_at REAL, stopped_at REAL, error_code TEXT, result TEXT,
                PRIMARY KEY(job_id, number))""")
            db.execute("CREATE INDEX IF NOT EXISTS jobs_batch ON jobs(batch_id)")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def event(name: str) -> dict[str, str]:
        return {"event": name, "utc": datetime.now(UTC).isoformat()}

    def _insert(
        self, db: sqlite3.Connection, request: JobRequest, retry_safe: bool, batch_id: str | None
    ) -> str:
        identifier = uuid.uuid4().hex
        db.execute(
            "INSERT INTO jobs (id,request,state,trace,retry_safe,batch_id) VALUES (?,?,?,?,?,?)",
            (
                identifier,
                request.model_dump_json(),
                State.PENDING,
                json.dumps([self.event("queued")]),
                retry_safe,
                batch_id,
            ),
        )
        return identifier

    def create(self, request: JobRequest, *, retry_safe: bool = False) -> Job:
        with self.connect() as db:
            return self._job_from_row(self._job(db, self._insert(db, request, retry_safe, None)))

    def fan_out(self, requests: Sequence[JobRequest], *, retry_safe: bool = False) -> Batch:
        if not 1 <= len(requests) <= 100:
            raise ValueError("invalid_batch_size")
        batch_id = uuid.uuid4().hex
        with self.connect() as db:
            tasks = tuple(
                TaskRecord(
                    self._job_from_row(self._job(db, self._insert(db, req, retry_safe, batch_id))),
                    (),
                )
                for req in requests
            )
        return Batch(batch_id, tasks)

    def collect(self, batch_id: str) -> Batch:
        with self.connect() as db:
            db.execute("BEGIN")
            rows = db.execute("SELECT * FROM jobs WHERE batch_id=? ORDER BY rowid", (batch_id,))
            tasks = tuple(self._watch(db, row) for row in rows)
        if not tasks:
            raise KeyError(batch_id)
        return Batch(batch_id, tasks)

    @staticmethod
    def _job(db: sqlite3.Connection, identifier: str) -> sqlite3.Row:
        row = db.execute("SELECT * FROM jobs WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise KeyError(identifier)
        return row

    def get(self, identifier: str) -> Job:
        with self.connect() as db:
            return self._job_from_row(self._job(db, identifier))

    def watch(self, identifier: str) -> TaskRecord:
        with self.connect() as db:
            db.execute("BEGIN")
            return self._watch(db, self._job(db, identifier))

    def _watch(self, db: sqlite3.Connection, row: sqlite3.Row) -> TaskRecord:
        history = db.execute("SELECT * FROM attempts WHERE job_id=? ORDER BY number", (row["id"],))
        return TaskRecord(
            self._job_from_row(row), tuple(self._attempt_from_row(a) for a in history)
        )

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

    @staticmethod
    def _attempt_from_row(row: sqlite3.Row) -> Attempt:
        return Attempt(
            job_id=row["job_id"],
            number=row["number"],
            worker=row["worker"],
            owner=row["owner"],
            state=State(row["state"]),
            started_at=row["started_at"],
            lease_until=row["lease_until"],
            finished_at=row["finished_at"],
            stopped_at=row["stopped_at"],
            error_code=row["error_code"],
            result=Result.model_validate_json(row["result"]) if row["result"] else None,
        )

    def claim(self, worker: str, *, lease_seconds: float = 5.0) -> Job | None:
        claimed = self.claim_attempt(worker, lease_seconds=lease_seconds)
        return claimed[0] if claimed else None

    def claim_attempt(self, worker: str, *, lease_seconds: float) -> tuple[Job, Attempt] | None:
        if not math.isfinite(lease_seconds) or lease_seconds <= 0:
            raise ValueError("invalid_lease")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            over_limit = db.execute(
                "SELECT * FROM jobs WHERE state=? AND attempt>=?", (State.PENDING, MAX_ATTEMPTS)
            ).fetchall()
            for exhausted in over_limit:
                self._set_job(db, exhausted, State.FAILED, error="attempt_limit_reached")
            row = db.execute(
                "SELECT * FROM jobs WHERE state=? ORDER BY rowid LIMIT 1", (State.PENDING,)
            ).fetchone()
            if row is None:
                return None
            now = time.time()
            owner = uuid.uuid4().hex
            number = row["attempt"] + 1
            trace = json.loads(row["trace"]) + [self.event("dispatched")]
            db.execute(
                "UPDATE jobs SET state=?,worker=?,attempt=?,trace=? WHERE id=?",
                (State.RUNNING, worker, number, json.dumps(trace), row["id"]),
            )
            db.execute(
                """INSERT INTO attempts (job_id,number,worker,owner,state,started_at,lease_until)
                   VALUES (?,?,?,?,?,?,?)""",
                (row["id"], number, worker, owner, State.RUNNING, now, now + lease_seconds),
            )
            attempt = Attempt(
                row["id"],
                number,
                worker,
                owner,
                State.RUNNING,
                now,
                now + lease_seconds,
                None,
                None,
                None,
                None,
            )
            return self._job_from_row(self._job(db, row["id"])), attempt

    def renew(self, attempt: Attempt, *, lease_seconds: float) -> bool:
        if not math.isfinite(lease_seconds) or lease_seconds <= 0:
            raise ValueError("invalid_lease")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            updated = db.execute(
                """UPDATE attempts SET lease_until=? WHERE job_id=? AND number=? AND owner=?
                   AND state=? AND lease_until>? AND EXISTS
                   (SELECT 1 FROM jobs WHERE id=? AND attempt=? AND state=?)""",
                (
                    now + lease_seconds,
                    attempt.job_id,
                    attempt.number,
                    attempt.owner,
                    State.RUNNING,
                    now,
                    attempt.job_id,
                    attempt.number,
                    State.RUNNING,
                ),
            )
            return updated.rowcount == 1

    def _set_job(
        self,
        db: sqlite3.Connection,
        row: sqlite3.Row,
        state: State,
        *,
        result: str | None = None,
        error: str | None = None,
        event: str | None = None,
    ) -> Job:
        trace = json.loads(row["trace"]) + [self.event(event or state.lower())]
        db.execute(
            "UPDATE jobs SET state=?,result=?,error_code=?,trace=? WHERE id=?",
            (state, result, error, json.dumps(trace), row["id"]),
        )
        return self._job_from_row(self._job(db, row["id"]))

    def finish(
        self,
        attempt: Attempt,
        state: State,
        *,
        result: Result | None = None,
        error: str | None = None,
    ) -> Job | None:
        """Publish only for the current leased attempt, after the worker has stopped."""
        if state not in TERMINAL or (state == State.COMPLETED) != (result is not None):
            raise ValueError("invalid_attempt_outcome")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._job(db, attempt.job_id)
            now = time.time()
            if row["attempt"] != attempt.number:
                return None
            if row["state"] == State.CANCELLED:
                updated = db.execute(
                    """UPDATE attempts SET stopped_at=? WHERE job_id=? AND number=? AND owner=?
                       AND state=? AND stopped_at IS NULL AND lease_until>?""",
                    (now, attempt.job_id, attempt.number, attempt.owner, State.CANCELLED, now),
                )
                return self._job_from_row(row) if updated.rowcount == 1 else None
            if row["state"] != State.RUNNING:
                return None
            payload = result.model_dump_json() if result else None
            updated = db.execute(
                """UPDATE attempts SET state=?,finished_at=?,stopped_at=?,error_code=?,result=?
                   WHERE job_id=? AND number=? AND owner=? AND state=? AND lease_until>?""",
                (
                    state,
                    now,
                    now,
                    error,
                    payload,
                    attempt.job_id,
                    attempt.number,
                    attempt.owner,
                    State.RUNNING,
                    now,
                ),
            )
            if updated.rowcount != 1:
                return None
            Escalations.revoke_job_attempt(db, attempt.job_id, attempt.worker, attempt.number, now)
            return self._set_job(db, row, state, result=payload, error=error)

    def recover_expired(self) -> int:
        """Quarantine lost attempts. No automatic replay of started jobs."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            rows = db.execute(
                """SELECT j.* FROM jobs j LEFT JOIN attempts a
                   ON a.job_id=j.id AND a.number=j.attempt
                   WHERE j.state=? AND (a.lease_until IS NULL OR a.lease_until<=?)""",
                (State.RUNNING, now),
            ).fetchall()
            for row in rows:
                db.execute(
                    """UPDATE attempts SET state=?,finished_at=?,error_code=?
                       WHERE job_id=? AND number=? AND state=?""",
                    (State.FAILED, now, "lease_expired", row["id"], row["attempt"], State.RUNNING),
                )
                if row["worker"] is not None:
                    Escalations.revoke_job_attempt(
                        db, row["id"], row["worker"], row["attempt"], now
                    )
                self._set_job(db, row, State.FAILED, error="lease_expired", event="lease_expired")
            return len(rows)

    def check_resume(self, identifier: str) -> Job:
        with self.connect() as db:
            db.execute("BEGIN")
            row = self._job(db, identifier)
            self._check_resume(db, row)
            return self._job_from_row(row)

    @staticmethod
    def _check_resume(db: sqlite3.Connection, row: sqlite3.Row) -> None:
        if row["state"] not in {State.FAILED, State.TIMED_OUT, State.CANCELLED}:
            raise ValueError("job_not_resumable")
        if row["attempt"] >= MAX_ATTEMPTS:
            raise ValueError("attempt_limit_reached")
        if row["attempt"]:
            if not row["retry_safe"]:
                raise ValueError("retry_not_authorized")
            attempt = db.execute(
                "SELECT stopped_at FROM attempts WHERE job_id=? AND number=?",
                (row["id"], row["attempt"]),
            ).fetchone()
            if attempt is None or attempt["stopped_at"] is None:
                raise ValueError("attempt_stop_unconfirmed")

    def transition(self, identifier: str, state: State) -> Job:
        """Operator transition. Worker outcomes must use the lease-fenced finish method."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            return self._transition(db, identifier, state)

    def _transition(self, db: sqlite3.Connection, identifier: str, state: State) -> Job:
        row = self._job(db, identifier)
        if state == State.PENDING:
            self._check_resume(db, row)
        elif state == State.CANCELLED and row["state"] in {State.PENDING, State.RUNNING}:
            if row["state"] == State.RUNNING:
                now = time.time()
                Escalations.revoke_job_attempt(db, identifier, row["worker"], row["attempt"], now)
                db.execute(
                    """UPDATE attempts SET state=?,finished_at=? WHERE job_id=?
                       AND number=? AND state=?""",
                    (State.CANCELLED, now, identifier, row["attempt"], State.RUNNING),
                )
        else:
            raise ValueError("invalid_state_transition")
        return self._set_job(db, row, state)
