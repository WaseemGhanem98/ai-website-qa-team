"""E3: the AI detector's controls and test plans give away nothing about the seeded defects."""

import hashlib
import json
import re

import pytest

from benchmark.shop.controls import SHOP_CONTROLS
from benchmark.shop.defects import DEFECTS

# Words that judge an outcome, or name an input by the failure it might cause.
_LEADING = re.compile(r"wrong|invalid|bad|unmatched|negative|capitals|error|bug|broken|fail")


@pytest.mark.parametrize("journey", sorted(SHOP_CONTROLS))
def test_control_names_describe_the_action_not_an_expected_outcome(journey):
    leading = [name for name in SHOP_CONTROLS[journey] if _LEADING.search(name)]
    assert leading == []


def test_the_ai_test_plans_are_the_blind_ones():
    # Written on 2026-12-05 by a fresh agent that saw only docs/SHOP_SPEC.md, the control list
    # and the harness limits, and used no tools (the third run; the brief doc says why). Any
    # edit must be a new blind run, logged.
    from src.harnesses.live_shop import TEST_PLANS

    digest = hashlib.sha256(json.dumps(TEST_PLANS, sort_keys=True).encode()).hexdigest()
    assert digest == "c18ba7ea6940691f5184790c12294caa6670d7e754da73f0caa8f7641d832831"


def test_no_plan_names_a_seeded_defect_or_an_oracle():
    from src.harnesses.live_shop import TEST_PLANS

    hidden = {d.id for d in DEFECTS.values()} | {d.oracle for d in DEFECTS.values()}
    for plan in TEST_PLANS.values():
        assert not [name for name in hidden if name in plan]
        unquoted = re.sub(r'"[^"]*"', "", plan)  # the spec's own UI messages may be quoted
        assert not _LEADING.search(unquoted.lower().replace("bug_candidate", ""))
