"""Each isolated journey's plan, controls and limits come from trusted code, never the worker."""

from pathlib import Path
from uuid import UUID

import pytest
from pydantic import ValidationError

from benchmark.shop.controls import SHOP_CONTROLS
from src.control_plane.isolated_journey import (
    EVALUATION_ACTIONS,
    EVALUATION_TURNS,
    IsolatedJourney,
    cart_journey,
    evaluation_journey,
)
from src.control_plane.models import JobRequest
from src.control_plane.store import Store
from src.harnesses.detector_ipc import CART_ASSERTION, CART_OBJECTIVE, MAX_TURNS, DetectorConfig
from src.harnesses.live_shop import TEST_PLANS, live_factory, property_offers
from tests.harnesses.test_live_model import key_file

JOURNEYS = ("login", "search", "cart")
ORIGIN = "http://127.0.0.1:8001"


@pytest.mark.parametrize("journey", JOURNEYS)
def test_each_evaluation_journey_takes_its_plan_and_its_own_shop_controls(journey):
    spec = evaluation_journey(journey)
    assert spec.journey == journey
    assert spec.objective == TEST_PLANS[journey]
    assert spec.controls == tuple(SHOP_CONTROLS[journey])
    assert spec.assertions == ()
    assert (spec.max_turns, spec.max_actions, spec.max_seconds) == (16, 14, 120)
    assert spec.shop_controls() == SHOP_CONTROLS[journey]


@pytest.mark.parametrize("journey", JOURNEYS)
def test_the_isolated_journey_is_the_detector_the_earlier_studies_measured(tmp_path, journey):
    # The in-process live harness ran both model studies. The sandboxed one must offer the
    # model the same plan, controls, report tools and limits, or the arms are not comparable.
    store = Store(str(tmp_path / "queue.sqlite3"))
    job = store.create(JobRequest(target_url=ORIGIN, authorized=True, journey=journey))
    worker = live_factory(
        ORIGIN, str(tmp_path / "a"), str(key_file(tmp_path)), str(tmp_path / "l"), "1", "1"
    )
    assert callable(worker.harness)
    harness = worker.harness(job)
    spec = evaluation_journey(journey)
    assert harness.plan == spec.objective  # type: ignore[attr-defined]
    assert (harness.controls, harness.assertion_properties) == (spec.controls, spec.assertions)
    assert (harness.limits.turns, harness.limits.actions) == (EVALUATION_TURNS, EVALUATION_ACTIONS)
    assert (spec.max_turns, spec.max_actions) == (EVALUATION_TURNS, EVALUATION_ACTIONS)


@pytest.mark.parametrize("journey", ["checkout", "admin", "", "Cart", "cart "])
def test_an_unknown_journey_is_refused(journey):
    with pytest.raises(ValueError, match="isolated_journey_denied"):
        evaluation_journey(journey)
    with pytest.raises(ValueError, match="isolated_journey_denied"):
        IsolatedJourney(journey, "Test it.", ("open_login",))


@pytest.mark.parametrize(
    ("journey", "controls"),
    [
        ("login", ("open_login", "add_ceramic_mug")),  # a real control, of another journey
        ("search", ("search_mug", "run_shell")),
        ("cart", ()),
        ("cart", ("open_cart", "open_cart")),
    ],
)
def test_a_control_outside_the_journey_is_refused(journey, controls):
    with pytest.raises(ValueError, match="isolated_control_denied"):
        IsolatedJourney(journey, "Test it.", controls)


def test_only_cart_can_offer_an_assertion_and_only_the_public_cart_one():
    with pytest.raises(ValueError, match="isolated_assertion_denied"):
        IsolatedJourney("login", "Test it.", ("open_login",), assertions=(CART_ASSERTION,))
    with pytest.raises(ValueError, match="isolated_assertion_denied"):
        IsolatedJourney("cart", "Test it.", ("open_cart",), assertions=("cart.anything_else",))


@pytest.mark.parametrize(
    "change",
    [
        {"max_turns": 17},
        {"max_turns": 4, "max_actions": 4},
        {"max_actions": 0},
        {"max_seconds": 121},
        {"max_seconds": 0},
        {"objective": ""},
        {"objective": "x" * 501},
    ],
)
def test_limits_beyond_the_harness_bounds_are_refused(change):
    fields = {"journey": "search", "objective": "Test it.", "controls": ("search_mug",)} | change
    with pytest.raises(ValueError, match="invalid_isolated_journey"):
        IsolatedJourney(**fields)


