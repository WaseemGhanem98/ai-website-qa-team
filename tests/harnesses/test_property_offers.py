"""The harness offers a journey's public properties and binds every finding to one (E2).

Every model here is a script. The offers come from the public catalog through
`live_shop.property_offers`; the harness itself never imports the benchmark.
"""

import json
import subprocess
import sys

import pytest

from benchmark.shop.assertions import SHOP_ASSERTIONS
from benchmark.shop.properties import PUBLIC_PROPERTIES, for_journey
from src.harnesses.agent import AgentHarness, model_tools, parse_report
from src.harnesses.contracts import HarnessError, Limits, Observation, PropertyOffer
from src.harnesses.live_shop import property_offers
from tests.harnesses.test_team_agent import (
    ORIGIN,
    FakeBrowser,
    FakeModel,
    call,
    receipt,
    setup,
)

JOURNEYS = ("login", "search", "cart")
CONTROLS = ("prepare_fixture", "submit_login")
CART_PAGE = (
    "Page /cart\n"
    '- status: "Subtotal: $12.00"\n'
    '- row "Ceramic Mug $12.00 Quantity for Ceramic Mug 2 Update Ceramic Mug":'
)


def tool(tools: list[dict], name: str) -> dict:
    (found,) = [t["function"] for t in tools if t["function"]["name"] == name]
    return found


def offered_run(tmp_path, journey, *replies):
    """A harness that offers the journey's properties, over a browser showing a cart page."""
    model = FakeModel(call("activate", '{"control":"submit_login"}'), *replies)
    harness, browser, assignment = setup(tmp_path, model)
    harness.assertion_properties = property_offers(journey)

    async def activate(control):
        browser.actions.append(control)
        return Observation(text=CART_PAGE, evidence_ref=f"{control}.png")

    browser.activate = activate
    return harness, browser, assignment, model


# --- what the model is offered ----------------------------------------------------------


@pytest.mark.parametrize("journey", JOURNEYS)
def test_a_journeys_report_tool_lists_exactly_that_journeys_properties(journey):
    offers = property_offers(journey)
    report = tool(model_tools(CONTROLS, offers, actions_open=True), "report_assertion")
    names = sorted(SHOP_ASSERTIONS.properties(journey))
    assert report["parameters"]["properties"]["property"] == {"type": "string", "enum": names}
    # Each offered property comes with its sentence and the operands it takes.
    for entry in for_journey(journey):
        operands = ", ".join(entry.operands) or "none"
        line = f"- {entry.name}: {entry.says} Operands: {operands}."
        assert line in report["description"].splitlines()
    for other in PUBLIC_PROPERTIES:
        if other.journey != journey:
            assert other.name not in json.dumps(report)


@pytest.mark.parametrize(
    ("journey", "operands"),
    [
        ("login", {}),
        ("search", {}),
        (
            "cart",
            {"item": {"type": ["string", "null"]}, "quantity": {"type": ["integer", "null"]}},
        ),
    ],
)
def test_the_report_tool_takes_a_property_its_operands_and_nothing_else(journey, operands):
    # No field can carry an expected value, a defect name or free text about the bug.
    report = tool(
        model_tools(CONTROLS, property_offers(journey), actions_open=True), "report_assertion"
    )
    fields = report["parameters"]["properties"]
    assert {
        name: fields[name] for name in fields if name not in {"property", "evidence_action"}
    } == operands
    assert fields["evidence_action"] == {"type": "integer"}
    assert report["parameters"]["required"] == list(fields)
    assert report["parameters"]["additionalProperties"] is False


def test_with_properties_offered_the_plain_report_tool_offers_only_a_pass():
    offered = tool(model_tools(CONTROLS, property_offers("search"), actions_open=False), "report")
    assert offered["parameters"]["properties"]["outcome"] == {"type": "string", "enum": ["passed"]}
    assert "report_assertion" in offered["description"]


def test_with_no_properties_offered_the_tools_are_what_they_were():
    tools = model_tools(CONTROLS, (), actions_open=False)
    assert [t["function"]["name"] for t in tools] == ["report"]
    assert tools[0]["function"]["description"] == (
        "Finish with the action number of a supporting observation that has evidence."
    )
    assert tools[0]["function"]["parameters"]["properties"] == {
        "outcome": {"type": "string", "enum": ["passed", "bug_candidate"]},
        "evidence_action": {"type": "integer"},
    }


