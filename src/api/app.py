import asyncio
import os
from collections.abc import Awaitable, Callable, Mapping
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from fastapi import FastAPI, HTTPException
from pydantic import Field

from src.api.deep_scan import DeepScanConfig, DeepScans
from src.api.operator import OperatorIdentity, operator_routes
from src.api.operator_config import load_operator_tokens
from src.control_plane.attempts import Batch
from src.control_plane.engine import ControlPlane
from src.control_plane.escalation import Escalations
from src.control_plane.models import Job, JobRequest, Journey, Result, StrictModel
from src.control_plane.process_worker import ProcessWorker
from src.control_plane.store import Store
from src.verification.service import ReportStore, VerificationService

if TYPE_CHECKING:
    from src.browser.gateway import Scope
    from src.verification.models import OracleSuite


class BatchRequest(StrictModel):
    """A Swarm: one specialist job per journey, on the configured shop, under one batch id."""

    target_url: str = Field(max_length=200)
    journeys: list[Journey] = Field(max_length=8)
    authorized: Literal[True]
    timeout_seconds: float = Field(default=20, ge=0.01, le=120, allow_inf_nan=False)


def _batch_body(batch: Batch) -> dict[str, Any]:
    return {
        "id": batch.id,
        "jobs": [
            {"id": task.job.id, "journey": task.job.request.journey, "state": task.job.state}
            for task in batch.tasks
        ],
    }


def create_app(
    db_path: str | None = None,
    *,
    auto_dispatch: bool = True,
    benchmark_url: str | None = None,
    artifacts: Path | None = None,
    concurrency: int | None = None,
    benchmark: Literal["login-fixture", "shop", "oscar"] | None = None,
    operator_tokens: Mapping[str, OperatorIdentity] | None = None,
    shop_detector: Literal["baseline", "scripted-team", "ai-model"] | None = None,
    deep_scan: DeepScanConfig | None = None,
) -> FastAPI:
    if operator_tokens is None:
        operator_tokens = load_operator_tokens()
    kind = benchmark or os.environ.get("QA_BENCHMARK_KIND", "login-fixture")
    if kind not in ("login-fixture", "shop", "oscar"):
        raise ValueError("QA_BENCHMARK_KIND must be login-fixture, shop or oscar")
    detector = shop_detector or os.getenv("QA_SHOP_DETECTOR", "baseline")
    if detector not in {"baseline", "scripted-team", "ai-model"} or (
        detector != "baseline" and kind != "shop"
    ):
        raise ValueError("invalid_shop_detector")
    # Shop mode runs the no-cost baseline detector for every journey. Oscar mode runs the
    # same detector with the local Django Oscar shop's controls and checks (Cart only).
    factory, label = {
        "shop": ("benchmark.shop.detector:baseline_factory", "baseline-detector"),
        "oscar": ("benchmark.oscar.detector:baseline_factory", "baseline-detector"),
        "login-fixture": (
            "src.control_plane.process_entry:login_factory",
            "deterministic-playwright-login",
        ),
    }[kind]
    if detector == "scripted-team":
        factory, label = "src.harnesses.scripted_shop:scripted_factory", "scripted-team"
    if detector == "ai-model":
        factory, label = "src.harnesses.live_shop:live_factory", "ai-model"
    origin = benchmark_url or os.environ.get("QA_BENCHMARK_URL") or "http://127.0.0.1:8001"
    origin = JobRequest(target_url=origin, authorized=True).target_url
    database = db_path or os.environ.get("QA_DB") or "var/qa.sqlite3"
    store = Store(database)
    reports = ReportStore(database)
    slots = concurrency if concurrency is not None else int(os.getenv("QA_CONCURRENCY", "1"))
    root = (artifacts or Path(os.getenv("QA_ARTIFACTS", "var/artifacts"))).resolve()
    plane = ControlPlane(store, concurrency=slots)
    config = {"origin": origin, "artifacts": str(root)}
    if detector == "ai-model":
        config.update(_ai_model_config(database))
    for number in range(1, slots + 1):
        plane.register(
            ProcessWorker(f"{label}-{number}", factory=factory, config=config, artifacts=root)
        )
    verification = (
        _shop_verification(origin, root, reports)
        if kind == "shop"
        else _oscar_verification(origin, root, reports)
        if kind == "oscar"
        else None
    )
    if deep_scan is None and (token := os.environ.get("QA_DEEP_SCAN_TOKEN")):
        if detector != "ai-model":
            raise ValueError("deep_scan_requires_ai_model")
        from src.harnesses.live_openai import LiveOpenAIModel

        deep_scan = DeepScanConfig(
            token=token,
            scan_cap=int(os.environ["QA_DEEP_SCAN_CAP_MICROUSD"]),
            total_cap=int(os.environ["QA_DEEP_SCAN_TOTAL_CAP_MICROUSD"]),
            model=LiveOpenAIModel(Path(config["key_file"])),
        )
    if deep_scan is not None and kind != "shop":
        raise ValueError("deep_scan_requires_benchmark_shop")
    scans = DeepScans(database, origin, root, deep_scan) if deep_scan else None

    dispatcher: asyncio.Task[None] | None = None
    verifier_task: asyncio.Task[None] | None = None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        nonlocal dispatcher, verifier_task
        dispatcher = asyncio.create_task(plane.run()) if auto_dispatch else None
        if auto_dispatch and verification is not None:
            verifier_task = asyncio.create_task(verification.run())
        if auto_dispatch and scans is not None:
            scans.dispatcher = asyncio.create_task(scans.plane.run())
            scans.verifier = asyncio.create_task(scans.verification.run())
        try:
            yield
        finally:
            tasks: tuple[asyncio.Task[None] | None, ...] = (verifier_task, dispatcher)
            if scans is not None:
                tasks += (scans.verifier, scans.dispatcher)
            for task in tasks:
                if task:
                    task.cancel()
                    with suppress(asyncio.CancelledError, ExceptionGroup):
                        await task

    app = FastAPI(title="AI Website QA Team — local foundation", lifespan=lifespan)
    app.state.plane = plane
    if scans is not None:
        app.include_router(scans.router())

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
        if kind == "oscar" and request.journey not in ("search", "cart"):
            raise HTTPException(422, "The Oscar shop supports the search and cart journeys")
        return store.create(request, retry_safe=detector == "baseline")

    @app.post("/batches", status_code=201)
    def create_batch(request: BatchRequest) -> dict[str, Any]:
        try:
            single = JobRequest(
                target_url=request.target_url,
                authorized=True,
                timeout_seconds=request.timeout_seconds,
            )
        except ValueError:
            raise HTTPException(422, "Target differs from configured benchmark") from None
        if single.target_url != origin:
            raise HTTPException(422, "Target differs from configured benchmark")
        if kind != "shop":
            raise HTTPException(422, "Swarm runs on the benchmark shop only")
        journeys = request.journeys
        if not 1 <= len(journeys) <= 3 or len(set(journeys)) != len(journeys):
            raise HTTPException(422, "Swarm journeys must be 1 to 3 distinct journeys")
        return _batch_body(plane.submit_specialists(single, journeys))

    @app.get("/batches/{identifier}")
    def get_batch(identifier: str) -> dict[str, Any]:
        try:
            return _batch_body(store.collect(identifier))
        except KeyError:
            raise HTTPException(404, "Batch not found") from None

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

    async def no_reset() -> None:
        # The shop's admin reset clears every session, including a detector job that the
        # dispatcher may be running right now. Verification relies on a fresh browser context
        # (and so a fresh session) per oracle instead. Offline evaluation, which runs trials
        # one at a time, resets through the admin port.
        return None

    return _verification(Scope(origin=origin), SECRETS, SHOP_ORACLES, no_reset, root, reports)


