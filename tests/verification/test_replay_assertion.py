"""Replay-bound assertion pilot (Cart). Credit needs the candidate's own public assertion to
fail on the state its own replayed actions produce. Cases follow docs/ATTRIBUTION_PROPOSAL.md."""

import json
from pathlib import Path

import httpx
import pytest

from benchmark.shop.assertions import SHOP_ASSERTIONS
from benchmark.shop.oracles import SHOP_ORACLES
from src.browser.gateway import Scope
from src.verification.gate import Gate
from src.verification.models import Assertion, Candidate
from src.verification.verifier import VerdictSigner, Verifier
from tests.verification.test_verifier import PASSWORD, detect_cart_claim, shop

QUANTITY = Assertion(property="cart.line_quantity_total", item="Ceramic Mug", quantity=2)


def assertion_verifier(site: str, admin: str, root: Path, signer: VerdictSigner) -> Verifier:
    async def reset() -> None:
        async with httpx.AsyncClient() as client:
            (await client.post(f"{admin}/reset")).raise_for_status()

    return Verifier(
        scope=Scope(origin=site),
        detector_artifacts=root / "detector",
        verifier_artifacts=root / "verifier",
        secrets={"qa_password": PASSWORD},
        oracles=SHOP_ORACLES,
        reset=reset,
        signer=signer,
        credit_basis="replay_assertion",
        assertions=SHOP_ASSERTIONS,
    )


async def claim(site: str, root: Path, assertion: Assertion | None = QUANTITY) -> Candidate:
    candidate = await detect_cart_claim(site, root / "detector")
    return candidate.model_copy(update={"assertion": assertion})


@pytest.fixture
def signer() -> VerdictSigner:
    return VerdictSigner.generate()


async def test_quantity_claim_gets_no_credit_for_the_discount_defect(tmp_path, signer):
    with shop("cart.discount_applied_twice") as (site, admin, _):
        candidate = await claim(site, tmp_path)
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
    assert verdict.verdict == "not_reproduced", verdict
    assert verdict.replay_status == "replayed"
    assert verdict.credit_basis == "replay_assertion" and verdict.oracle_id is None


async def test_claim_without_a_supported_assertion_is_not_attributed(tmp_path, signer):
    with shop("cart.discount_applied_twice") as (site, admin, _):
        candidate = await claim(site, tmp_path, assertion=None)
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
        outcome = Gate(signer, credit_basis="replay_assertion").publish(
            candidate.job_id, [candidate], [verdict]
        )
    assert verdict.verdict == "inconclusive" and verdict.reason == "unsupported_assertion"
    assert outcome.verified == ()


async def test_matching_assertion_is_attributed_and_bound_to_the_verdict(tmp_path, signer):
    with shop("cart.total_ignores_quantity") as (site, admin, _):
        candidate = await claim(site, tmp_path)
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
        outcome = Gate(signer, credit_basis="replay_assertion").publish(
            candidate.job_id, [candidate], [verdict]
        )
    assert verdict.verdict == "reproduced", verdict
    assert verdict.oracle_id == "cart.total_reflects_quantity"
    assert verdict.assertion == QUANTITY
    assert verdict.expected == "Total: $24.00" and verdict.observed == "Total: $12.00"
    assert signer.valid(verdict)
    assert [p.verdict.oracle_id for p in outcome.verified] == ["cart.total_reflects_quantity"]


async def test_two_active_defects_credit_only_the_asserted_one(tmp_path, signer):
    # Under journey-level credit the first failing oracle in suite order would win.
    with shop("cart.total_ignores_quantity", "cart.discount_applied_twice") as (site, admin, _):
        candidate = await claim(site, tmp_path)
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
    assert verdict.verdict == "reproduced"
    assert verdict.oracle_id == "cart.total_reflects_quantity"


@pytest.mark.parametrize(
    ("assertion", "reason"),
    [
        (Assertion(property="cart.line_quantity_total", item="Notebook", quantity=2), "subject"),
        (Assertion(property="cart.line_quantity_total", item="Ceramic Mug", quantity=3), "subject"),
        (Assertion(property="search.made_up", item="Ceramic Mug", quantity=2), "unsupported"),
    ],
)
async def test_assertion_that_does_not_match_the_replayed_state_is_unresolved(
    tmp_path, signer, assertion, reason
):
    with shop("cart.total_ignores_quantity") as (site, admin, _):
        candidate = await claim(site, tmp_path, assertion=assertion)
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
    assert verdict.verdict == "inconclusive", verdict
    assert verdict.reason is not None and verdict.reason.startswith(reason)


async def test_replay_divergence_earns_no_credit(tmp_path, signer):
    with shop("cart.total_ignores_quantity") as (site, admin, _):
        candidate = await claim(site, tmp_path)
        log = tmp_path / "detector" / candidate.job_id / "1" / "actions.jsonl"
        rows = [json.loads(line) for line in log.read_text().splitlines()]
        rows[3]["locator"]["name"] = "Update Ghost Mug"  # replay cannot click this
        log.write_text("".join(json.dumps(row) + "\n" for row in rows))
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
    assert verdict.verdict == "inconclusive" and verdict.reason == "replay_diverged"
    assert verdict.replay_status == "replay_diverged"


async def test_clean_counterpart_is_not_reproduced(tmp_path, signer):
    with shop() as (site, admin, _):
        candidate = await claim(site, tmp_path)
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
    assert verdict.verdict == "not_reproduced", verdict


async def test_gate_rejects_swapped_assertion_and_foreign_credit_basis(tmp_path, signer):
    with shop("cart.total_ignores_quantity") as (site, admin, _):
        candidate = await claim(site, tmp_path)
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
    swapped = candidate.model_copy(
        update={"assertion": QUANTITY.model_copy(update={"item": "Travel Mug"})}
    )
    gate = Gate(signer, credit_basis="replay_assertion")
    assert [u.reason for u in gate.publish(candidate.job_id, [swapped], [verdict]).unresolved] == [
        "assertion_mismatch"
    ]
    legacy = Gate(signer)  # journey_oracle gate must not publish replay_assertion verdicts
    assert [
        u.reason for u in legacy.publish(candidate.job_id, [candidate], [verdict]).unresolved
    ] == ["credit_basis_mismatch"]


def test_replay_assertion_verifier_requires_an_assertion_suite(tmp_path, signer):
    async def reset() -> None:
        return None

    with pytest.raises(ValueError, match="assertion_suite_required"):
        Verifier(
            scope=Scope(origin="http://127.0.0.1:9"),
            detector_artifacts=tmp_path / "d",
            verifier_artifacts=tmp_path / "v",
            secrets={},
            oracles=SHOP_ORACLES,
            reset=reset,
            signer=signer,
            credit_basis="replay_assertion",
        )


async def test_gate_requires_exact_candidate_for_attribution(tmp_path, signer):
    with shop("cart.total_ignores_quantity") as (site, admin, _):
        candidate = await claim(site, tmp_path)
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
    assert verdict.verdict == "reproduced"
    gate = Gate(signer, credit_basis="replay_assertion")
    for replacement in (
        {"action_ids": candidate.action_ids[:-1]},
        {"evidence": (candidate.evidence[0].model_copy(update={"sha256": "0" * 64}),)},
        {"claim": "Different text"},
    ):
        amended = candidate.model_copy(update=replacement)
        outcome = gate.publish(candidate.job_id, [amended], [verdict])
        assert outcome.verified == ()
        assert [item.reason for item in outcome.unresolved] == ["candidate_mismatch"]
