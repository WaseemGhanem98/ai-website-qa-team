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

from benchmark.shop import app, assertions, properties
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


# Number words a sentence could use to smuggle in an expected value the digit check can't see.
_NUMBER_WORDS = re.compile(
    r"\b(zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|"
    r"forty|fifty|hundred|once|twice|thrice|half|double|triple|percent|per cent)\b|%"
)
# Every message the shop's pages show. A sentence states the behavior, not the text to expect.
UI_MESSAGES = (
    "Invalid username or password",
    "Signed in as",
    "Enter a search term",
    "No products found for",
    "Unknown product",
    "That item is not in your cart",
    "Quantity must be between",
    "Unknown discount code",
    "Code already applied",
    "Your cart is empty",
    "Internal Server Error",
)


def _content_words(text: str) -> set[str]:
    """Words of four letters or more, without a plural s, so a light rewording still matches."""
    return {word.removesuffix("s") for word in re.findall(r"[a-z]{4,}", text.lower())}


def _leaks(says: str) -> list[str]:
    """What in a sentence gives away a value or a message to expect, if anything."""
    lowered, found = says.lower(), []
    if re.search(r"\d", says):
        found.append("digit")
    if _NUMBER_WORDS.search(lowered):
        found.append("number word")
    # A quote would be the words to look for on the page.
    if re.search(r"[\"\u201c\u201d\u2018]|(?<!\w)'[^']+'(?!\w)", says):
        found.append("quoted text")
    for message in UI_MESSAGES:
        words = _content_words(message)
        # Two or more of a message's words, all present, is a paraphrase of it.
        if message.lower() in lowered or (len(words) >= 2 and words <= _content_words(says)):
            found.append(f"message: {message}")
    return found


def test_the_pinned_ui_messages_are_the_shops_own():
    source = Path(app.__file__).read_text()
    for message in UI_MESSAGES[:-1]:  # the last is the web framework's own error page
        assert message in source, message
    for flash in re.findall(r'flash = "([^"]+)"', source):
        assert any(flash.startswith(message) for message in UI_MESSAGES), flash


@pytest.mark.parametrize("entry", PUBLIC_PROPERTIES, ids=lambda p: p.name)
def test_a_sentence_states_the_behavior_and_reveals_nothing_hidden(entry):
    says = entry.says
    assert says == says.strip() and says.endswith(".") and "\n" not in says
    assert 20 <= len(says) <= 200
    lowered = says.lower()
    # Neither a defect's words nor an oracle's, with underscores read as spaces.
    for defect in DEFECTS.values():
        for hidden in (defect.id, defect.oracle):
            assert hidden.split(".")[1].replace("_", " ") not in lowered, hidden
    assert not re.search(r"\b(decoy|bug|defect|broken|seeded|oracle|known|always holds)\b", lowered)
    # The sentence names an operand, in backticks, exactly when the property takes it.
    assert sorted(re.findall(r"`([^`]*)`", says)) == sorted(entry.operands)
    # It states the behavior without the value or the message to expect.
    assert _leaks(says) == []


@pytest.mark.parametrize(
    ("says", "leak"),
    [
        # The three sentences the review of #129 rejected, and a quoted message.
        ("The discount code takes ten percent off the subtotal, one time.", "number word"),
        ("Searching with nothing typed asks you to enter a search term.", "message: Enter"),
        ("A search that matches no product says that no products were found.", "message: No"),
        ('The cart shows "Nothing here" when it holds nothing.', "quoted text"),
        ("The discount takes 10 off.", "digit"),
        ("An empty cart says your cart is empty.", "message: Your cart is empty"),
    ],
)
def test_the_rules_catch_a_sentence_that_gives_the_expected_value_away(says, leak):
    assert any(found.startswith(leak) for found in _leaks(says)), _leaks(says)


# Five public names are also oracle ids, character for character. They are not renamed, since
# #122 and the decoys build on them. The set is pinned: a sixth coincidence fails here.
SAME_AS_AN_ORACLE_ID = {
    "cart.discount_applied_once",
    "cart.rejects_non_positive_quantity",
    "login.logout_ends_session",
    "search.empty_query_prompts",
    "search.no_results_message",
}


def test_only_the_five_pinned_names_coincide_with_an_oracle_id():
    oracle_ids = {entry.oracle for entry in assertions._PROPERTIES.values()}
    oracle_ids |= {defect.oracle for defect in DEFECTS.values()}
    assert {p.name for p in PUBLIC_PROPERTIES} & oracle_ids == SAME_AS_AN_ORACLE_ID
    # No public name is a defect id.
    assert not {p.name for p in PUBLIC_PROPERTIES} & set(DEFECTS)
