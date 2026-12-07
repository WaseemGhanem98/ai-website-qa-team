"""Authenticated web-to-control-plane contract for the isolated Deep Scan runtime."""

import asyncio
import hmac
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException

from benchmark.shop.assertions import SHOP_ASSERTIONS
from benchmark.shop.detector import SECRETS
from benchmark.shop.oracles import SHOP_ORACLES
from src.browser.gateway import Scope
from src.control_plane.attempts import Batch
from src.control_plane.budget import BudgetLedger
from src.control_plane.deep_scan import DeepScanStore, agent_record, consolidate
from src.control_plane.deep_scan_roles import PERSPECTIVES
from src.control_plane.deep_scan_worker import DeepScanWorker
from src.control_plane.engine import ControlPlane
from src.control_plane.isolated_team import detector_sandbox_available
from src.control_plane.models import JobRequest, State
from src.harnesses.live_openai import LiveOpenAIModel
from src.verification.gate import Gate
from src.verification.service import ReportStore, VerificationService
from src.verification.verifier import VerdictSigner, Verifier


class ScanRequest(JobRequest):
    timeout_seconds: Literal[90] = 90
    fleet_size: Literal[3] = 3


@dataclass(frozen=True)
class DeepScanConfig:
    token: str = field(repr=False)
    scan_cap: int
    total_cap: int
    model: LiveOpenAIModel = field(repr=False)

    def __post_init__(self) -> None:
        minimum = 3 * self.model.pricing.reservation
        if (
            not re.fullmatch(r"[!-~]{32,256}", self.token)
            or not minimum <= self.scan_cap <= self.total_cap <= 20_000_000
        ):
            raise ValueError("invalid_deep_scan_configuration")


