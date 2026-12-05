"""The public property catalog (Round 3, E2): what a detector may be told about the shop.

The catalog is public data. The probes, the oracle ids and the defects stay on the trusted side,
in `benchmark/shop/assertions.py`. These tests keep the two from drifting apart and keep the
catalog from saying more than a tester's behavior sheet would.
"""

import ast
import dataclasses
import re
from pathlib import Path

import pytest

from benchmark.shop import assertions, properties
from benchmark.shop.defects import DEFECTS
from benchmark.shop.properties import PUBLIC_PROPERTIES, PublicProperty, for_journey

JOURNEYS = ("login", "search", "cart")


def test_the_catalog_and_the_probe_table_agree_on_names_journeys_and_operands():
    catalog = {p.name: (p.journey, frozenset(p.operands)) for p in PUBLIC_PROPERTIES}
    assert len(catalog) == len(PUBLIC_PROPERTIES), "a property is listed twice"
    trusted = {name: (p.journey, p.operands) for name, p in assertions._PROPERTIES.items()}
    assert catalog == trusted
    for entry in PUBLIC_PROPERTIES:
        assert len(set(entry.operands)) == len(entry.operands), entry.name
        assert entry.name.startswith(f"{entry.journey}."), entry.name


@pytest.mark.parametrize("journey", JOURNEYS)
def test_a_journey_gets_exactly_its_own_properties_in_name_order(journey):
    names = [p.name for p in for_journey(journey)]
    assert set(names) == set(assertions.SHOP_ASSERTIONS.properties(journey))
    # Name order, so a property's place in the list says nothing about how it was added.
    assert names == sorted(names)


def test_an_unknown_journey_has_no_properties():
    assert for_journey("checkout") == ()


def test_the_catalog_imports_only_the_standard_library():
    # Nothing from the benchmark (oracles, defects, probes, the shop itself) and nothing from src.
    tree = ast.parse(Path(properties.__file__).read_text())
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add("." * node.level + (node.module or ""))
    assert imported == {"dataclasses"}


def test_an_entry_holds_only_the_four_public_fields():
    # A new field, such as a decoy flag or an oracle id, has to change this test first.
    assert [f.name for f in dataclasses.fields(PublicProperty)] == [
        "name",
        "journey",
        "operands",
        "says",
    ]


@pytest.mark.parametrize("entry", PUBLIC_PROPERTIES, ids=lambda p: p.name)
def test_a_sentence_states_the_behavior_and_reveals_nothing_hidden(entry):
    says = entry.says
    assert says == says.strip() and says.endswith(".") and "\n" not in says
    assert 20 <= len(says) <= 200
    lowered = says.lower()
    for defect in DEFECTS.values():
        assert defect.id not in lowered and defect.oracle not in lowered
        assert defect.id.split(".")[1].replace("_", " ") not in lowered, defect.id
    assert not re.search(r"\b(decoy|bug|defect|broken|seeded|oracle|known|always holds)\b", lowered)
    assert not re.search(r"\$\s?\d", says)  # no expected amount
    # The sentence names an operand, in backticks, exactly when the property takes it.
    named = {operand for operand in ("item", "quantity") if f"`{operand}`" in says}
    assert named == set(entry.operands)
