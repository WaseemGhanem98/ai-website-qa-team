"""Durable, exact-scope, single-use approvals for trusted operator integrations."""

import math
import sqlite3
from dataclasses import dataclass
from time import time
from typing import Literal
from uuid import uuid4

from src.control_plane.policy_db import identifier, nonnegative, transaction

type Decision = Literal["approved", "denied"]


class ApprovalError(ValueError):
    pass


@dataclass(frozen=True)
class ApprovalScope:
    tenant: str
    job: str
    worker: str
    attempt: int
    action: str
    resource: str
    amount_microusd: int

    def __post_init__(self) -> None:
        for field in (self.tenant, self.job, self.worker, self.action, self.resource):
            identifier(field)
        nonnegative(self.attempt)
        nonnegative(self.amount_microusd)
        if self.attempt == 0:
            raise ApprovalError("invalid_attempt")

    @property
    def attempt_key(self) -> tuple[str, str, str, int]:
        return self.tenant, self.job, self.worker, self.attempt


@dataclass(frozen=True)
class Approval:
    id: str
    scope: ApprovalScope
    state: str
    expires_at: float


@dataclass(frozen=True)
class ApprovalEvent:
    event: str
    actor: str
    utc_epoch: float


class Escalations:
    def __init__(self, path: str, *, require_live_attempt: bool = False):
        self.path = path
        self._require_live_attempt = require_live_attempt
        with transaction(path) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS approvals (
                id TEXT PRIMARY KEY, tenant TEXT NOT NULL, job TEXT NOT NULL, worker TEXT NOT NULL,
                attempt INTEGER NOT NULL, action TEXT NOT NULL, resource TEXT NOT NULL,
                amount INTEGER NOT NULL, state TEXT NOT NULL, expires REAL NOT NULL,
                requires_live INTEGER NOT NULL DEFAULT 0)""")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(approvals)")}
            if "requires_live" not in columns:
                db.execute(
                    "ALTER TABLE approvals ADD COLUMN requires_live INTEGER NOT NULL DEFAULT 0"
                )
            db.execute("""CREATE TABLE IF NOT EXISTS approval_events (
                id INTEGER PRIMARY KEY, approval TEXT NOT NULL, event TEXT NOT NULL,
                actor TEXT NOT NULL, utc_epoch REAL NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS approval_cancelled_attempts (
                tenant TEXT, job TEXT, worker TEXT, attempt INTEGER,
                PRIMARY KEY(tenant, job, worker, attempt))""")

    def request(self, scope: ApprovalScope, *, ttl_seconds: float) -> str:
        if not math.isfinite(ttl_seconds) or not 0 < ttl_seconds <= 86400:
            raise ApprovalError("invalid_expiry")
        key = uuid4().hex
        with transaction(self.path) as db:
            cancelled = db.execute(
                """SELECT 1 FROM approval_cancelled_attempts
                                     WHERE tenant=? AND job=? AND worker=? AND attempt=?""",
                scope.attempt_key,
            ).fetchone()
            if cancelled:
                raise ApprovalError("attempt_cancelled")
            now = time()
            if self._needs_live(db, scope.job, self._require_live_attempt) and not self._live(
                db, scope, now
            ):
                raise ApprovalError("attempt_inactive")
            db.execute(
                """INSERT INTO approvals(id,tenant,job,worker,attempt,action,resource,amount,state,expires,requires_live)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    key,
                    *scope.attempt_key,
                    scope.action,
                    scope.resource,
                    scope.amount_microusd,
                    "pending",
                    now + ttl_seconds,
                    int(self._require_live_attempt),
                ),
            )
            self._event(db, key, "requested", scope.worker, now)
        return key

    def pending(self, *, tenant: str) -> list[str]:
        return [approval.id for approval in self.list_pending(tenant=tenant)]

    def list_pending(self, *, tenant: str) -> list[Approval]:
        with transaction(self.path) as db:
            self._expire(db, tenant, time())
            return [
                self._approval(row)
                for row in db.execute(
                    "SELECT * FROM approvals WHERE tenant=? AND state='pending' ORDER BY rowid",
                    (tenant,),
                )
            ]

    def decide(self, key: str, *, tenant: str, actor: str, decision: Decision) -> None:
        identifier(actor)
        if decision not in {"approved", "denied"}:
            raise ApprovalError("invalid_decision")
        self._advance(key, tenant=tenant, actor=actor, allowed="pending", state=decision)

    def consume(self, key: str, scope: ApprovalScope) -> None:
        self._advance(
            key,
            tenant=scope.tenant,
            actor=scope.worker,
            allowed="approved",
            state="consumed",
            scope=scope,
        )

    def _advance(
        self,
        key: str,
        *,
        tenant: str,
        actor: str,
        allowed: str,
        state: str,
        scope: ApprovalScope | None = None,
    ) -> None:
        with transaction(self.path) as db:
            now = time()
            self._expire(db, tenant, now)
            row = self._row(db, key, tenant)
            if state == "approved" and actor == row["worker"]:
                raise ApprovalError("requester_cannot_approve")
            permitted = row["state"] == allowed
            if scope is not None and self._approval(row).scope != scope:
                raise ApprovalError("scope_mismatch")
            if permitted:
                self._update(db, key, state, actor, now)
        if not permitted:
            raise ApprovalError("approval_unavailable")

    def cancel_attempt(self, scope: ApprovalScope) -> int:
        with transaction(self.path) as db:
            now = time()
            self._expire(db, scope.tenant, now)
            db.execute(
                "INSERT OR IGNORE INTO approval_cancelled_attempts VALUES (?,?,?,?)",
                scope.attempt_key,
            )
            rows = db.execute(
                """SELECT id FROM approvals WHERE tenant=? AND job=? AND worker=?
                       AND attempt=? AND state IN ('pending','approved')""",
                scope.attempt_key,
            ).fetchall()
            for row in rows:
                self._update(db, row["id"], "cancelled", "system", now)
            return len(rows)

    def get(self, key: str, *, tenant: str) -> Approval:
        with transaction(self.path) as db:
            self._expire(db, tenant, time())
            return self._approval(self._row(db, key, tenant))

    @classmethod
    def revoke_job_attempt(
        cls, db: sqlite3.Connection, job: str, worker: str, attempt: int, now: float
    ) -> None:
        # The queue can be used without approval services. When they are present,
        # revoke in the same transaction as the authoritative terminal transition.
        if (
            db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='approvals'"
            ).fetchone()
            is None
        ):
            return
        tenants = db.execute(
            "SELECT DISTINCT tenant FROM approvals WHERE job=? AND worker=? AND attempt=?",
            (job, worker, attempt),
        ).fetchall()
        db.executemany(
            "INSERT OR IGNORE INTO approval_cancelled_attempts VALUES (?,?,?,?)",
            [(row["tenant"], job, worker, attempt) for row in tenants],
        )
        unused = db.execute(
            """SELECT id,expires FROM approvals WHERE job=? AND worker=? AND attempt=?
               AND state IN ('pending','approved')""",
            (job, worker, attempt),
        ).fetchall()
        for row in unused:
            state = "expired" if row["expires"] <= now else "cancelled"
            cls._update(db, row["id"], state, "system", now)

    def history(self, key: str, *, tenant: str) -> list[ApprovalEvent]:
        with transaction(self.path) as db:
            self._expire(db, tenant, time())
            self._row(db, key, tenant)
            return [
                ApprovalEvent(row["event"], row["actor"], row["utc_epoch"])
                for row in db.execute(
                    "SELECT * FROM approval_events WHERE approval=? ORDER BY id", (key,)
                )
            ]

    @staticmethod
    def _needs_live(db: sqlite3.Connection, job: str, configured: bool) -> bool:
        if configured:
            return True
        # Legacy standalone fixtures may have no queue. Once a job exists in this queue,
        # old grants and new requests must both respect the current worker and lease.
        queue = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='jobs'"
        ).fetchone()
        return (
            queue is not None
            and db.execute("SELECT 1 FROM jobs WHERE id=?", (job,)).fetchone() is not None
        )

    @staticmethod
    def _live(db: sqlite3.Connection, scope: ApprovalScope, now: float) -> bool:
        return (
            db.execute(
                """SELECT 1 FROM jobs j JOIN attempts a ON a.job_id=j.id AND a.number=j.attempt
               WHERE j.id=? AND j.attempt=? AND j.worker=? AND j.state='RUNNING'
                 AND a.state='RUNNING' AND a.lease_until>?""",
                (scope.job, scope.attempt, scope.worker, now),
            ).fetchone()
            is not None
        )

    def _expire(self, db: sqlite3.Connection, tenant: str, now: float) -> None:
        rows = db.execute(
            "SELECT * FROM approvals WHERE tenant=? AND state IN ('pending','approved')",
            (tenant,),
        ).fetchall()
        for row in rows:
            if row["expires"] <= now:
                self._update(db, row["id"], "expired", "system", now)
            elif self._needs_live(
                db, row["job"], self._require_live_attempt or bool(row["requires_live"])
            ) and not self._live(db, self._approval(row).scope, now):
                self._update(db, row["id"], "cancelled", "system", now)

    @classmethod
    def _update(cls, db: sqlite3.Connection, key: str, state: str, actor: str, now: float) -> None:
        db.execute("UPDATE approvals SET state=? WHERE id=?", (state, key))
        cls._event(db, key, state, actor, now)

    @staticmethod
    def _event(db: sqlite3.Connection, key: str, state: str, actor: str, now: float) -> None:
        db.execute(
            "INSERT INTO approval_events(approval,event,actor,utc_epoch) VALUES (?,?,?,?)",
            (key, state, actor, now),
        )

    @staticmethod
    def _row(db: sqlite3.Connection, key: str, tenant: str) -> sqlite3.Row:
        row = db.execute(
            "SELECT * FROM approvals WHERE id=? AND tenant=?", (key, tenant)
        ).fetchone()
        if row is None:
            raise ApprovalError("approval_not_found")
        return row

    @staticmethod
    def _approval(row: sqlite3.Row) -> Approval:
        return Approval(
            row["id"],
            ApprovalScope(
                row["tenant"],
                row["job"],
                row["worker"],
                row["attempt"],
                row["action"],
                row["resource"],
                row["amount"],
            ),
            row["state"],
            row["expires"],
        )