# --- a report is bound to one offered property, or refused ------------------------------

TOTAL = {"property": "cart.line_quantity_total", "item": "Ceramic Mug", "quantity": 2}


@pytest.mark.parametrize(
    ("journey", "report", "code"),
    [
        # A required operand is missing, left out or sent as null.
        (
            "cart",
            {"property": "cart.line_quantity_total", "item": "Ceramic Mug"},
            "assertion_operand_missing",
        ),
        ("cart", {**TOTAL, "quantity": None}, "assertion_operand_missing"),
        (
            "cart",
            {"property": "cart.remove_removes_selected", "item": None, "quantity": None},
            "assertion_operand_missing",
        ),
        # An operand the property does not take.
        (
            "cart",
            {"property": "cart.discount_applied_once", "item": "Ceramic Mug"},
            "assertion_operand_not_taken",
        ),
        (
            "cart",
            {"property": "cart.remove_removes_selected", "item": "Ceramic Mug", "quantity": 2},
            "assertion_operand_not_taken",
        ),
        (
            "login",
            {"property": "login.wrong_password_rejected", "quantity": 1},
            "assertion_operand_not_taken",
        ),
        # A property nobody offered, and one offered only to another journey.
        ("cart", {"property": "cart.made_up_property"}, "assertion_not_offered"),
        ("cart", {"property": "search.ignores_letter_case"}, "assertion_not_offered"),
        ("search", TOTAL, "assertion_not_offered"),
        # The item has to be on the cited page, so it cannot carry other text.
        ("cart", {**TOTAL, "item": "total ignores quantity"}, "assertion_item_not_observed"),
        # Anything beyond the property and its operands.
        ("cart", {**TOTAL, "expected": "Total: $24.00"}, "invalid_report"),
        ("cart", {**TOTAL, "outcome": "bug_candidate"}, "invalid_report"),
        ("cart", {**TOTAL, "quantity": "2"}, "invalid_report"),
        (
            "cart",
            {"property": "Cart Total!", "item": "Ceramic Mug", "quantity": 2},
            "invalid_report",
        ),
    ],
    ids=lambda value: value if isinstance(value, str) else None,
)
async def test_a_report_the_offer_does_not_allow_fails_closed_with_its_reason(
    tmp_path, journey, report, code
):
    arguments = json.dumps({"evidence_action": 1, **report})
    harness, _, assignment, model = offered_run(
        tmp_path,
        journey,
        call("report_assertion", arguments),
        # Never reached: a refused report ends the attempt, it does not get a second try.
        call("report", '{"outcome":"passed","evidence_action":1}'),
    )
    with pytest.raises(HarnessError, match=f"^{code}$"):
        await harness.run(assignment)
    assert len(model.history) == 2
    events = receipt(harness, assignment)
    assert (events[-1]["event"], events[-1]["code"]) == ("failed", code)
    assert not any(event["event"] == "completed" for event in events)


@pytest.mark.parametrize("journey", JOURNEYS)
async def test_with_properties_offered_a_bug_cannot_go_through_the_plain_report(tmp_path, journey):
    harness, _, assignment, _ = offered_run(
        tmp_path, journey, call("report", '{"outcome":"bug_candidate","evidence_action":1}')
    )
    with pytest.raises(HarnessError, match="^report_requires_assertion$"):
        await harness.run(assignment)
    assert receipt(harness, assignment)[-1]["code"] == "report_requires_assertion"


async def test_with_properties_offered_a_pass_still_goes_through_the_plain_report(tmp_path):
    harness, _, assignment, _ = offered_run(
        tmp_path, "cart", call("report", '{"outcome":"passed","evidence_action":1}')
    )
    result = await harness.run(assignment)
    assert (result.outcome, result.assertion) == ("passed", None)


async def test_with_no_properties_offered_a_bug_still_goes_through_the_plain_report(tmp_path):
    model = FakeModel(
        call("activate", '{"control":"submit_login"}'),
        call("report", '{"outcome":"bug_candidate","evidence_action":1}'),
    )
    harness, _, assignment = setup(tmp_path, model)
    assert harness.assertion_properties == ()
    result = await harness.run(assignment)
    assert (result.outcome, result.assertion) == ("bug_candidate", None)
    assert [t["function"]["name"] for t in model.tools[0]] == ["report", "observe", "activate"]


