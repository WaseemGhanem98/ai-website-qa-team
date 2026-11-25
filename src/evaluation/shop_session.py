"""Run the trusted deterministic comparison on fresh loopback shop instances."""

import socket
import threading
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import uvicorn
from fastapi import FastAPI

from benchmark.shop.app import create_shop
from benchmark.shop.controls import SHOP_CONTROLS
from benchmark.shop.detector import SCRIPTS, SECRETS
from benchmark.shop.manifest import Scenario
from benchmark.shop.oracles import SHOP_ORACLES
from src.browser.gateway import Scope
from src.control_plane.engine import ControlPlane
from src.control_plane.evidence import read_attempt_actions
from src.control_plane.models import Job, JobRequest, State
from src.control_plane.process_worker import ProcessWorker
from src.control_plane.store import Store
from src.evaluation.runner import Executor, Prepare, WorkerAssignment, WorkerReceipt
from src.verification.gate import Gate
from src.verification.service import ReportStore, VerificationService
from src.verification.verifier import VerdictSigner, Verifier


@contextmanager
def serve_loopback(app: FastAPI) -> Iterator[str]:
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not server.started:
            if not thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError("server_failed_to_start")
            time.sleep(0.01)
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        listener.close()


def baseline_shop(scratch: Path) -> Prepare:
    """Keep each worker's shop, reset port, database and artifacts independent."""
    scratch.mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def prepare(scenario: Scenario) -> AsyncIterator[Executor]:
        async def execute(task: WorkerAssignment) -> WorkerReceipt:
            if task.fixed_claim is not None:
                raise ValueError("baseline_does_not_emit_fixed_claim")
            maximum_actions = sum(
                len(SHOP_CONTROLS[journey][control]) + 2
                for journey in task.journeys
                for control in SCRIPTS[journey]
            )
            if task.budget.actions < maximum_actions:
                return WorkerReceipt("behavioral_failure")
            with TemporaryDirectory(prefix="worker-", dir=scratch) as directory:
                return await _run_baseline(task, scenario, Path(directory))

        yield execute

    return prepare


async def _run_baseline(task: WorkerAssignment, scenario: Scenario, root: Path) -> WorkerReceipt:
    shop = create_shop(frozenset(scenario.defects))
    with serve_loopback(shop.app) as target, serve_loopback(shop.admin) as admin:
        artifacts = root / "detector"
        database = str(root / "queue.sqlite3")
        store = Store(database)
        reports = ReportStore(database)
        plane = ControlPlane(store)
        plane.register(
            ProcessWorker(
                "deterministic-baseline",
                factory="benchmark.shop.detector:baseline_factory",
                config={"origin": target, "artifacts": str(artifacts)},
                artifacts=artifacts,
            )
        )

        async def reset() -> None:
            async with httpx.AsyncClient(
                trust_env=False, follow_redirects=False, timeout=5
            ) as client:
                (await client.post(f"{admin}/reset")).raise_for_status()

        signer = VerdictSigner.generate()
        verifier = Verifier(
            scope=Scope(origin=target),
            detector_artifacts=artifacts,
            verifier_artifacts=root / "verifier",
            secrets=SECRETS,
            oracles=SHOP_ORACLES,
            reset=reset,
            signer=signer,
        )
        service = VerificationService(
            reports=reports,
            gate=Gate(signer),
            verifier=verifier,
            artifacts=artifacts,
        )
        actions = 0
        completed: list[Job] = []
        for journey in task.journeys:
            await reset()
            store.create(
                JobRequest(
                    target_url=target,
                    authorized=True,
                    journey=journey,
                    timeout_seconds=min(task.budget.seconds, 120),
                )
            )
            job = await plane.process_one()
            if job is not None and job.state == State.TIMED_OUT:
                raise TimeoutError("baseline_attempt_timeout")
            if job is None or job.state != State.COMPLETED:
                # Let the evaluation runner mark usage unobserved for a failed or lost attempt.
                raise RuntimeError("baseline_attempt_incomplete")
            completed.append(job)
            actions += len(read_attempt_actions(artifacts, job.id, job.attempt))
        await service.run_once()
        saved = tuple(reports.get(row.id, row.attempt) for row in completed)
        if any(report is None for report in saved):
            raise RuntimeError("baseline_report_missing")
        return WorkerReceipt(
            "completed",
            objectives=task.journeys,
            reports=tuple(report for report in saved if report is not None),
            actions=actions,
        )
