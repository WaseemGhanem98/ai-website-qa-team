"""Run the deliberately non-specific control through the actual loopback gate."""

from contextlib import asynccontextmanager

from benchmark.shop.manifest import Manifest, Scenario
from src.evaluation.runner import Arms, Budget, Experiment, WorkerReceipt, run_experiment
from src.reporting.report import build_report
from src.verification.gate import Gate
from src.verification.verifier import VerdictSigner
from tests.verification.test_verifier import detect_cart_claim, shop, verifier


async def test_fixed_vague_claim_gets_journey_credit_through_real_gate(tmp_path):
    scenarios = (
        Scenario(id="public-discount", defects=("cart.discount_applied_twice",)),
        Scenario(id="public-clean", defects=()),
    )
    manifest = tmp_path / "manifest.json"
    manifest.write_text(Manifest(version=1, scenarios=scenarios).model_dump_json())
    plan = Experiment(
        manifest=manifest,
        journeys=("cart",),
        repetitions=1,
        seed=9,
        budget=Budget(50, 0, 0, 0, 30),
        provider="offline",
        model="fixed-claim",
        configuration={"control": "scripted_cart"},
        arms=Arms(widths=(), vague_control=True),
    )

    @asynccontextmanager
    async def prepare(scenario):
        with shop(*scenario.defects) as (site, admin, _):

            async def execute(task):
                assert task.fixed_claim == "Something looks wrong."
                root = tmp_path / task.trial_id
                candidate = await detect_cart_claim(site, root / "detector")
                candidate = candidate.model_copy(
                    update={
                        "claim": task.fixed_claim,
                        "title": task.fixed_claim,
                    }
                )
                signer = VerdictSigner.generate()
                verdict = await verifier(site, admin, root, signer).verify(candidate)
                gate = Gate(signer).publish(candidate.job_id, [candidate], [verdict])
                report = build_report(gate, detector_artifacts=root / "detector")
                return WorkerReceipt(
                    outcome="completed",
                    objectives=("cart",),
                    reports=(report.model_dump(mode="json"),),
                    actions=len(candidate.action_ids),
                )

            yield execute

    result = await run_experiment(plan, prepare, tmp_path / "results")
    scores = result["arms"]["fixed-vague-claim"]["metrics"]
    assert scores["credit_basis"] == "journey_oracle"
    assert (scores["detected"], scores["eligible"]) == (1, 1)
    assert (scores["clean_with_false_positive"], scores["clean_scenarios"]) == (0, 1)