def test_the_cart_journey_keeps_the_original_isolated_cart_attempt():
    spec = cart_journey(("find_ceramic_mug", "add_ceramic_mug"))
    assert (spec.journey, spec.objective) == ("cart", CART_OBJECTIVE)
    assert spec.controls == ("find_ceramic_mug", "add_ceramic_mug")
    assert spec.assertions == (CART_ASSERTION,)
    assert (spec.max_turns, spec.max_actions, spec.max_seconds) == (MAX_TURNS, MAX_TURNS - 1, 60)


@pytest.mark.parametrize(("length", "accepted"), [(128, True), (129, False)])
def test_the_detector_config_takes_any_run_id_the_policy_store_allows(length, accepted):
    # policy_db identifiers run to 128 characters; a run named there must reach the detector.
    fields = {
        "job": "a" * 32,
        "run": "r" * length,
        "attempt": 1,
        "token": "b" * 64,
        "origin": ORIGIN,
        "objective": TEST_PLANS["search"],
        "controls": tuple(SHOP_CONTROLS["search"]),
        "assertions": (),
        "turns": EVALUATION_TURNS,
        "actions": EVALUATION_ACTIONS,
        "seconds": 120,
        "max_input_tokens": 32_000,
        "max_output_tokens": 2_048,
    }
    if accepted:
        assert DetectorConfig(**fields).run == "r" * length
    else:
        with pytest.raises(ValidationError):
            DetectorConfig(**fields)


# --- replay-assertion credit: the journey's public properties --------------------------


@pytest.mark.parametrize("journey", JOURNEYS)
def test_on_assertion_credit_each_journey_offers_its_own_public_properties(tmp_path, journey):
    spec = evaluation_journey(journey, "replay_assertion")
    assert spec.assertions == property_offers(journey) != ()
    # The same offers, in the same order, as the in-process live harness on this basis.
    store = Store(str(tmp_path / "queue.sqlite3"))
    job = store.create(JobRequest(target_url=ORIGIN, authorized=True, journey=journey))
    worker = live_factory(
        ORIGIN,
        str(tmp_path / "a"),
        str(key_file(tmp_path)),
        str(tmp_path / "l"),
        "1",
        "1",
        credit_basis="replay_assertion",
    )
    assert callable(worker.harness)
    assert worker.harness(job).assertion_properties == spec.assertions
    # The journey-oracle basis is unchanged: nothing is offered.
    assert evaluation_journey(journey, "journey_oracle").assertions == ()


def test_an_unknown_credit_basis_is_refused():
    with pytest.raises(ValueError, match="invalid_credit_basis"):
        evaluation_journey("cart", "replay")


@pytest.mark.parametrize(
    ("journey", "offers"),
    [
        ("login", property_offers("cart")),  # another journey's properties
        ("cart", property_offers("cart")[1:]),  # one left out
        ("cart", property_offers("cart")[::-1]),  # not in catalog order
        ("cart", (*property_offers("cart"), *property_offers("search"))),
        (
            "search",
            (
                property_offers("search")[0].model_copy(update={"says": "Anything goes."}),
                *property_offers("search")[1:],
            ),
        ),
    ],
)
def test_only_the_journeys_own_catalog_entries_can_be_offered(journey, offers):
    controls = (next(iter(SHOP_CONTROLS[journey])),)
    with pytest.raises(ValueError, match="isolated_assertion_denied"):
        IsolatedJourney(journey, "Test it.", controls, assertions=offers)


@pytest.mark.parametrize("journey", JOURNEYS)
def test_the_detector_config_carries_the_offers_through_json(journey):
    from src.control_plane.isolated_team import detector_config
    from src.harnesses.contracts import Assignment
    from src.harnesses.detector_ipc import Endpoint
    from src.harnesses.live_openai import LiveOpenAIModel

    spec = evaluation_journey(journey, "replay_assertion")
    endpoint = Endpoint(Path("/broker"), "b" * 64, "a" * 32, "live-1", 1)
    assignment = Assignment(
        job_id=UUID("a" * 32),
        attempt=1,
        origin=ORIGIN,
        objective=spec.objective,
        timeout_seconds=120,
    )
    config = detector_config(endpoint, spec, assignment, LiveOpenAIModel.pricing)
    parsed = DetectorConfig.model_validate_json(config.model_dump_json())
    assert parsed.assertions == spec.assertions
