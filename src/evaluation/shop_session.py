"""Run the trusted deterministic comparison on fresh loopback shop instances."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import httpx

from benchmark.shop.app import create_shop
from benchmark.shop.controls import SHOP_CONTROLS
from benchmark.shop.detector import SCRIPTS, SECRETS
from benchmark.shop.manifest import Scenario
from benchmark.shop.oracles import SHOP_ORACLES
from scripts.loopback import serve_loopback
from src.browser.gateway import Scope
from src.control_plane.engine import ControlPlane
from src.control_plane.evidence import read_attempt_actions
from src.control_plane.models import Job, JobRequest, State
from src.control_plane.process_worker import ProcessWorker
from src.control_plane.store import Store
from src.evaluation.runner import Executor, Prepare, WorkerAssignment, WorkerReceipt
from src.harnesses.contracts import Limits
from src.verification.gate import Gate
from src.verification.service import ReportStore, VerificationService
from src.verification.verifier import VerdictSigner, Verifier


def baseline_shop(scratch: Path) -> Prepare:
    """Keep each worker's shop, reset port, database and artifacts independent."""
    return _shop(scratch, scripted=False)


def scripted_shop(scratch: Path) -> Prepare:
    """Use the separately reviewed #53 factory on the same fixture-only boundary."""
    if find_spec("src.harnesses.scripted_shop") is None:
        raise ValueError("scripted_team_harness_required")
    return _shop(scratch, scripted=True)


def _shop(scratch: Path, *, scripted: bool) -> Prepare:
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
            if scripted:
                maximum_actions = sum(
                    Limits().actions
                    * max(len(sequence) + 2 for sequence in SHOP_CONTROLS[j].values())
                    for j in task.journeys
                )
            if task.budget.actions < maximum_actions:
                return WorkerReceipt("behavioral_failure")
            with TemporaryDirectory(prefix="worker-", dir=scratch) as directory:
                return await _run_shop(task, scenario, Path(directory), scripted=scripted)

        yield execute

    return prepare


async def _run_shop(
    task: WorkerAssignment, scenario: Scenario, root: Path, *, scripted: bool
) -> WorkerReceipt:
    shop = create_shop(frozenset(scenario.defects))
    with serve_loopback(shop.app) as target, serve_loopback(shop.admin) as admin:
        artifacts = root / "detector"
        database = str(root / "queue.sqlite3")
        store = Store(database)
        reports = ReportStore(database)
        plane = ControlPlane(store)
        plane.register(
            ProcessWorker(
                "scripted-team" if scripted else "deterministic-baseline",
                factory=(
                    "src.harnesses.scripted_shop:scripted_factory"
                    if scripted
                    else "benchmark.shop.detector:baseline_factory"
                ),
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
        label: Literal["scripted, knows expected values"] | None = None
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
            if scripted:
                if (
                    job.result is None
                    or job.result.model_dump().get("detector_label")
                    != "scripted, knows expected values"
                ):
                    raise RuntimeError("scripted_provenance_missing")
                label = "scripted, knows expected values"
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
            detector_label=label,
        )
