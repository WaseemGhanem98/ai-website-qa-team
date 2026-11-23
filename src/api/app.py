import asyncio
import os
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, HTTPException

from src.control_plane.engine import ControlPlane
from src.control_plane.models import Job, JobRequest, Result
from src.control_plane.process_worker import ProcessWorker
from src.control_plane.store import Store


def create_app(
    db_path: str | None = None,
    *,
    auto_dispatch: bool = True,
    benchmark_url: str | None = None,
    artifacts: Path | None = None,
    concurrency: int | None = None,
) -> FastAPI:
    origin = benchmark_url or os.environ.get("QA_BENCHMARK_URL") or "http://127.0.0.1:8001"
    origin = JobRequest(target_url=origin, authorized=True).target_url
    store = Store(db_path or os.environ.get("QA_DB") or "var/qa.sqlite3")
    slots = concurrency if concurrency is not None else int(os.getenv("QA_CONCURRENCY", "1"))
    root = (artifacts or Path(os.getenv("QA_ARTIFACTS", "var/artifacts"))).resolve()
    plane = ControlPlane(store, concurrency=slots)
    for number in range(1, slots + 1):
        plane.register(
            ProcessWorker(
                f"deterministic-playwright-login-{number}",
                factory="src.control_plane.process_entry:login_factory",
                config={"origin": origin, "artifacts": str(root)},
                artifacts=root,
            )
        )
    dispatcher: asyncio.Task[None] | None = None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        nonlocal dispatcher
        dispatcher = asyncio.create_task(plane.run()) if auto_dispatch else None
        try:
            yield
        finally:
            if dispatcher:
                dispatcher.cancel()
                with suppress(asyncio.CancelledError, ExceptionGroup):
                    await dispatcher

    app = FastAPI(title="AI Website QA Team — local foundation", lifespan=lifespan)
    app.state.plane = plane

    @app.get("/health")
    def health() -> dict[str, str]:
        if dispatcher is not None and dispatcher.done():
            raise HTTPException(503, "Dispatcher unavailable")
        return {"status": "ok", "mode": "local-benchmark-only"}

    @app.post("/jobs", response_model=Job, status_code=201)
    def create_job(request: JobRequest) -> Job:
        if request.target_url != origin:
            raise HTTPException(422, "Target differs from configured benchmark")
        return store.create(request, retry_safe=True)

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

    return app


app = create_app()
