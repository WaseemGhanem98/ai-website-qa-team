"""Scoring verified reports against the hidden manifest. Pure data: no browser, no network."""

from typing import Any

import pytest

from benchmark.shop.manifest import Scenario
from benchmark.shop.scoring import ScoringError, score_scenario, summarize


def finding(oracle: str, journey: str = "cart", finding_id: str = "f1") -> dict[str, Any]:
    return {
        "finding_id": finding_id,
        "journey": journey,
        "title": "t",
        "severity": "high",
        "claim": "[untrusted detector claim] c",
        "steps": [],
        "expected": "e",
        "observed": "o",
        "oracle_id": oracle,
        "detector_evidence": [],
        "verifier_evidence": [],
    }


def unresolved(finding_id: str = "u1", journey: str = "cart") -> dict[str, Any]:
    return {
        "finding_id": finding_id,
        "journey": journey,
        "title": "t",
        "claim": "c",
        "reason": "not_reproduced",
    }


def report(
    verified: list[dict[str, Any]] = (),  # type: ignore[assignment]
    unresolved_items: list[dict[str, Any]] = (),  # type: ignore[assignment]
    invalid: int = 0,
) -> dict[str, Any]:
    # Same shape ReportStore saves: the gate report plus attempt and invalid_findings.
    return {
        "job_id": "a" * 32,
        "generated_at": "2026-11-22T00:00:00+00:00",
        "verified": list(verified),
        "unresolved": list(unresolved_items),
        "counts": {"verified": len(verified), "unresolved": len(unresolved_items)},
        "attempt": 1,
        "invalid_findings": [{"finding_id": f"x{n}", "reason": "r"} for n in range(invalid)],
    }


SEEDED = Scenario(id="s-07", defects=("cart.total_ignores_quantity",))
CLEAN = Scenario(id="clean-cart-1", defects=())


def test_matching_oracle_detects_the_seeded_defect():
    score = score_scenario(SEEDED, ["cart"], [report([finding("cart.total_reflects_quantity")])])
    assert score.eligible == ("cart.total_ignores_quantity",)
    assert score.detected == ("cart.total_ignores_quantity",)
    assert score.missed == ()
    assert score.incorrect_oracles == ()


def test_no_verified_finding_misses_the_defect():
    score = score_scenario(SEEDED, ["cart"], [report(unresolved_items=[unresolved()])])
    assert score.detected == () and score.missed == ("cart.total_ignores_quantity",)
    assert score.candidates == 1 and score.reproduced == 0


def test_duplicates_count_once_and_are_reported():
    reports = [
        report([finding("cart.total_reflects_quantity", finding_id="f1")]),
        report([finding("cart.total_reflects_quantity", finding_id="f2")]),
    ]
    score = score_scenario(SEEDED, ["cart"], reports)
    assert score.detected == ("cart.total_ignores_quantity",)
    assert score.unique_reported == 1 and score.duplicates == 1


def test_oracle_without_an_active_defect_is_incorrect():
    score = score_scenario(CLEAN, ["cart"], [report([finding("cart.discount_applied_once")])])
    assert score.incorrect_oracles == ("cart.discount_applied_once",)
    assert score.clean and score.clean_false_positive


def test_defects_in_journeys_not_run_are_not_eligible():
    scenario = Scenario(id="s-01", defects=("login.valid_rejected",))
    score = score_scenario(scenario, ["cart"], [report()])
    assert score.seeded == ("login.valid_rejected",)
    assert score.eligible == () and score.missed == ()


def test_unknown_oracle_is_rejected():
    with pytest.raises(ScoringError, match="unknown_oracle"):
        score_scenario(SEEDED, ["cart"], [report([finding("cart.made_up")])])


PRICES_DECOY = "decoy.cart.prices_match_catalog"
COUNT_DECOY = "decoy.cart.item_count_matches_quantities"


def test_reproduced_decoy_is_an_incorrect_finding_never_a_detection():
    score = score_scenario(SEEDED, ["cart"], [report([finding(PRICES_DECOY)])])
    assert score.detected == () and score.missed == ("cart.total_ignores_quantity",)
    assert score.incorrect_oracles == (PRICES_DECOY,)
    assert (score.unique_reported, score.reproduced, score.candidates) == (1, 1, 1)


def test_reproduced_decoy_on_a_clean_scenario_is_a_false_positive():
    score = score_scenario(CLEAN, ["cart"], [report([finding(COUNT_DECOY)])])
    assert score.incorrect_oracles == (COUNT_DECOY,)
    assert score.clean and score.clean_false_positive


def test_decoys_lower_precision_beside_a_real_detection():
    reports = [
        report([finding("cart.total_reflects_quantity", finding_id="f1")]),
        report([finding(PRICES_DECOY, finding_id="f2"), finding(PRICES_DECOY, finding_id="f3")]),
        report([finding(COUNT_DECOY, finding_id="f4")]),
    ]
    score = score_scenario(SEEDED, ["cart"], reports)
    assert score.detected == ("cart.total_ignores_quantity",)
    assert score.incorrect_oracles == (PRICES_DECOY, COUNT_DECOY)
    assert (score.unique_reported, score.duplicates) == (3, 1)
    summary = summarize([score])
    assert (summary.correct_unique, summary.unique_reported) == (1, 3)
    assert summary.recall == 1.0 and summary.post_gate_precision == pytest.approx(1 / 3)


