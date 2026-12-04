"""The detector's generic search checks and the verifier's search oracles for the Oscar shop.

Fixtures tests/fixtures/oscar/search-*.txt are accessibility snapshots of a real Oscar 4.2.1
shop on loopback, each taken after typing a query into the header's search box (see the
development log). They are fixtures, not live evidence: the live runs are in
tests/integration/test_oscar_live.py. Altered copies stand in for a broken search.
"""

from pathlib import Path

import pytest

from benchmark.oscar.controls import OSCAR_CONTROLS
from benchmark.oscar.detector import OSCAR, SCRIPTS, read_search, site_checks
from benchmark.oscar.oracles import OSCAR_ORACLES, judge

FIXTURES = Path(__file__).parents[1] / "fixtures" / "oscar"
# Each fixture and the control whose query produced it.
PAGES = {
    "search_mug": "search-mug.txt",
    "search_mug_capitals": "search-mug-capitals.txt",
    "search_lamp": "search-lamp.txt",
    "search_blank": "search-blank.txt",
    "search_unmatched": "search-unmatched.txt",
}


def _page(name: str) -> str:
    return (FIXTURES / name).read_text()


def _checks(control: str, text: str) -> list[str]:
    return [check for check, _, _ in site_checks(control, text, OSCAR.new_state())]


def test_a_real_results_page_is_read_with_its_query_count_and_products():
    found = read_search(_page("search-mug.txt"))
    assert found is not None
    assert (found.query, found.count, found.results) == ("mug", 1, [("Enamel Mug", 1200)])
    blank = read_search(_page("search-blank.txt"))
    assert blank is not None
    assert (blank.query, blank.count, blank.results) == ("", 0, [])


def test_a_page_that_is_not_a_results_page_is_not_read_as_one():
    assert read_search(_page("cart-mug-quantity-two.txt")) is None


@pytest.mark.parametrize(("control", "name"), sorted(PAGES.items()))
def test_the_real_shop_s_search_raises_no_finding(control, name):
    assert _checks(control, _page(name)) == []


def test_a_count_that_disagrees_with_the_list_is_flagged():
    page = _page("search-lamp.txt")
    old = '- text: Found\n- strong: "1"'
    assert old in page, "fixture changed; update the alteration"
    assert "result_count_mismatch" in _checks(
        "search_lamp", page.replace(old, '- text: Found\n- strong: "2"')
    )


def test_a_results_page_for_a_different_query_is_flagged():
    page = _page("search-mug.txt")
    old = 'heading "Products matching \\"mug\\""'
    assert old in page, "fixture changed; update the alteration"
    altered = page.replace(old, 'heading "Products matching \\"mu\\""')
    assert "search_term_changed" in _checks("search_mug", altered)


def test_a_result_that_does_not_mention_the_query_is_flagged():
    page = _page("search-lamp.txt")
    assert "Brass Desk Lamp" in page, "fixture changed; update the alteration"
    altered = page.replace("Brass Desk Lamp", "Enamel Mug")
    flagged = site_checks("search_lamp", altered, OSCAR.new_state())
    assert [check for check, _, _ in flagged] == ["unrelated_result"]
    assert "Enamel Mug" in flagged[0][2] and '"lamp"' in flagged[0][2]


def test_the_script_searches_with_matching_mixed_case_blank_and_unmatched_queries():
    # The job page says: "Searches the catalogue with matching, mixed-case, blank and
    # unmatched queries." Each query goes through the header's search box, as a person would.
    terms = [OSCAR_CONTROLS["search"][name][0].value for name in SCRIPTS["search"][1:]]
    assert terms == ["mug", "MUG", "lamp", "", "zzqx"]
    assert SCRIPTS["search"][0] == "open_catalogue"
    for name in SCRIPTS["search"][1:]:
        fill, click = OSCAR_CONTROLS["search"][name]
        assert (fill.kind, fill.locator.role, fill.locator.name) == ("fill", "textbox", "Search")
        assert (click.kind, click.locator.role, click.locator.name) == ("click", "button", "Search")


def test_control_names_are_unique_across_journeys():
    # The oracles look a control up by name alone.
    names = [name for controls in OSCAR_CONTROLS.values() for name in controls]
    assert len(names) == len(set(names))


@pytest.mark.parametrize(
    ("oracle", "page", "passed"),
    [
        ("search.finds_product_by_name", "search-mug.txt", True),
        ("search.finds_product_by_name", "search-unmatched.txt", False),
        ("search.ignores_letter_case", "search-mug-capitals.txt", True),
        ("search.ignores_letter_case", "search-mug.txt", False),
        ("search.unmatched_lists_nothing", "search-unmatched.txt", True),
        ("search.unmatched_lists_nothing", "search-blank.txt", False),
    ],
)
def test_search_oracles_judge_real_pages(oracle, page, passed):
    assert judge(oracle, _page(page))[0] is passed


def test_the_case_oracle_fails_when_capitals_find_nothing():
    page = _page("search-unmatched.txt").replace('\\"zzqx\\"', '\\"MUG\\"')
    passed, expected, observed = judge("search.ignores_letter_case", page)
    assert (passed, expected, observed) == (
        False,
        'Enamel Mug listed for "MUG"',
        'No results for "MUG"',
    )


def test_the_unmatched_oracle_fails_when_a_product_is_listed():
    page = _page("search-mug.txt").replace('\\"mug\\"', '\\"zzqx\\"')
    passed, expected, observed = judge("search.unmatched_lists_nothing", page)
    assert (passed, expected, observed) == (
        False,
        'No results for "zzqx"',
        '1 result for "zzqx": Enamel Mug',
    )


def test_the_unmatched_oracle_fails_when_the_count_hides_a_listed_product():
    page = _page("search-mug.txt").replace('\\"mug\\"', '\\"zzqx\\"')
    old = '- text: Found\n- strong: "1"'
    assert old in page, "fixture changed; update the alteration"
    passed, _, observed = judge(
        "search.unmatched_lists_nothing", page.replace(old, '- text: Found\n- strong: "0"')
    )
    assert (passed, observed) == (False, '1 result for "zzqx": Enamel Mug')


def test_the_oracle_suite_covers_search():
    assert OSCAR_ORACLES.for_journey("search") == (
        "search.finds_product_by_name",
        "search.ignores_letter_case",
        "search.unmatched_lists_nothing",
    )
    assert {OSCAR_ORACLES.severity(name) for name in OSCAR_ORACLES.for_journey("search")} <= {
        "high",
        "medium",
    }
