"""Per-job and optional run ceilings, with conservative in-flight accounting."""

from __future__ import annotations

import hashlib
import hmac
import re
import sqlite3
from dataclasses import dataclass
from time import time
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

from src.control_plane.attempts import Attempt, live_attempt
from src.control_plane.policy_db import identifier, nonnegative, transaction

if TYPE_CHECKING:
    from src.control_plane.model_run import ModelRunApproval
    from src.control_plane.usage_receipt import UsageReceipt


class BudgetError(ValueError):
    pass


@dataclass(frozen=True)
class Account:
    tenant: str
    job: str
    run: str | None = None

    def __post_init__(self) -> None:
        identifier(self.tenant)
        identifier(self.job)
        if self.run is not None:
            identifier(self.run)


@dataclass(frozen=True)
class RateCard:
    provider: str
    model: str
    version: str
    input_rate: int
    output_rate: int

    def __post_init__(self) -> None:
        for label in (self.provider, self.model, self.version):
            identifier(label)
        nonnegative(self.input_rate)
        nonnegative(self.output_rate)

    def price(self, input_tokens: int, output_tokens: int) -> int:
        nonnegative(input_tokens)
        nonnegative(output_tokens)
        return input_tokens * self.input_rate + output_tokens * self.output_rate


@dataclass(frozen=True)
class JobUsage:
    """One job's requests: settled spend apart from holds that may or may not have cost."""

    settled_microusd: int
    uncertain_microusd: int
    input_tokens: int
    output_tokens: int
    requests: int


