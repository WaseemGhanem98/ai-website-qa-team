"""Public behavior assertions for the shop, checked by the verifier on replayed state.

The property names are public, and a detector may commit to one of them. The mapping to
internal oracle ids (used only for scoring) lives here, on the trusted side. Detectors must
not import this module. A probe only reads the page the replay ended on: it never acts, so
an assertion that needs the verifier's own extra actions to fail earns nothing.
"""

import re

from src.verification.models import Assertion, AssertionCheck

_ROW = re.compile(
    r'row "(?P<name>[^"$]+?) \$(?P<price>\d+\.\d\d) Quantity for [^"]+? (?P<qty>-?\d+) Update'
)
_TOTAL = re.compile(r"Total: (-?)\$(\d+)\.(\d\d)")

# Public property -> (journey, internal oracle id used for scoring).
_PROPERTIES = {"cart.line_quantity_total": ("cart", "cart.total_reflects_quantity")}


def _cents(price: str) -> int:
    dollars, cents = price.split(".")
    return int(dollars) * 100 + int(cents)


def _money(cents: int) -> str:
    return f"${cents // 100}.{cents % 100:02d}"


class ShopAssertionSuite:
    def supports(self, journey: str, prop: str) -> bool:
        return _PROPERTIES.get(prop, ("", ""))[0] == journey

    def oracle_for(self, prop: str) -> str:
        return _PROPERTIES[prop][1]

    def probe(self, assertion: Assertion, page_text: str) -> AssertionCheck:
        if assertion.property != "cart.line_quantity_total":
            return AssertionCheck(status="inconclusive", reason="unsupported_assertion")
        rows = {m["name"]: m for m in _ROW.finditer(page_text)}
        row = rows.get(assertion.item)
        if row is None:
            return AssertionCheck(status="inconclusive", reason="subject_not_found")
        if int(row["qty"]) != assertion.quantity:
            return AssertionCheck(status="inconclusive", reason="subject_mismatch")
        if "Discount: " in page_text or any(int(m["qty"]) < 1 for m in rows.values()):
            # A discount or a non-positive quantity makes a total mismatch ambiguous between
            # properties, so it earns no credit for this one.
            return AssertionCheck(status="inconclusive", reason="ambiguous_state")
        total = _TOTAL.search(page_text)
        if total is None:
            return AssertionCheck(status="inconclusive", reason="total_not_shown")
        shown = (-1 if total.group(1) else 1) * (int(total.group(2)) * 100 + int(total.group(3)))
        lines = sum(_cents(m["price"]) * int(m["qty"]) for m in rows.values())
        expected, observed = f"Total: {_money(lines)}", total.group(0)
        return AssertionCheck(
            status="pass" if shown == lines else "fail", expected=expected, observed=observed
        )


SHOP_ASSERTIONS = ShopAssertionSuite()
