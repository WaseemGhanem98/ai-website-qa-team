"""Integration candidate: parallel scripted workers, durable accounting and signed reports."""

import asyncio
import json

from benchmark.shop.controls import SHOP_CONTROLS
from src.browser.gateway import Scope
from src.browser.tools import gateway_factory
from src.control_plane.budget import Account, BudgetLedger, RateCard
from src.control_plane.engine import ControlPlane
from src.control_plane.models import JobRequest, State
from src.control_plane.store import Store
from src.harnesses.agent import AgentHarness
from src.harnesses.budgeted_model import BudgetedModel
from src.harnesses.contracts import Limits, ModelCall, Pricing
from src.harnesses.team_worker import TeamAgentWorker
from src.verification.gate import Gate
from src.verification.service import ReportStore, VerificationService
from src.verification.verifier import VerdictSigner
from tests.verification.test_verifier import shop, verifier


async def test_parallel_team_workers_publish_v2_candidates_and_account_for_usage(tmp_path):
    database = str(tmp_path / "queue.sqlite3")
    store = Store(database)
    ledger = BudgetLedger(database)
    artifacts = tmp_path / "detector"
    started = set()
    ready = asyncio.Event()

    class Script:
        pricing = Pricing(
            max_input_tokens=10,
            max_output_tokens=3,
            input_microusd_per_token=1,
            output_microusd_per_token=1,
        )

        def __init__(self, job, controls):
            self.job = job
            self.controls = iter(controls)
            self.used = 0

        async def call(self, system, history, tools):
            started.add(self.job)
            if len(started) == 2:
                ready.set()
            await ready.wait()
            control = next(self.controls, None)
            if control is None:
                name, args = "report", {"outcome": "bug_candidate", "evidence_action": self.used}
            else:
                self.used += 1
                name, args = "activate", {"control": control}
            return ModelCall(name=name, arguments=json.dumps(args), input_tokens=1, output_tokens=1)

    class Worker:
        def __init__(self, name):
            self.name = name

        async def start(self, task):
            journey = task.request.journey
            script = {
                "cart": ("find_ceramic_mug", "add_ceramic_mug", "set_mug_quantity_two"),
                "search": ("search_mug_uppercase",),
            }[journey]
            controls = SHOP_CONTROLS[journey]
            account = Account("fixture", task.id, "local-demo")
            model = BudgetedModel(
                Script(task.id, script), ledger, account, RateCard("offline", "script", "1", 1, 1)
            )
            harness = AgentHarness(
                model=model,
                browser=gateway_factory(
                    scope=Scope(origin=site),
                    artifacts=artifacts,
                    secrets={"qa_password": "demo-password"},
                    controls=controls,
                ),
                origin=site,
                controls=tuple(controls),
                limits=Limits(cost_microusd=25),
                trace_root=artifacts,
            )
            return await TeamAgentWorker(harness, gateway_artifacts=artifacts).start(task)

        async def status(self, job_id):
            return "fixture"

        async def cancel(self, job_id):
            pass

        async def resume(self, job_id):
            pass

    with shop("cart.total_ignores_quantity", "search.case_sensitive") as (site, admin, _):
        batch = store.fan_out(
            [
                JobRequest(target_url=site, authorized=True, journey=journey, timeout_seconds=60)
                for journey in ("cart", "search")
            ]
        )
        for record in batch.tasks:
            ledger.configure(
                Account("fixture", record.job.id, "local-demo"), job_cap=25, run_cap=50
            )
        plane = ControlPlane(store, concurrency=2)
        plane.register(Worker("fixture-1"))
        plane.register(Worker("fixture-2"))
        jobs = await asyncio.gather(plane.process_one(), plane.process_one())
        assert all(job.state == State.COMPLETED for job in jobs), jobs
        assert all(job.result.verification == "not_independently_verified" for job in jobs)
        assert {job.result.cost_microusd for job in jobs} == {4, 8}
        assert all("#actions=" in job.result.findings[0].evidence_ref for job in jobs)
        assert all("#" not in path for job in jobs for path in job.result.artifacts)
        assert ledger.totals(Account("fixture", jobs[0].id, "local-demo"))[1] == 12

        signer = VerdictSigner.generate()
        reports = ReportStore(database)
        service = VerificationService(
            reports=reports,
            verifier=verifier(site, admin, tmp_path, signer),
            gate=Gate(signer),
            artifacts=artifacts,
        )
        assert await service.run_once() == 2
        assert await service.run_once() == 0
        for job in jobs:
            report = reports.get(job.id, job.attempt)
            assert report["job_id"] == job.id and report["attempt"] == 1
            assert report["counts"]["verified"] == 1
            assert report["verified"][0]["journey"] == job.request.journey