@pytest.mark.parametrize(
    ("journey", "report", "committed"),
    [
        ("cart", TOTAL, TOTAL),
        (
            "cart",
            {"property": "cart.remove_removes_selected", "item": "Ceramic Mug", "quantity": None},
            {"property": "cart.remove_removes_selected", "item": "Ceramic Mug", "quantity": None},
        ),
        (
            "cart",
            {"property": "cart.discount_applied_once", "item": None, "quantity": None},
            {"property": "cart.discount_applied_once", "item": None, "quantity": None},
        ),
        (
            "login",
            {"property": "login.logout_ends_session"},
            {"property": "login.logout_ends_session", "item": None, "quantity": None},
        ),
    ],
    ids=lambda value: value.get("property") if isinstance(value, dict) else value,
)
async def test_an_allowed_report_commits_the_finding_to_that_one_property(
    tmp_path, journey, report, committed
):
    arguments = json.dumps({"evidence_action": 1, **report})
    harness, _, assignment, _ = offered_run(tmp_path, journey, call("report_assertion", arguments))
    result = await harness.run(assignment)
    assert result.outcome == "bug_candidate"
    assert result.assertion is not None
    assert result.assertion.model_dump() == committed
    # What the finding says is the page the gateway observed, never the model's words.
    assert result.observed == CART_PAGE and result.expected == assignment.objective


# --- how offers reach the harness -------------------------------------------------------


def test_offers_are_plain_data_copied_from_the_public_catalog():
    for journey in JOURNEYS:
        offers = property_offers(journey)
        assert all(isinstance(offer, PropertyOffer) for offer in offers)
        assert [(o.name, o.operands, o.says) for o in offers] == [
            (p.name, p.operands, p.says) for p in for_journey(journey)
        ]


def test_a_bare_property_name_still_means_the_cart_total_with_both_operands():
    # The brokered path still passes this one name. It keeps its two required operands.
    legacy = ("cart.line_quantity_total",)
    report = tool(model_tools(CONTROLS, legacy, actions_open=True), "report_assertion")
    assert report["parameters"]["properties"] == {
        "evidence_action": {"type": "integer"},
        "property": {"type": "string", "enum": list(legacy)},
        "item": {"type": "string"},
        "quantity": {"type": "integer"},
    }
    parsed, assertion = parse_report("report_assertion", {"evidence_action": 1, **TOTAL}, legacy)
    assert parsed.outcome == "bug_candidate" and assertion is not None
    assert assertion.model_dump() == TOTAL
    with pytest.raises(HarnessError, match="^assertion_operand_missing$"):
        parse_report("report_assertion", {"property": legacy[0], "evidence_action": 1}, legacy)


@pytest.mark.parametrize(
    "offers",
    [
        ("login.valid_password_signs_in",),  # a bare name says nothing about operands
        (
            PropertyOffer(name="cart.discount_applied_once", says="Stated once."),
            PropertyOffer(name="cart.discount_applied_once", says="Stated twice."),
        ),
    ],
)
def test_an_unusable_offer_list_is_refused_when_the_harness_is_built(tmp_path, offers):
    browser = FakeBrowser()
    with pytest.raises(ValueError, match="^invalid_assertion_properties$"):
        AgentHarness(
            model=FakeModel(),
            browser=browser.open,
            origin=ORIGIN,
            controls=CONTROLS,
            limits=Limits(),
            trace_root=tmp_path,
            assertion_properties=offers,
        )


@pytest.mark.parametrize(
    ("modules", "allowed"),
    [
        ("src.harnesses.agent, src.harnesses.contracts, src.harnesses.team_worker", set()),
        (
            "src.harnesses.live_shop",
            {"benchmark", "benchmark.shop", "benchmark.shop.controls", "benchmark.shop.properties"},
        ),
    ],
)
def test_the_harness_never_loads_the_benchmarks_hidden_parts(modules, allowed):
    # A fresh interpreter, so modules this test session already imported do not count.
    code = f"import sys, {modules}; print(*sorted(m for m in sys.modules if m.startswith('benchmark')))"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert set(done.stdout.split()) == allowed
