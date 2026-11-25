import asyncio
import os
from collections.abc import Mapping
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException

from src.api.operator import OperatorIdentity, operator_routes
from src.api.operator_config import load_operator_tokens
from src.control_plane.engine import ControlPlane
from src.control_plane.escalation import Escalations
from src.control_plane.models import Job, JobRequest, Result
from src.control_plane.process_worker import ProcessWorker
from src.control_plane.store import Store
from src.verification.service import ReportStore, VerificationService


def create_app(
    db_path: str | None = None,
    *,
    auto_dispatch: bool = True,
    benchmark_url: str | None = None,
    artifacts: Path | None = None,
    concurrency: int | None = None,
    benchmark: Literal["login-fixture", "shop"] | None = None,
    operator_tokens: Mapping[str, OperatorIdentity] | None = None,
    shop_detector: Literal["baseline", "scripted-team"] | None = None,
) -> FastAPI:
    if operator_tokens is None:
        operator_tokens = load_operator_tokens()
    kind = benchmark or os.environ.get("QA_BENCHMARK_KIND", "login-fixture")
    if kind not in ("login-fixture", "shop"):
        raise ValueError("QA_BENCHMARK_KIND must be login-fixture or shop")
    detector = shop_detector or os.getenv("QA_SHOP_DETECTOR", "baseline")
    if detector not in {"baseline", "scripted-team"} or (
        detector == "scripted-team" and kind != "shop"
    ):
        raise ValueError("invalid_shop_detector")
    # Shop mode runs the no-cost baseline detector for every journey.
    factory, label = (
        ("benchmark.shop.detector:baseline_factory", "baseline-detector")
        if kind == "shop"
        else ("src.control_plane.process_entry:login_factory", "deterministic-playwright-login")
    )
    if detector == "scripted-team":
        factory, label = "src.harnesses.scripted_shop:scripted_factory", "scripted-team"
    origin = benchmark_url or os.environ.get("QA_BENCHMARK_URL") or "http://127.0.0.1:8001"
    origin = JobRequest(target_url=origin, authorized=True).target_url
    database = db_path or os.environ.get("QA_DB") or "var/qa.sqlite3"
    store = Store(database)
    reports = ReportStore(database)
    slots = concurrency if concurrency is not None else int(os.getenv("QA_CONCURRENCY", "1"))
    root = (artifacts or Path(os.getenv("QA_ARTIFACTS", "var/artifacts"))).resolve()
    plane = ControlPlane(store, concurrency=slots)
    for number in range(1, slots + 1):
        plane.register(
            ProcessWorker(
                f"{label}-{number}",
                factory=factory,
                config={"origin": origin, "artifacts": str(root)},
                artifacts=root,
            )
        )
    verification = _shop_verification(origin, root, reports) if kind == "shop" else None
    dispatcher: asyncio.Task[None] | None = None
    verifier_task: asyncio.Task[None] | None = None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        nonlocal dispatcher, verifier_task
        dispatcher = asyncio.create_task(plane.run()) if auto_dispatch else None
        if auto_dispatch and verification is not None:
            verifier_task = asyncio.create_task(verification.run())
        try:
            yield
        finally:
            for task in (verifier_task, dispatcher):
                if task:
                    task.cancel()
                    with suppress(asyncio.CancelledError, ExceptionGroup):
                        await task

    app = FastAPI(title="AI Website QA Team — local foundation", lifespan=lifespan)
    app.state.plane = plane

    @app.get("/health")
    def health() -> dict[str, str]:
        if dispatcher is not None and dispatcher.done():
            raise HTTPException(503, "Dispatcher unavailable")
        if verifier_task is not None and verifier_task.done():
            raise HTTPException(503, "Verification unavailable")
        return {"status": "ok", "mode": "local-benchmark-only"}

    @app.post("/jobs", response_model=Job, status_code=201)
    def create_job(request: JobRequest) -> Job:
        if request.target_url != origin:
            raise HTTPException(422, "Target differs from configured benchmark")
        if kind == "login-fixture" and request.journey != "login":
            raise HTTPException(422, "The login fixture only supports the login journey")
        return store.create(request, retry_safe=detector == "baseline")

    @app.get("/jobs/{identifier}", response_model=Job)
    def get_job(identifier: str) -> Job:
        try:
            return store.get(identifier)
        except KeyError:
            raise HTTPException(404, "Job not found") from None

    @app.get("/jobs/{identifier}/result", response_model=Result)
    def get_result(identifier: str) -> Result:
        job = get_job(identifier)
        if job.result is None:
            raise HTTPException(409, "Result not available")
        return job.result

    @app.get("/jobs/{identifier}/report")
    def get_report(identifier: str) -> dict[str, Any]:
        job = get_job(identifier)
        if verification is None:
            raise HTTPException(501, "Independent verification is not configured for this target")
        report = reports.get(identifier, job.attempt)
        if report is None:
            raise HTTPException(409, "Report not available yet")
        return report

    @app.post("/jobs/{identifier}/cancel", response_model=Job)
    async def cancel(identifier: str) -> Job:
        get_job(identifier)
        try:
            return await plane.cancel(identifier)
        except ValueError as error:
            raise HTTPException(409, str(error)) from None

    @app.post("/jobs/{identifier}/resume", response_model=Job)
    async def resume(identifier: str) -> Job:
        get_job(identifier)
        try:
            return await plane.resume(identifier)
        except ValueError as error:
            raise HTTPException(409, str(error)) from None

    if operator_tokens is not None:
        app.include_router(
            operator_routes(Escalations(database, require_live_attempt=True), operator_tokens)
        )
    return app


def _shop_verification(origin: str, root: Path, reports: ReportStore) -> VerificationService:
    """Verifier and gate for the shop benchmark. Imported lazily: only shop mode needs them."""
    from benchmark.shop.detector import SECRETS
    from benchmark.shop.oracles import SHOP_ORACLES
    from src.browser.gateway import Scope
    from src.verification.gate import Gate
    from src.verification.verifier import VerdictSigner, Verifier

    async def no_reset() -> None:
        # The shop's admin reset clears every session, including a detector job that the
        # dispatcher may be running right now. Verification relies on a fresh browser context
        # (and so a fresh session) per oracle instead. Offline evaluation, which runs trials
        # one at a time, resets through the admin port.
        return None

    signer = VerdictSigner.generate()
    verifier = Verifier(
        scope=Scope(origin=origin),
        detector_artifacts=root,
        verifier_artifacts=root / "verification",
        secrets=SECRETS,
        oracles=SHOP_ORACLES,
        reset=no_reset,
        signer=signer,
    )
    return VerificationService(
        reports=reports, verifier=verifier, gate=Gate(signer), artifacts=root
    )


app = create_app()
