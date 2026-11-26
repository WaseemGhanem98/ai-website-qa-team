"""Frozen operator approval for one attempt and a bounded sequence of holds."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from typing import TYPE_CHECKING

from src.control_plane.attempts import Attempt
from src.control_plane.escalation import ApprovalScope, Escalations
from src.control_plane.policy_db import identifier, nonnegative

if TYPE_CHECKING:
    from src.control_plane.budget import Account, RateCard


@dataclass(frozen=True)
class ModelRunPolicy:
    max_requests: int
    timeout_seconds: int
    cap_microusd: int

    def __post_init__(self) -> None:
        for value in (self.max_requests, self.timeout_seconds, self.cap_microusd):
            nonnegative(value)
        if not 1 <= self.max_requests <= 4 or not 1 <= self.timeout_seconds <= 15:
            raise ValueError("invalid_model_run_limits")
        if self.cap_microusd < 1:
            raise ValueError("invalid_model_run_cap")

    def scope(
        self, account: Account, attempt: Attempt, rate: RateCard, max_input: int, max_output: int
    ) -> ApprovalScope:
        if account.run is None or attempt.job_id != account.job:
            raise ValueError("invalid_model_run_scope")
        resource = hashlib.sha256(
            json.dumps(
                [
                    "model-run-v1",
                    account.run,
                    rate.provider,
                    rate.model,
                    rate.version,
                    rate.input_rate,
                    rate.output_rate,
                    max_input,
                    max_output,
                    self.max_requests,
                    self.timeout_seconds,
                ],
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        return ApprovalScope(
            account.tenant,
            account.job,
            attempt.worker,
            attempt.number,
            "model_run",
            resource,
            self.cap_microusd,
        )


@dataclass(frozen=True)
class ModelRunApproval:
    key: str
    policy: ModelRunPolicy

    def __post_init__(self) -> None:
        identifier(self.key)

    def authorize(self, db: sqlite3.Connection, scope: ApprovalScope, now: float) -> None:
        # Called only inside the Cost Ledger's write transaction and after owner/lease fencing.
        from src.control_plane.budget import BudgetError

        row = db.execute(
            "SELECT * FROM approvals WHERE id=? AND tenant=?", (self.key, scope.tenant)
        ).fetchone()
        if row is None or not row["requires_live"]:
            raise BudgetError("model_approval_unavailable")
        if Escalations._approval(row).scope != scope:
            raise BudgetError("model_approval_scope_mismatch")
        if (
            row["expires"] <= now
            or db.execute(
                """SELECT 1 FROM approval_cancelled_attempts
               WHERE tenant=? AND job=? AND worker=? AND attempt=?""",
                scope.attempt_key,
            ).fetchone()
            is not None
        ):
            raise BudgetError("model_approval_unavailable")
        counts = [
            r["approval_id"]
            for r in db.execute(
                """SELECT approval_id FROM budget_reservations
                   WHERE tenant=? AND job=? AND attempt_number=?""",
                (scope.tenant, scope.job, scope.attempt),
            )
        ]
        if any(key != self.key for key in counts):
            raise BudgetError("model_approval_scope_mismatch")
        if len(counts) >= self.policy.max_requests:
            raise BudgetError("model_request_limit")
        if row["state"] == "approved" and not counts:
            Escalations._update(db, self.key, "consumed", scope.worker, now)
        elif row["state"] != "consumed" or not counts:
            raise BudgetError("model_approval_unavailable")
