"""Product-only redundant jobs and consolidation of independently verified evidence."""

import json
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from uuid import uuid4

from src.control_plane.attempts import Batch, TaskRecord
from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.deep_scan_roles import LEGACY_PERSPECTIVES, PERSPECTIVES, Perspective
from src.control_plane.models import JobRequest, State
from src.control_plane.store import Store
from src.reporting.report import REJECTED_REASONS, describe_action

_PERSPECTIVE_VERSIONS = {0: LEGACY_PERSPECTIVES, 1: PERSPECTIVES}


class DeepScanStore(Store):
    """Dedicated job database. A legacy job or Swarm cannot enter these lanes."""

    def __init__(self, path: str):
        super().__init__(path)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS deep_scans (
                       id TEXT PRIMARY KEY, tenant TEXT NOT NULL, cap INTEGER NOT NULL,
                       perspective_version INTEGER NOT NULL DEFAULT 0)""")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(deep_scans)")}
            if "perspective_version" not in columns:
                db.execute(
                    "ALTER TABLE deep_scans ADD COLUMN perspective_version INTEGER NOT NULL DEFAULT 0"
                )

    def launch(self, tenant: str, request: JobRequest, *, cap: int) -> Batch:
        batch_id = uuid4().hex
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            busy = db.execute(
                """SELECT 1 FROM jobs j LEFT JOIN attempts a
                   ON a.job_id=j.id AND a.number=j.attempt
                   WHERE j.state IN (?,?) OR (a.state=? AND a.stopped_at IS NULL
                   AND a.lease_until>?) LIMIT 1""",
                (State.PENDING, State.RUNNING, State.CANCELLED, time.time()),
            ).fetchone()
            if busy is not None:
                raise ValueError("scan_already_active")
            db.execute("INSERT INTO deep_scans VALUES (?,?,?,1)", (batch_id, tenant, cap))
            for _ in PERSPECTIVES:
                self._insert(db, request, False, batch_id)
        return self.collect(batch_id)

    def list_ids(self, tenant: str) -> list[str]:
        with self.connect() as db:
            return [
                row["id"]
                for row in db.execute(
                    "SELECT id FROM deep_scans WHERE tenant=? ORDER BY rowid DESC", (tenant,)
                )
            ]

    def read(self, tenant: str, scan_id: str) -> Batch:
        with self.connect() as db:
            row = db.execute(
                "SELECT 1 FROM deep_scans WHERE id=? AND tenant=?", (scan_id, tenant)
            ).fetchone()
        if row is None:
            raise KeyError(scan_id)
        return self.collect(scan_id)

    def perspectives_for(self, scan_id: str) -> tuple[Perspective, ...]:
        with self.connect() as db:
            row = db.execute(
                "SELECT perspective_version FROM deep_scans WHERE id=?", (scan_id,)
            ).fetchone()
        if row is None:
            raise KeyError(scan_id)
        return _PERSPECTIVE_VERSIONS[row["perspective_version"]]

    def agent_for(self, job_id: str) -> Perspective:
        with self.connect() as db:
            row = db.execute(
                """SELECT (SELECT COUNT(*) FROM jobs a WHERE a.batch_id=b.batch_id
                                  AND a.rowid<b.rowid) AS position, s.perspective_version
                   FROM jobs b JOIN deep_scans s ON b.batch_id=s.id WHERE b.id=?""",
                (job_id,),
            ).fetchone()
        if row is None:
            raise KeyError(job_id)
        return _PERSPECTIVE_VERSIONS[row["perspective_version"]][row["position"]]

    def budget_for(self, job_id: str) -> tuple[Account, int]:
        with self.connect() as db:
            row = db.execute(
                """SELECT s.* FROM deep_scans s JOIN jobs j ON j.batch_id=s.id WHERE j.id=?""",
                (job_id,),
            ).fetchone()
        if row is None:
            raise KeyError(job_id)
        return Account(row["tenant"], job_id, row["id"]), row["cap"]

    def cancel_scan(self, tenant: str, scan_id: str) -> list[str]:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if (
                db.execute(
                    "SELECT 1 FROM deep_scans WHERE tenant=? AND id=?", (tenant, scan_id)
                ).fetchone()
                is None
            ):
                raise KeyError(scan_id)
            jobs = db.execute(
                "SELECT id FROM jobs WHERE batch_id=? AND state IN (?,?)",
                (scan_id, State.PENDING, State.RUNNING),
            ).fetchall()
            for job in jobs:
                self._transition(db, job["id"], State.CANCELLED)
            return [job["id"] for job in jobs]


def consolidate(reports: Iterable[tuple[str, str, dict[str, Any]]]) -> dict[str, Any]:
    verified: dict[tuple[Any, ...], dict[str, Any]] = {}
    rejected = []
    unresolved = []
    duplicates = 0
    for agent, job_id, report in reports:
        for row in report.get("verified", []):
            # Screenshot paths and hashes identify the individual evidence, which each
            # source retains. The signed replay's operands and actual values identify the defect.
            assertion = row.get("assertion")
            if not assertion or not row.get("verifier_evidence"):
                unresolved.append({"agent": agent, "job_id": job_id, "finding": row})
                continue
            key = (
                row["journey"],
                row["oracle_id"],
                assertion["property"],
                assertion.get("item"),
                assertion.get("quantity"),
                row["expected"],
                row["observed"],
            )
            source = {"agent": agent, "job_id": job_id, "finding": row}
            if key in verified:
                duplicates += 1
                verified[key]["sources"].append(source)
            else:
                verified[key] = {
                    "assertion": assertion,
                    "expected": row["expected"],
                    "observed": row["observed"],
                    "sources": [source],
                }
        for row in report.get("invalid_findings", []):
            rejected.append({"agent": agent, "job_id": job_id, "finding": row})
        for row in report.get("unresolved", []):
            claims = rejected if row["reason"] in REJECTED_REASONS else unresolved
            claims.append({"agent": agent, "job_id": job_id, "finding": row})
    return {
        "verified": list(verified.values()),
        "duplicate_count": duplicates,
        "rejected": rejected,
        "unresolved": unresolved,
    }


def activity(root: Path, task: TaskRecord) -> list[dict[str, Any]]:
    if not task.attempts:
        return []
    path = root / task.job.id / str(task.job.attempt) / "actions.jsonl"
    actions = []
    if path.is_file():
        with path.open(encoding="utf-8") as log:
            for line in log:
                try:
                    entry = json.loads(line)
                    actions.append(
                        {"description": describe_action(entry), "status": entry["outcome"]}
                    )
                except (KeyError, ValueError):
                    # A currently running worker may be appending a record.
                    continue
    return actions


def agent_record(
    perspective: Perspective, task: TaskRecord, ledger: BudgetLedger, account: Account, root: Path
) -> dict[str, Any]:
    attempt = task.attempts[-1] if task.attempts else None
    stopping = bool(
        attempt
        and task.job.state == State.CANCELLED
        and attempt.stopped_at is None
        and attempt.lease_until > time.time()
    )
    finished_at = None
    if attempt:
        finished_at = (
            attempt.stopped_at if task.job.state == State.CANCELLED else attempt.finished_at
        )
    return {
        **perspective.identity(),
        "id": task.job.id,
        "state": task.job.state,
        "error_code": task.job.error_code,
        "started_at": attempt.started_at if attempt else None,
        "finished_at": finished_at,
        "stopping": stopping,
        "usage": ledger.job_usage(account),
        "actions": activity(root, task),
    }