def _ai_model_config(database: str) -> dict[str, str]:
    """The key file's path (never the key) and the spending caps, for the worker process."""
    from src.harnesses.live_openai import check_key_file

    configured = os.environ.get("QA_AI_KEY_FILE")
    if not configured:  # no default path: the launcher names the file explicitly
        raise ValueError("ai_key_file_missing")
    key_file = Path(configured).resolve()
    check_key_file(key_file)
    return {
        "key_file": str(key_file),
        "ledger": database,
        "job_cap_microusd": os.environ.get("QA_AI_JOB_CAP_MICROUSD", "500000"),
        "run_cap_microusd": os.environ.get("QA_AI_RUN_CAP_MICROUSD", "5000000"),
    }


def _oscar_verification(origin: str, root: Path, reports: ReportStore) -> VerificationService:
    """Verifier for the local Django Oscar shop: its own oracles, scope and no secrets."""
    from benchmark.oscar.controls import oscar_scope
    from benchmark.oscar.oracles import OSCAR_ORACLES

    async def no_reset() -> None:
        # Oscar keeps each cart in its own session, and every oracle runs in a fresh browser
        # context, so nothing needs resetting between oracles.
        return None

    return _verification(oscar_scope(origin), {}, OSCAR_ORACLES, no_reset, root, reports)


def _verification(
    scope: "Scope",
    secrets: Mapping[str, str],
    oracles: "OracleSuite",
    reset: Callable[[], Awaitable[None]],
    root: Path,
    reports: ReportStore,
) -> VerificationService:
    from src.verification.gate import Gate
    from src.verification.verifier import VerdictSigner, Verifier

    signer = VerdictSigner.generate()
    verifier = Verifier(
        scope=scope,
        detector_artifacts=root,
        verifier_artifacts=root / "verification",
        secrets=secrets,
        oracles=oracles,
        reset=reset,
        signer=signer,
    )
    return VerificationService(
        reports=reports, verifier=verifier, gate=Gate(signer), artifacts=root
    )


app = create_app()
