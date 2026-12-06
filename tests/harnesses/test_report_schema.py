"""The report tools' schemas refuse what the report contract refuses (Study 3, `invalid_report`).

In Study 3, 8 of 36 trials ended on `invalid_report`: a report the tool schema let the model send
but `parse_report` refused. These tests hold the schema and the contract to the same bounds, on
the values where they can differ: the cited action, the quantity and the item. The schema may use
only keywords OpenAI's strict mode supports, so a bound never turns into a refused request.
"""

import re
from typing import Any

import pytest

from src.harnesses.agent import model_tools
from src.harnesses.contracts import AssertionReport, Report
from src.harnesses.live_shop import property_offers

# OpenAI's strict mode, "Supported schemas": no minLength or maxLength for strings.
STRICT_KEYWORDS = {
    "type",
    "enum",
    "properties",
    "required",
    "additionalProperties",
    "description",
    "minimum",
    "maximum",
    "pattern",
}


def _tools(journey: str) -> dict[str, dict[str, Any]]:
    tools = model_tools(("prepare_fixture",), property_offers(journey), actions_open=True)
    return {tool["function"]["name"]: tool["function"]["parameters"] for tool in tools}


def _accepts(schema: dict[str, Any], value: object) -> bool:
    """The keywords these tools use, as JSON Schema reads them."""
    kinds = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
    if value is None:
        return "null" in kinds
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        if "integer" not in kinds:
            return False
        return schema.get("minimum", value) <= value <= schema.get("maximum", value)
    if isinstance(value, str):
        if "string" not in kinds:
            return False
        if "enum" in schema and value not in schema["enum"]:
            return False
        if "pattern" not in schema:
            return True
        # JSON Schema patterns are ECMA-262, where `$` does not match before a final newline.
        return re.search(re.sub(r"\$$", r"\\Z", schema["pattern"]), value) is not None
    return False


def _contract_accepts(model: type[AssertionReport] | type[Report], args: dict[str, object]) -> bool:
    try:
        model.model_validate(args)
    except ValueError:
        return False
    return True


def _keywords(schema: object) -> set[str]:
    if not isinstance(schema, dict):
        return set()
    found = set(schema)
    for key in ("properties",):
        for child in schema.get(key, {}).values():
            found |= _keywords(child)
    return found


@pytest.mark.parametrize("value", [-1, 0, 1, 2, 40])
def test_the_assertion_tool_refuses_the_cited_actions_the_contract_refuses(value: int) -> None:
    schema = _tools("cart")["report_assertion"]["properties"]["evidence_action"]
    args = {"property": "cart.line_quantity_total", "evidence_action": value}
    assert _accepts(schema, value) == _contract_accepts(AssertionReport, args)


@pytest.mark.parametrize("value", [-1, 0, 1, 2])
def test_the_pass_report_refuses_the_cited_actions_the_contract_refuses(value: int) -> None:
    schema = _tools("cart")["report"]["properties"]["evidence_action"]
    assert _accepts(schema, value) == _contract_accepts(
        Report, {"outcome": "passed", "evidence_action": value}
    )


@pytest.mark.parametrize("value", [None, -3, 0, 1, 2, 99, 100, 1000])
def test_the_assertion_tool_refuses_the_quantities_the_contract_refuses(value: int | None) -> None:
    schema = _tools("cart")["report_assertion"]["properties"]["quantity"]
    args = {"property": "cart.line_quantity_total", "evidence_action": 1, "quantity": value}
    assert _accepts(schema, value) == _contract_accepts(AssertionReport, args)


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "Ceramic Mug",
        "x" * 60,
        "x" * 61,
        "Ceramic\tMug",
        "Ceramic Mug\n",
        "Mug\x7f",
        "Mug\u2028",
        "Mug\u2029",
        "Mug\x85",
        "Caf\u00e9 Mug",
        " ",
    ],
)
def test_the_assertion_tool_refuses_the_items_the_contract_refuses(value: str | None) -> None:
    schema = _tools("cart")["report_assertion"]["properties"]["item"]
    args = {"property": "cart.line_quantity_total", "evidence_action": 1, "item": value}
    assert _accepts(schema, value) == _contract_accepts(AssertionReport, args)


@pytest.mark.parametrize("journey", ["login", "search", "cart"])
def test_every_tool_uses_only_keywords_strict_mode_supports(journey: str) -> None:
    for name, parameters in _tools(journey).items():
        assert _keywords(parameters) <= STRICT_KEYWORDS, name
