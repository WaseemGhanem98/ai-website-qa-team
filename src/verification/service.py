"""Verification inside the control plane: every completed attempt gets a gate-built report.

The service runs beside the dispatcher. It reads completed jobs (read-only on the jobs table),
turns each Result finding into a Candidate from the gateway's own records, verifies every
candidate in fresh browser contexts, publishes through the gate, and stores the report under
(job, attempt). A job with no findings gets an empty report without starting a browser.
"""

import asyncio
import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from src.control_plane.models import Result
from src.reporting.report import UNTRUSTED, build_report
from src.verification.candidates import CandidateError, candidate_from_evidence
from src.verification.gate import Gate
from src.verification.models import Candidate
from src.verification.verifier import Verifier


class ReportStore:
    def __init__(self, path: str):
        self.path = path
        with self._db() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS reports (
                       job_id TEXT NOT NULL, attempt INTEGER NOT NULL, report TEXT NOT NULL,
                       created REAL NOT NULL, PRIMARY KEY (job_id, attempt))"""
            )

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=5)
        try:
            with db:
                yield db
        finally:
            db.close()

    def pending(self, limit: int = 20) -> list[tuple[str, int, str]]:
        with self._db() as db:
            rows = db.execute(
                """SELECT j.id, j.attempt, j.result FROM jobs j
                   LEFT JOIN reports r ON r.job_id = j.id AND r.attempt = j.attempt
                   WHERE j.state = 'COMPLETED' AND j.result IS NOT NULL AND r.job_id IS NULL
                   ORDER BY j.rowid LIMIT ?""",
                (limit,),
            ).fetchall()
        return [(row[0], int(row[1]), row[2]) for row in rows]

    def save(self, job_id: str, attempt: int, report: dict[str, Any]) -> None:
        with self._db() as db:
            db.execute(
                "INSERT OR IGNORE INTO reports VALUES (?,?,?,?)",
                (job_id, attempt, json.dumps(report), time.time()),
            )

    def get(self, job_id: str, attempt: int) -> dict[str, Any] | None:
        with self._db() as db:
            row = db.execute(
                "SELECT report FROM reports WHERE job_id=? AND attempt=?", (job_id, attempt)
            ).fetchone()
        return json.loads(row[0]) if row else None


class VerificationService:
    def __init__(
        self,
        *,
        reports: ReportStore,
        verifier: Verifier,
        gate: Gate,
        artifacts: Path,
        include_assertion_identity: bool = False,
    ):
        if verifier.credit_basis != gate.credit_basis:
            raise ValueError("credit_basis_mismatch")
        self.reports = reports
        self.verifier = verifier
        self.gate = gate
        self.artifacts = artifacts.resolve()
        self.include_assertion_identity = include_assertion_identity

    async def run_once(self) -> int:
        pending = self.reports.pending()
        for job_id, attempt, result_json in pending:
            result = Result.model_validate_json(result_json)
            candidates: list[Candidate] = []
            invalid: list[dict[str, str | None]] = []
            for finding in result.findings:
                assertion = (
                    finding.assertion if self.gate.credit_basis == "replay_assertion" else None
                )
                try:
                    candidates.append(
                        candidate_from_evidence(
                            artifacts=self.artifacts,
                            job_id=job_id,
                            attempt=attempt,
                            finding_id=finding.finding_id,
                            journey=finding.journey,
                            title=finding.title,
                            claim=finding.claim,
                            evidence_ref=finding.evidence_ref,
                            assertion=assertion,
                        )
                    )
                except CandidateError as error:
                    invalid.append(
                        {
                            "finding_id": finding.finding_id,
                            "reason": str(error),
                            "property": assertion.property if assertion is not None else None,
                            "claim": UNTRUSTED + finding.claim,
                        }
                    )
            verdicts = [await self.verifier.verify(candidate) for candidate in candidates]
            outcome = self.gate.publish(job_id, candidates, verdicts)
            report = build_report(outcome, detector_artifacts=self.artifacts).model_dump(
                mode="json"
            )
            if self.include_assertion_identity:
                for row, verified in zip(report["verified"], outcome.verified, strict=True):
                    assertion = verified.verdict.assertion
                    row["assertion"] = assertion.model_dump(mode="json") if assertion else None
            report["attempt"] = attempt
            report["invalid_findings"] = invalid
            self.reports.save(job_id, attempt, report)
        return len(pending)

    async def run(self) -> None:
        while True:
            if not await self.run_once():
                await asyncio.sleep(0.25)