class BudgetLedger:
    def __init__(self, path: str):
        self.path = path
        with transaction(path) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS budget_runs (
                tenant TEXT, run TEXT, cap INTEGER NOT NULL, PRIMARY KEY(tenant, run))""")
            db.execute("""CREATE TABLE IF NOT EXISTS budget_jobs (
                tenant TEXT, job TEXT, run TEXT, cap INTEGER NOT NULL, PRIMARY KEY(tenant, job))""")
            db.execute("""CREATE TABLE IF NOT EXISTS budget_reservations (
                id TEXT PRIMARY KEY, tenant TEXT NOT NULL, job TEXT NOT NULL, run TEXT,
                provider TEXT NOT NULL, model TEXT NOT NULL, version TEXT NOT NULL,
                input_rate INTEGER NOT NULL, output_rate INTEGER NOT NULL,
                held INTEGER NOT NULL, actual INTEGER, input_tokens INTEGER, output_tokens INTEGER,
                state TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL)""")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(budget_reservations)")}
            if "send_fenced_at" not in columns:
                db.execute("ALTER TABLE budget_reservations ADD COLUMN send_fenced_at REAL")
            if "attempt_number" not in columns:
                db.execute("ALTER TABLE budget_reservations ADD COLUMN attempt_number INTEGER")
            for field in (
                "approval_id",
                "reconciled_by",
                "receipt_sha256",
                "provider_request_sha256",
            ):
                if field not in columns:
                    db.execute(f"ALTER TABLE budget_reservations ADD COLUMN {field} TEXT")
            db.execute(
                "CREATE INDEX IF NOT EXISTS budget_by_job ON budget_reservations(tenant, job)"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS budget_by_run ON budget_reservations(tenant, run)"
            )
            db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS budget_by_provider_request "
                "ON budget_reservations(provider, provider_request_sha256) "
                "WHERE provider_request_sha256 IS NOT NULL"
            )

    def configure_total_cap(self, cap: int) -> None:
        """Persist the operator ceiling for a dedicated ledger, across tenants and runs."""
        nonnegative(cap)
        with transaction(self.path) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS budget_total_cap (
                       singleton INTEGER PRIMARY KEY CHECK(singleton=1), cap INTEGER NOT NULL)""")
            db.execute(
                "INSERT INTO budget_total_cap VALUES (1,?) "
                "ON CONFLICT(singleton) DO UPDATE SET cap=excluded.cap",
                (cap,),
            )

    @staticmethod
    def _check_total_cap(db: sqlite3.Connection, amount: int) -> None:
        if (
            db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='budget_total_cap'"
            ).fetchone()
            is None
        ):
            return
        cap = db.execute("SELECT cap FROM budget_total_cap WHERE singleton=1").fetchone()
        rows = db.execute("SELECT actual,held FROM budget_reservations WHERE state!='released'")
        used = 0
        for actual, held in rows:
            if actual is not None and actual > held:
                raise BudgetError("budget_accounting_anomaly")
            used += held if actual is None else actual
        if cap is None or used + amount > cap[0]:
            raise BudgetError("total_budget_insufficient")

    def configure(self, account: Account, *, job_cap: int, run_cap: int | None = None) -> None:
        nonnegative(job_cap)
        if (account.run is None) != (run_cap is None):
            raise BudgetError("run_cap_required_with_run")
        with transaction(self.path) as db:
            if run_cap is not None:
                nonnegative(run_cap)
                db.execute(
                    "INSERT OR IGNORE INTO budget_runs VALUES (?,?,?)",
                    (account.tenant, account.run, run_cap),
                )
                saved = db.execute(
                    "SELECT cap FROM budget_runs WHERE tenant=? AND run=?",
                    (account.tenant, account.run),
                ).fetchone()
                if saved["cap"] != run_cap:
                    raise BudgetError("budget_already_configured")
            db.execute(
                "INSERT OR IGNORE INTO budget_jobs VALUES (?,?,?,?)",
                (account.tenant, account.job, account.run, job_cap),
            )
            saved = db.execute(
                "SELECT run,cap FROM budget_jobs WHERE tenant=? AND job=?",
                (account.tenant, account.job),
            ).fetchone()
            if saved["run"] != account.run or saved["cap"] != job_cap:
                raise BudgetError("budget_already_configured")

    def reserve(
        self,
        account: Account,
        rates: RateCard,
        max_input: int,
        max_output: int,
        *,
        attempt: Attempt | None = None,
        approval: ModelRunApproval | None = None,
    ) -> str:
        """Reserve a hold. A leased request becomes uncertain in the same transaction."""
        amount = rates.price(max_input, max_output)
        nonnegative(amount)
        if amount == 0:
            raise BudgetError("positive_reservation_required")
        if approval is not None and attempt is None:
            raise BudgetError("attempt_inactive")
        with transaction(self.path) as db:
            now = time()
            if attempt is not None:
                self._require_active_attempt(db, account, attempt, now)
            job = db.execute(
                "SELECT * FROM budget_jobs WHERE tenant=? AND job=?", (account.tenant, account.job)
            ).fetchone()
            if job is None or job["run"] != account.run:
                raise BudgetError("budget_not_configured")
            job_total, run_total = self._totals(db, account)
            if job_total + amount > job["cap"]:
                raise BudgetError("insufficient_budget")
            run = None
            if account.run is not None:
                run = db.execute(
                    "SELECT cap FROM budget_runs WHERE tenant=? AND run=?",
                    (account.tenant, account.run),
                ).fetchone()
                if run is None or run_total is None:
                    raise BudgetError("insufficient_budget")
                if run_total + amount > run["cap"]:
                    # The job had room; the run's own cap refused it.
                    raise BudgetError("run_budget_insufficient")
            if approval is not None:
                assert attempt is not None
                if (
                    job["cap"] != approval.policy.cap_microusd
                    or run is None
                    or run["cap"] != approval.policy.cap_microusd
                ):
                    raise BudgetError("model_approval_cap_mismatch")
                scope = approval.policy.scope(account, attempt, rates, max_input, max_output)
                approval.authorize(db, scope, now)
            self._check_anomaly(db, account)
            self._check_total_cap(db, amount)
            key = uuid4().hex
            db.execute(
                """INSERT INTO budget_reservations(
                  id,tenant,job,run,provider,model,version,input_rate,output_rate,held,state,created,updated,
                  attempt_number,approval_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    key,
                    account.tenant,
                    account.job,
                    account.run,
                    rates.provider,
                    rates.model,
                    rates.version,
                    rates.input_rate,
                    rates.output_rate,
                    amount,
                    "uncertain" if attempt is not None else "reserved",
                    now,
                    now,
                    attempt.number if attempt is not None else None,
                    approval.key if approval is not None else None,
                ),
            )
            return key

    @staticmethod
    def _require_active_attempt(
        db: sqlite3.Connection, account: Account, attempt: Attempt, now: float
    ) -> None:
        if account.job != attempt.job_id or not live_attempt(db, attempt, now):
            raise BudgetError("attempt_inactive")

    def mark_sent(self, key: str) -> None:
        self._move_reserved(key, "uncertain")

    def release(self, key: str) -> None:
        self._move_reserved(key, "released")

    def _move_reserved(self, key: str, state: Literal["uncertain", "released"]) -> None:
        with transaction(self.path) as db:
            if state == "uncertain":
                row = self._row(db, key)
                self._check_anomaly(db, Account(row["tenant"], row["job"], row["run"]))
            change = db.execute(
                "UPDATE budget_reservations SET state=?,updated=? WHERE id=? AND state='reserved'",
                (state, time(), key),
            )
            if change.rowcount != 1:
                raise BudgetError("invalid_reservation_transition")

    def bind_provider_request(self, key: str, request_sha256: str) -> None:
        """Bind one upstream identifier to an uncertain hold through the trusted adapter."""
        if not re.fullmatch(r"[0-9a-f]{64}", request_sha256):
            raise BudgetError("invalid_provider_request_digest")
        with transaction(self.path) as db:
            row = self._row(db, key)
            if row["state"] != "uncertain" or row["provider_request_sha256"] is not None:
                raise BudgetError("invalid_reservation_transition")
            self._write_provider_id(db, key, request_sha256)

    @staticmethod
    def _write_provider_id(db: sqlite3.Connection, key: str, digest: str) -> None:
        try:
            db.execute(
                "UPDATE budget_reservations SET provider_request_sha256=?,updated=? WHERE id=?",
                (digest, time(), key),
            )
        except sqlite3.IntegrityError:
            raise BudgetError("provider_request_replayed") from None

    def authorize_broker_send(
        self, key: str, account: Account, attempt: Attempt, approval_id: str
    ) -> None:
        """Fence a single handoff to the isolated broker immediately before sending."""
        with transaction(self.path) as db:
            now = time()
            self._require_active_attempt(db, account, attempt, now)
            row = self._row(db, key)
            if (
                row["tenant"],
                row["job"],
                row["run"],
                row["attempt_number"],
                row["approval_id"],
            ) != (account.tenant, account.job, account.run, attempt.number, approval_id):
                raise BudgetError("broker_send_scope_mismatch")
            if row["state"] != "uncertain" or row["send_fenced_at"] is not None:
                raise BudgetError("broker_send_already_authorized")
            approval = db.execute(
                """SELECT 1 FROM approvals WHERE id=? AND tenant=? AND state='consumed'
                   AND requires_live AND expires>?""",
                (approval_id, account.tenant, now),
            ).fetchone()
            revoked = db.execute(
                """SELECT 1 FROM approval_cancelled_attempts
                   WHERE tenant=? AND job=? AND worker=? AND attempt=?""",
                (account.tenant, account.job, attempt.worker, attempt.number),
            ).fetchone()
            if approval is None or revoked is not None:
                raise BudgetError("model_approval_unavailable")
            self._check_anomaly(db, account)
            db.execute(
                "UPDATE budget_reservations SET send_fenced_at=?,updated=? WHERE id=?",
                (now, now, key),
            )

    def settle_broker_receipt(
        self, reservation: str, receipt: UsageReceipt, *, tag: str, key: bytes, project: str
    ) -> int:
        """Settle an approved hold using attestation from the trusted broker channel."""
        identifier(project)
        if not re.fullmatch(r"[0-9a-f]{64}", tag) or not hmac.compare_digest(
            tag, receipt.sign(key)
        ):
            raise BudgetError("broker_receipt_unauthenticated")
        if receipt.reservation != reservation:
            raise BudgetError("broker_receipt_scope_mismatch")
        upstream_digest = hashlib.sha256(receipt.upstream_id.encode("ascii")).hexdigest()
        with transaction(self.path) as db:
            row = self._row(db, receipt.reservation)
            if receipt.project != project or (
                row["tenant"],
                row["job"],
                row["run"],
                row["attempt_number"],
                row["approval_id"],
                row["provider"],
                row["model"],
                row["version"],
            ) != (
                receipt.tenant,
                receipt.job,
                receipt.run,
                receipt.attempt,
                receipt.approval,
                receipt.provider,
                receipt.model,
                receipt.rate_version,
            ):
                raise BudgetError("broker_receipt_scope_mismatch")
            if row["state"] != "uncertain":
                raise BudgetError("invalid_reservation_transition")
            if row["send_fenced_at"] is None:
                raise BudgetError("broker_send_not_authorized")
            if row["provider_request_sha256"] not in (None, upstream_digest):
                raise BudgetError("broker_receipt_request_mismatch")
            self._write_provider_id(db, receipt.reservation, upstream_digest)
            cost = self._settle(
                db,
                row,
                receipt.reservation,
                receipt.input_tokens,
                receipt.output_tokens,
                authenticated_broker=True,
            )
            db.execute(
                "UPDATE budget_reservations SET reconciled_by=?,receipt_sha256=? WHERE id=?",
                ("authenticated-broker", receipt.digest(), receipt.reservation),
            )
            return cost

    def settle(self, key: str, *, input_tokens: int, output_tokens: int) -> int:
        with transaction(self.path) as db:
            row = self._row(db, key)
            return self._settle(db, row, key, input_tokens, output_tokens)

    def reconcile(
        self,
        key: str,
        account: Account,
        *,
        actor: str,
        receipt_sha256: str,
        input_tokens: int | None,
        output_tokens: int | None,
    ) -> int:
        """Trusted offline reconciliation. Require both counts and preserve receipt provenance."""
        identifier(actor)
        if not re.fullmatch(r"[0-9a-f]{64}", receipt_sha256):
            raise BudgetError("reconciliation_receipt_required")
        if input_tokens is None or output_tokens is None:
            raise BudgetError("reconciliation_incomplete")
        with transaction(self.path) as db:
            row = self._row(db, key)
            if (row["tenant"], row["job"], row["run"]) != (
                account.tenant,
                account.job,
                account.run,
            ):
                raise BudgetError("reconciliation_scope_mismatch")
            # This write transaction serializes digest admission and settlement even
            # when different reservations are reconciled by different processes.
            if (
                db.execute(
                    "SELECT 1 FROM budget_reservations WHERE receipt_sha256=? AND id<>? LIMIT 1",
                    (receipt_sha256, key),
                ).fetchone()
                is not None
            ):
                raise BudgetError("reconciliation_receipt_replayed")
            cost = self._settle(db, row, key, input_tokens, output_tokens)
            db.execute(
                "UPDATE budget_reservations SET reconciled_by=?,receipt_sha256=? WHERE id=?",
                (actor, receipt_sha256, key),
            )
            return cost

    def reconciliation(self, key: str) -> tuple[str | None, str | None]:
        with transaction(self.path) as db:
            row = self._row(db, key)
            return row["reconciled_by"], row["receipt_sha256"]

    @classmethod
    def _settle(
        cls,
        db: sqlite3.Connection,
        row: sqlite3.Row,
        key: str,
        input_tokens: int,
        output_tokens: int,
        *,
        authenticated_broker: bool = False,
    ) -> int:
        if row["state"] != "uncertain":
            raise BudgetError("invalid_reservation_transition")
        if row["send_fenced_at"] is not None and not authenticated_broker:
            raise BudgetError("authenticated_broker_usage_required")
        cost = cls._rate(row).price(input_tokens, output_tokens)
        if cost > 2**63 - 1:
            raise BudgetError("usage_out_of_range")
        db.execute(
            """UPDATE budget_reservations SET state='settled', actual=?,input_tokens=?,
                    output_tokens=?,updated=? WHERE id=?""",
            (cost, input_tokens, output_tokens, time(), key),
        )
        return cost

    def state(self, key: str) -> str:
        with transaction(self.path) as db:
            return str(self._row(db, key)["state"])

    def usage(self, key: str) -> tuple[RateCard, int | None, int | None, int | None]:
        with transaction(self.path) as db:
            row = self._row(db, key)
            return self._rate(row), row["input_tokens"], row["output_tokens"], row["actual"]

    def totals(self, account: Account) -> tuple[int, int | None]:
        with transaction(self.path) as db:
            return self._totals(db, account)

    def job_usage(self, account: Account) -> JobUsage:
        """Settled rows at their actual cost; sent or unreleased rows at their full hold."""
        with transaction(self.path) as db:
            rows = db.execute(
                """SELECT state, held, actual, input_tokens, output_tokens
                   FROM budget_reservations WHERE tenant=? AND job=? AND state!='released'""",
                (account.tenant, account.job),
            ).fetchall()
        settled = [row for row in rows if row["state"] == "settled"]
        return JobUsage(
            settled_microusd=sum(row["actual"] for row in settled),
            uncertain_microusd=sum(row["held"] for row in rows if row["state"] != "settled"),
            input_tokens=sum(row["input_tokens"] for row in settled),
            output_tokens=sum(row["output_tokens"] for row in settled),
            requests=sum(row["state"] != "reserved" for row in rows),
        )

    def run_usage(self, tenant: str, run: str, *, since: float) -> JobUsage:
        """A run account's rows reserved at or after `since`, counted as `job_usage` counts."""
        with transaction(self.path) as db:
            rows = db.execute(
                """SELECT state, held, actual, input_tokens, output_tokens
                   FROM budget_reservations
                   WHERE tenant=? AND run=? AND created>=? AND state!='released'""",
                (tenant, run, since),
            ).fetchall()
        settled = [row for row in rows if row["state"] == "settled"]
        return JobUsage(
            settled_microusd=sum(row["actual"] for row in settled),
            uncertain_microusd=sum(row["held"] for row in rows if row["state"] != "settled"),
            input_tokens=sum(row["input_tokens"] for row in settled),
            output_tokens=sum(row["output_tokens"] for row in settled),
            requests=sum(row["state"] != "reserved" for row in rows),
        )

    @staticmethod
    def _check_anomaly(db: sqlite3.Connection, account: Account) -> None:
        anomaly = db.execute(
            """SELECT 1 FROM budget_reservations
               WHERE tenant=? AND (job=? OR run=?) AND actual>held LIMIT 1""",
            (account.tenant, account.job, account.run),
        ).fetchone()
        if anomaly is not None:
            raise BudgetError("budget_accounting_anomaly")

    @staticmethod
    def _totals(db: sqlite3.Connection, account: Account) -> tuple[int, int | None]:
        # Python integers ensure accounting remains conservative even after anomalous overruns.
        job = sum(
            row[0]
            for row in db.execute(
                """SELECT COALESCE(actual,held) FROM budget_reservations
               WHERE tenant=? AND job=? AND state!='released'""",
                (account.tenant, account.job),
            )
        )
        run = (
            None
            if account.run is None
            else sum(
                row[0]
                for row in db.execute(
                    """SELECT COALESCE(actual,held) FROM budget_reservations
               WHERE tenant=? AND run=? AND state!='released'""",
                    (account.tenant, account.run),
                )
            )
        )
        return job, run

    @staticmethod
    def _row(db: sqlite3.Connection, key: str) -> sqlite3.Row:
        row = db.execute("SELECT * FROM budget_reservations WHERE id=?", (key,)).fetchone()
        if row is None:
            raise BudgetError("unknown_reservation")
        return row

    @staticmethod
    def _rate(row: sqlite3.Row) -> RateCard:
        return RateCard(
            row["provider"], row["model"], row["version"], row["input_rate"], row["output_rate"]
        )
