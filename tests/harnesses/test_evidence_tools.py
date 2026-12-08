"""Per-turn tool schemas mirror the harness's evidence backstop."""

import json

import pytest

from src.harnesses.contracts import HarnessError, Limits, Observation
from src.harnesses.live_shop import property_offers
from tests.harnesses.test_team_agent import FakeModel, call, setup


def _tools(model, turn):
    return {tool["function"]["name"]: tool["function"] for tool in model.tools[turn]}


@pytest.mark.parametrize("name", ["report", "report_assertion"])
@pytest.mark.parametrize("index", range(1, 7))
async def test_cited_action_schema_matches_the_loop(tmp_path, monkeypatch, name, index):
    report = (
        {"property": "login.wrong_password_rejected"}
        if name == "report_assertion"
        else {"outcome": "passed"}
    )
    model = FakeModel(
        call("observe", "{}"),
        call("activate", '{"control":"submit_login"}'),
        *[call("observe", "{}")] * 3,
        call(name, json.dumps({**report, "evidence_action": index})),
    )
    harness, browser, assignment = setup(tmp_path, model)
    harness.assertion_properties = property_offers("login")
    observations = iter(["before.png", None, "third.png", None, "fifth.png"])

    async def observation(*_):
        return Observation(text="Page", evidence_ref=next(observations))

    monkeypatch.setattr(browser, "activate", observation)
    monkeypatch.setattr(browser, "observe", observation)
    try:
        await harness.run(assignment)
    except HarnessError as error:
        assert str(error) == "invalid_report_evidence"
        accepted = False
    else:
        accepted = True
    assert (
        set(_tools(model, 0))
        == set(_tools(model, 1))
        == set(_tools(model, 2))
        == {"observe", "activate"}
    )
    tool = _tools(model, -1)[name]
    schema = tool["parameters"]["properties"]["evidence_action"]
    assert schema == {"type": "integer", "minimum": 2, "maximum": 5, "enum": [3, 5]}
    assert "3, 5" in tool["description"]
    assert accepted == (schema["minimum"] <= index <= schema["maximum"] and index in schema["enum"])


async def test_no_model_call_is_sent_without_an_available_tool(tmp_path):
    model = FakeModel(
        call("observe", "{}"), call("report", '{"outcome":"passed","evidence_action":1}')
    )
    harness, _, assignment = setup(tmp_path, model, limits=Limits(actions=1))
    with pytest.raises(HarnessError, match="^action_budget_exhausted$"):
        await harness.run(assignment)
    assert len(model.tools) == 1
    assert set(_tools(model, 0)) == {"observe", "activate"}