class DeepScans:
    def __init__(
        self,
        database: str,
        origin: str,
        artifacts: Path,
        config: DeepScanConfig,
    ):
        if not detector_sandbox_available():
            raise ValueError("deep_scan_detector_sandbox_unavailable")
        self.config = config
        self.origin = origin
        self.root = artifacts / "deep-scan"
        self.store = DeepScanStore(database + ".deep-scan")
        self.ledger = BudgetLedger(self.store.path)
        self.ledger.configure_total_cap(config.total_cap)
        self.reports = ReportStore(self.store.path)
        self.plane = ControlPlane(self.store, concurrency=len(PERSPECTIVES))
        for lane in range(1, len(PERSPECTIVES) + 1):
            self.plane.register(
                DeepScanWorker(
                    f"deep-scan-{lane}",
                    store=self.store,
                    ledger=self.ledger,
                    model=config.model,
                    origin=origin,
                    artifacts=self.root,
                )
            )

        async def no_reset() -> None:
            # Each browser has its own application session on the loopback benchmark.
            return None

        signer = VerdictSigner.generate()
        verifier = Verifier(
            scope=Scope(origin=origin),
            detector_artifacts=self.root,
            verifier_artifacts=self.root / "verification",
            secrets=SECRETS,
            oracles=SHOP_ORACLES,
            reset=no_reset,
            signer=signer,
            credit_basis="replay_assertion",
            assertions=SHOP_ASSERTIONS,
        )
        self.verification = VerificationService(
            reports=self.reports,
            verifier=verifier,
            gate=Gate(signer, credit_basis="replay_assertion"),
            artifacts=self.root,
            include_assertion_identity=True,
        )
        self.dispatcher: asyncio.Task[None] | None = None
        self.verifier: asyncio.Task[None] | None = None

    def public_config(self) -> dict[str, Any]:
        return {
            "model": self.config.model.label,
            "target": self.origin,
            "fleet_size": len(PERSPECTIVES),
            "agents": [perspective.identity() for perspective in PERSPECTIVES],
            "scan_cap": self.config.scan_cap,
            "total_cap": self.config.total_cap,
            "available": bool(
                self.dispatcher
                and not self.dispatcher.done()
                and self.verifier
                and not self.verifier.done()
            ),
        }

    def snapshot(self, tenant: str, scan: Batch) -> dict[str, Any]:
        agents = []
        reports = []
        verifying = False
        perspectives = self.store.perspectives_for(scan.id)
        for perspective, task in zip(perspectives, scan.tasks, strict=True):
            name = perspective.name
            job = task.job
            record = agent_record(
                perspective, task, self.ledger, self.store.budget_for(job.id)[0], self.root
            )
            if job.state == State.COMPLETED:
                report = self.reports.get(job.id, job.attempt)
                if report is not None:
                    reports.append((name, job.id, report))
                    record["verification"] = "complete"
                elif self.verifier is not None and not self.verifier.done():
                    verifying = True
                    record["verification"] = "pending"
                else:
                    rows = (
                        [
                            {"finding_id": f.finding_id, "reason": "not_verified"}
                            for f in job.result.findings
                        ]
                        if job.result
                        else []
                    )
                    reports.append((name, job.id, {"unresolved": rows}))
                    record["verification"] = "unavailable"
            agents.append(record)
        return {
            "id": scan.id,
            "journey": scan.tasks[0].job.request.journey,
            "target": scan.tasks[0].job.request.target_url,
            "agents": agents,
            "pending": not scan.done or verifying or any(record["stopping"] for record in agents),
            "model": self.config.model.label,
            "scan_cap": self.store.budget_for(scan.tasks[0].job.id)[1],
            "usage": self.ledger.run_usage(tenant, scan.id, since=0),
            "summary": consolidate(reports),
        }

    def router(self) -> APIRouter:
        router = APIRouter(prefix="/deep-scans")

        def tenant_authority(
            authorization: Annotated[str, Header()] = "",
            x_qa_tenant: Annotated[str, Header()] = "",
        ) -> str:
            if (
                not authorization.isascii()
                or not hmac.compare_digest(authorization, f"Bearer {self.config.token}")
                or not re.fullmatch(r"[a-z][a-z0-9_-]{1,31}", x_qa_tenant)
            ):
                raise HTTPException(401, "Deep Scan authentication required")
            return x_qa_tenant

        def owned(tenant: str, scan_id: str) -> Batch:
            try:
                return self.store.read(tenant, scan_id)
            except KeyError:
                raise HTTPException(404, "Deep Scan not found") from None

        @router.get("/config")
        def configuration(tenant: Annotated[str, Depends(tenant_authority)]) -> dict[str, Any]:
            return self.public_config()

        @router.get("")
        def history(tenant: Annotated[str, Depends(tenant_authority)]) -> list[str]:
            return self.store.list_ids(tenant)

        @router.post("", status_code=201)
        def launch(
            request: ScanRequest,
            tenant: Annotated[str, Depends(tenant_authority)],
        ) -> dict[str, str]:
            if request.target_url != self.origin:
                raise HTTPException(422, "Target differs from configured benchmark")
            if not self.public_config()["available"]:
                raise HTTPException(503, "Deep Scan is unavailable")
            check = JobRequest(
                target_url=self.origin,
                journey=request.journey,
                authorized=True,
                timeout_seconds=request.timeout_seconds,
            )
            try:
                scan = self.store.launch(tenant, check, cap=self.config.scan_cap)
            except ValueError:
                raise HTTPException(409, "Another Deep Scan is in progress") from None
            return {"id": scan.id}

        @router.get("/{scan_id}")
        def get(scan_id: str, tenant: Annotated[str, Depends(tenant_authority)]) -> dict[str, Any]:
            return self.snapshot(tenant, owned(tenant, scan_id))

        @router.post("/{scan_id}/cancel")
        async def cancel(
            scan_id: str,
            tenant: Annotated[str, Depends(tenant_authority)],
        ) -> dict[str, Any]:
            owned(tenant, scan_id)
            for job_id in self.store.cancel_scan(tenant, scan_id):
                self.plane.signal_cancel(job_id)
            return {"id": scan_id}

        return router