LOGIN_DECOY = "decoy.login.signed_out_account_shows_login"


def test_decoy_is_scored_only_when_its_journey_is():
    score = score_scenario(CLEAN, ["login"], [report([finding(LOGIN_DECOY, journey="login")])])
    assert score.incorrect_oracles == (LOGIN_DECOY,)
    with pytest.raises(ScoringError, match="journey_not_scored"):
        score_scenario(CLEAN, ["cart"], [report([finding(LOGIN_DECOY, journey="login")])])


@pytest.mark.parametrize("scored", [["cart"], ["login", "cart"]])
def test_decoy_filed_under_another_journey_is_rejected(scored):
    # The verifier only credits a property in its own journey, so this report is malformed
    # (review of #130: a Login decoy under "cart" was scored as a Cart incorrect report).
    with pytest.raises(ScoringError, match="journey_not_scored"):
        score_scenario(CLEAN, scored, [report([finding(LOGIN_DECOY, journey="cart")])])


@pytest.mark.parametrize("oracle", ["decoy.cart.made_up", "decoy.", "cart.prices_match_catalog"])
def test_an_oracle_that_only_looks_like_a_decoy_is_still_unknown(oracle):
    with pytest.raises(ScoringError, match="unknown_oracle"):
        score_scenario(SEEDED, ["cart"], [report([finding(oracle)])])


def test_finding_outside_the_scored_journeys_is_rejected():
    with pytest.raises(ScoringError, match="journey_not_scored"):
        score_scenario(
            SEEDED, ["cart"], [report([finding("login.logout_ends_session", journey="login")])]
        )


def test_malformed_report_is_rejected():
    broken = report()
    broken["verified"] = [{"oracle_id": "cart.total_reflects_quantity"}]
    with pytest.raises(ScoringError, match="invalid_report"):
        score_scenario(SEEDED, ["cart"], [broken])


def test_candidate_counts_separate_invalid_from_submitted():
    reports = [
        report(
            [finding("cart.total_reflects_quantity")],
            [unresolved("u1"), unresolved("u2")],
            invalid=2,
        )
    ]
    score = score_scenario(SEEDED, ["cart"], reports)
    # Invalid findings never reached the verifier, so they are not "submitted".
    assert (score.candidates, score.reproduced, score.invalid) == (3, 1, 2)


def test_summary_uses_explicit_denominators():
    scores = [
        score_scenario(SEEDED, ["cart"], [report([finding("cart.total_reflects_quantity")])]),
        score_scenario(
            Scenario(id="s-08", defects=("cart.discount_applied_twice",)),
            ["cart"],
            [report(unresolved_items=[unresolved()])],
        ),
        score_scenario(CLEAN, ["cart"], [report()]),
        score_scenario(
            Scenario(id="clean-cart-2", defects=()),
            ["cart"],
            [report([finding("cart.discount_applied_once")])],
        ),
    ]
    summary = summarize(scores)
    assert (summary.detected, summary.eligible) == (1, 2)
    assert summary.recall == 0.5
    assert (summary.correct_unique, summary.unique_reported) == (1, 2)
    assert summary.post_gate_precision == 0.5
    assert (summary.clean_with_false_positive, summary.clean_scenarios) == (1, 2)
    assert summary.clean_false_positive_rate == 0.5
    assert (summary.reproduced, summary.candidates) == (2, 3)
    assert summary.credit_basis == "journey_oracle"


def test_empty_denominators_give_none_not_zero():
    summary = summarize([score_scenario(CLEAN, ["cart"], [report()])])
    assert summary.recall is None
    assert summary.post_gate_precision is None
    assert summary.reproduction_rate is None
    assert summary.clean_false_positive_rate == 0.0


def test_duplicate_scenario_ids_are_rejected():
    score = score_scenario(CLEAN, ["cart"], [report()])
    with pytest.raises(ScoringError, match="duplicate_scenario"):
        summarize([score, score])


def test_replay_assertion_reports_score_under_their_own_basis():
    assertion_report = {
        **report([finding("cart.total_reflects_quantity")]),
        "credit_basis": "replay_assertion",
    }
    score = score_scenario(SEEDED, ["cart"], [assertion_report], credit_basis="replay_assertion")
    assert score.credit_basis == "replay_assertion"
    assert summarize([score]).credit_basis == "replay_assertion"


def test_credit_bases_never_mix():
    assertion_report = {
        **report([finding("cart.total_reflects_quantity")]),
        "credit_basis": "replay_assertion",
    }
    with pytest.raises(ScoringError, match="credit_basis_mismatch"):
        score_scenario(SEEDED, ["cart"], [assertion_report])  # legacy basis by default
    with pytest.raises(ScoringError, match="credit_basis_mismatch"):
        score_scenario(SEEDED, ["cart"], [report()], credit_basis="replay_assertion")
    legacy = score_scenario(SEEDED, ["cart"], [report()])
    pilot = score_scenario(
        CLEAN,
        ["cart"],
        [{**report(), "credit_basis": "replay_assertion"}],
        credit_basis="replay_assertion",
    )
    with pytest.raises(ScoringError, match="mixed_credit_basis"):
        summarize([legacy, pilot])
