"""Stop rules R2, R4, R5 and R6 (docs/STUDY_3_PREREGISTRATION.md, section 5) on synthetic counts.

Each rule is shown firing just past its threshold and holding at it, so a flipped comparison
or a wrong fraction fails here.
"""

import pytest

from src.evaluation.runner import ArmProgress, Boundary
from src.evaluation.stop_rules import StopRules


def arm(attempted=10, reliable=10, infrastructure=0, cost=0, uncertain=0):
    return ArmProgress(
        attempted=attempted,
        reliable=reliable,
        infrastructure=infrastructure,
        cost_microusd=cost,
        uncertain_microusd=uncertain,
    )


def boundary(repetition=1, planned=200, **arms):
    return Boundary(repetition=repetition, planned_trials=planned, arms=arms or {"a": arm()})


RULES = StopRules(run_cap_microusd=1_000_000)


def test_a_healthy_boundary_fires_nothing():
    assert RULES(boundary(2, a=arm(cost=100), b=arm(cost=100))) is None


def test_no_trial_and_no_spend_fire_nothing():
    assert RULES(boundary(2, a=arm(attempted=0, reliable=0))) is None


# R2: pilot spend + (study spend so far / study trials so far x planned trials) > run cap.
@pytest.mark.parametrize(
    ("pilot", "settled", "uncertain", "fires"),
    [
        (100_000, 45_000, 0, False),  # 0.10 + 0.045 / 10 * 200 = 1.00: at the cap, holds
        (100_000, 45_001, 0, True),  # one micro-dollar over
        (100_001, 45_000, 0, True),  # the pilot's spend counts
        (100_000, 40_000, 5_001, True),  # uncertain holds are spend
    ],
)
def test_r2_halts_when_the_projected_spend_passes_the_cap(pilot, settled, uncertain, fires):
    rules = StopRules(run_cap_microusd=1_000_000, pilot_spend_microusd=pilot)
    halt = rules(
        boundary(
            1,
            a=arm(attempted=5, cost=settled // 2),
            b=arm(attempted=5, cost=settled - settled // 2, uncertain=uncertain),
        )
    )
    assert (halt is not None) == fires
    if fires:
        assert halt.rule == "R2"
        assert halt.detail["run_cap_microusd"] == 1_000_000
        assert halt.detail["projected_microusd"] > 1_000_000


def test_r2_projects_over_the_planned_trials_of_the_run():
    rules = StopRules(run_cap_microusd=1_000_000)
    held = boundary(1, planned=100, a=arm(attempted=10, cost=100_000))
    assert rules(held) is None  # 0.10 / 10 * 100 = 1.00
    assert rules(boundary(1, planned=101, a=arm(attempted=10, cost=100_000))).rule == "R2"


# R4: more than 10% of an arm's trials so far unreliable for an infrastructure reason.
def test_r4_halts_on_one_arm_with_more_than_a_tenth_infrastructure_failures():
    assert RULES(boundary(1, a=arm(20, 18, infrastructure=2), b=arm(20, 20))) is None
    halt = RULES(boundary(1, a=arm(20, 20), b=arm(20, 17, infrastructure=3)))
    assert halt is not None and halt.rule == "R4"
    assert halt.detail == {"arm": "b", "infrastructure": 3, "attempted": 20}


# R5: from the second boundary on, more than 30% of an arm's trials so far unreliable.
def test_r5_halts_from_the_second_repetition_on_more_than_three_tenths_unreliable():
    assert RULES(boundary(2, a=arm(20, 14))) is None  # 6 of 20 = 30%: holds
    halt = RULES(boundary(2, a=arm(20, 13)))
    assert halt is not None and halt.rule == "R5"
    assert halt.detail == {"arm": "a", "unreliable": 7, "attempted": 20}


def test_r5_does_not_apply_at_the_first_boundary():
    assert RULES(boundary(1, a=arm(20, 0))) is None


# R6: uncertain holds more than 15% of the spend so far (settled + uncertain).
def test_r6_halts_when_uncertain_holds_pass_fifteen_percent_of_spend():
    assert RULES(boundary(1, a=arm(cost=850, uncertain=150))) is None  # exactly 15%
    halt = RULES(boundary(1, a=arm(cost=849, uncertain=151)))
    assert halt is not None and halt.rule == "R6"
    assert halt.detail == {"uncertain_microusd": 151, "spend_microusd": 1000}


def test_r6_sums_every_arm():
    # 10% in one arm and 20% in the other: 15% overall, which holds.
    assert (
        RULES(boundary(1, a=arm(cost=900, uncertain=100), b=arm(cost=800, uncertain=200))) is None
    )


def test_the_first_rule_in_order_is_the_one_recorded():
    rules = StopRules(run_cap_microusd=10)
    everything = boundary(2, a=arm(20, 0, infrastructure=20, cost=10, uncertain=90))
    assert rules(everything).rule == "R2"
    assert RULES(everything).rule == "R4"


@pytest.mark.parametrize(("cap", "pilot"), [(0, 0), (-1, 0), (1, -1), (True, 0), (1.5, 0)])
def test_invalid_caps_are_refused(cap, pilot):
    with pytest.raises(ValueError, match="invalid_stop_rules"):
        StopRules(run_cap_microusd=cap, pilot_spend_microusd=pilot)
