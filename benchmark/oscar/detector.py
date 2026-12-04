"""Baseline detector for the Oscar shop: the same generic QA checks any tester would use.

Reads each page's accessibility snapshot. A cart must add up: each line is unit price times
quantity, the lines make the cart total, coupons make the discounted total, and shipping makes
the order total. A search results page must show the query that was typed, a count that
matches its list, and only products that mention the query. Also flags server errors, negative
amounts and items that vanish. It never imports the oracles (a test enforces this). No model,
no cost.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from benchmark.oscar.controls import OSCAR_CONTROLS, oscar_scope
from benchmark.shop.detector import BaselineDetector, Site

SCRIPTS: dict[str, tuple[str, ...]] = {
    "search": (
        "open_catalogue",
        "search_mug",
        "search_mug_capitals",
        "search_lamp",
        "search_blank",
        "search_unmatched",
    ),
    "cart": (
        "open_enamel_mug",
        "add_to_cart",
        "open_cart",
        "set_quantity_two",
        "open_brass_desk_lamp",
        "add_to_cart",
        "open_cart",
        "open_coupon_form",
        "apply_coupon",
        "open_dot_grid_notebook",
        "add_to_cart",
        "open_cart",
    ),
}

_MONEY = r"(-?)\$([\d,]+)\.(\d\d)"
_LINE = re.compile(
    r'- heading "(?P<name>[^"]+)" \[level=3\]:\n'
    r"(?:(?!\s*- heading \"[^\"]+\" \[level=3\]).*\n)*?"
    r'\s*- spinbutton: "(?P<qty>-?\d+)"\n'
    r"(?:(?!\s*- heading \"[^\"]+\" \[level=3\]).*\n)*?"
    rf"\s*- paragraph: (?P<unit>{_MONEY})\n"
    rf"\s*- paragraph: (?P<total>{_MONEY})"
)
_BEFORE = re.compile(rf'row "Cart total(?: \(before discounts\))? ({_MONEY})"')
_AFTER = re.compile(rf'row "Cart total \(after discounts\) ({_MONEY})"')
_DISCOUNT = re.compile(rf'row "[^"]*\) Remove ({_MONEY})"')
_SHIPPING = re.compile(rf'row "[^"]*[Ss]hipping ({_MONEY})"')
_ORDER = re.compile(rf'row "Order total ({_MONEY})"')
# The snapshot escapes quotes inside a name: Products matching \"mug\".
_QUERY = re.compile(r'- heading "Products matching \\"(?P<query>.*)\\"" \[level=1\]')
_COUNT = re.compile(r'- text: Found\n\s*- strong: "(?P<count>\d+)"')
_RESULT = re.compile(
    r'- heading "(?P<name>[^"]+)" \[level=3\]:\n'
    r"(?:(?!\s*- heading ).*\n)*?"
    rf"\s*- paragraph: (?P<price>{_MONEY})"
)
# The term each search control types, as the detector's own script knows it.
_TERMS = {
    name: control[0].value or ""
    for name, control in OSCAR_CONTROLS["search"].items()
    if control[0].kind == "fill"
}


def _cents(amount: str) -> int:
    match = re.fullmatch(_MONEY, amount)
    assert match is not None
    sign, dollars, cents = match.groups()
    return (-1 if sign else 1) * (int(dollars.replace(",", "")) * 100 + int(cents))


def _one(pattern: re.Pattern[str], text: str) -> int | None:
    match = pattern.search(text)
    return _cents(match.group(1)) if match else None


@dataclass
class Cart:
    lines: list[tuple[str, int, int, int]]
    before: int | None
    discounts: list[int]
    after: int | None
    shipping: int | None
    order: int | None


def read_cart(text: str) -> Cart:
    """Lines as (name, quantity, unit cents, line cents), and the totals table, from a cart."""
    lines = [
        (m["name"], int(m["qty"]), _cents(m["unit"]), _cents(m["total"]))
        for m in _LINE.finditer(text)
    ]
    return Cart(
        lines=lines,
        before=_one(_BEFORE, text),
        discounts=[_cents(m.group(1)) for m in _DISCOUNT.finditer(text)],
        after=_one(_AFTER, text),
        shipping=_one(_SHIPPING, text),
        order=_one(_ORDER, text),
    )


@dataclass
class SearchPage:
    query: str
    count: int | None
    results: list[tuple[str, int]]


def read_search(text: str) -> SearchPage | None:
    """The query, the stated count and the listed (name, price cents), or None if not a
    search results page."""
    query = _QUERY.search(text)
    if query is None:
        return None
    count = _COUNT.search(text)
    return SearchPage(
        query=query["query"].replace('\\"', '"'),
        count=int(count["count"]) if count else None,
        results=[(m["name"], _cents(m["price"])) for m in _RESULT.finditer(text)],
    )


def _search_checks(control: str, text: str) -> list[tuple[str, str, str]]:
    page = read_search(text)
    term = _TERMS.get(control)
    if page is None or term is None:
        return []
    found: list[tuple[str, str, str]] = []
    if page.query != term:
        found.append(
            (
                "search_term_changed",
                "Results are for a different search",
                f'Searched for "{term}", but the page shows results for "{page.query}".',
            )
        )
    if page.count is not None and page.count != len(page.results):
        found.append(
            (
                "result_count_mismatch",
                "Result count does not match the list",
                f'The search for "{term}" says it found {page.count} but lists '
                f"{len(page.results)}.",
            )
        )
    unrelated = [name for name, _ in page.results if term and term.lower() not in name.lower()]
    if unrelated:
        found.append(
            (
                "unrelated_result",
                "Search lists a product that does not match",
                f'The search for "{term}" lists {", ".join(unrelated)}.',
            )
        )
    return found


def _money(cents: int) -> str:
    return f"{'-' if cents < 0 else ''}${abs(cents) / 100:.2f}"


@dataclass
class _State:
    in_cart: set[str] = field(default_factory=set)


def site_checks(control: str, text: str, state: Any) -> list[tuple[str, str, str]]:
    """Return (check_id, title, claim) for anything a generic tester would flag on Oscar."""
    found: list[tuple[str, str, str]] = []
    if "Server Error (500)" in text or "Internal Server Error" in text:
        found.append(("server_error", "Server error page", f"{control} produced a server error."))
    cart = read_cart(text)
    discounts = set(cart.discounts)
    shown = [_cents(m.group(0)) for m in re.finditer(_MONEY, text)]
    if any(amount < 0 and amount not in discounts for amount in shown):
        found.append(
            ("negative_amount", "Negative amount shown", f"After {control}, a price is negative.")
        )
    for name, quantity, unit, total in cart.lines:
        if unit * quantity != total:
            found.append(
                (
                    "line_total_mismatch",
                    "Line total does not match quantity",
                    f"{name}: {quantity} x {_money(unit)} shows {_money(total)}.",
                )
            )
            break
    if cart.lines and cart.before is not None:
        computed = sum(line[3] for line in cart.lines)
        if computed != cart.before:
            found.append(
                (
                    "subtotal_mismatch",
                    "Cart total does not match line items",
                    f"Lines add up to {_money(computed)} but the cart total shows "
                    f"{_money(cart.before)}.",
                )
            )
    if cart.before is not None and cart.after is not None:
        if cart.before + sum(cart.discounts) != cart.after:
            found.append(
                (
                    "discount_total_mismatch",
                    "Discounted total does not follow from the coupons",
                    f"{_money(cart.before)} with coupons {', '.join(map(_money, cart.discounts))} "
                    f"shows {_money(cart.after)}.",
                )
            )
    payable = cart.after if cart.after is not None else cart.before
    if payable is not None and cart.order is not None:
        if payable + (cart.shipping or 0) != cart.order:
            found.append(
                (
                    "order_total_mismatch",
                    "Order total does not add up",
                    f"Cart {_money(payable)} plus shipping {_money(cart.shipping or 0)} shows "
                    f"an order total of {_money(cart.order)}.",
                )
            )
    found.extend(_search_checks(control, text))
    if control == "open_cart":
        names = {line[0] for line in cart.lines}
        missing = sorted(state.in_cart - names)
        if missing:
            found.append(
                (
                    "items_vanished",
                    "Cart lost items",
                    f"{', '.join(missing)} left the cart without being removed.",
                )
            )
        state.in_cart |= names
    return found


OSCAR = Site(
    controls=OSCAR_CONTROLS,
    scripts=SCRIPTS,
    checks=site_checks,
    new_state=_State,
    secrets={},
    scope=oscar_scope,
)


def baseline_factory(origin: str, artifacts: str) -> BaselineDetector:
    return BaselineDetector(origin, Path(artifacts), site=OSCAR)
