"""The detector's generic cart checks and the verifier's oracles for a real Django Oscar shop.

Fixtures under tests/fixtures/oscar are accessibility snapshots captured from a real Oscar
4.2.1 cart on loopback (see the development log). They are fixtures, not live evidence: the
live runs are in tests/integration/test_oscar_live.py. Altered copies stand in for a broken
shop, since nothing in the real one is changed to plant a defect.
"""

import ast
from pathlib import Path

import pytest

from benchmark.oscar.controls import OSCAR_CONTROLS
from benchmark.oscar.detector import OSCAR, SCRIPTS, read_cart, site_checks
from benchmark.oscar.oracles import OSCAR_ORACLES, judge

FIXTURES = Path(__file__).parents[1] / "fixtures" / "oscar"


def _page(name: str) -> str:
    return (FIXTURES / name).read_text()


def _checks(text: str, control: str = "open_cart") -> list[str]:
    return [check for check, _, _ in site_checks(control, text, OSCAR.new_state())]


def test_a_real_oscar_cart_is_read_line_by_line():
    cart = read_cart(_page("cart-with-coupon.txt"))
    assert cart.lines == [("Enamel Mug", 2, 1200, 2400), ("Brass Desk Lamp", 1, 3400, 3400)]
    assert (cart.before, cart.discounts, cart.after) == (5800, [-580], 5220)
    assert (cart.shipping, cart.order) == (0, 5220)


def test_a_cart_without_a_coupon_has_one_cart_total():
    cart = read_cart(_page("cart-mug-quantity-two.txt"))
    assert cart.lines == [("Enamel Mug", 2, 1200, 2400)]
    assert (cart.before, cart.discounts, cart.after, cart.order) == (2400, [], None, 2400)


@pytest.mark.parametrize(
    "name", ["product.txt", "cart-mug-quantity-two.txt", "cart-with-coupon.txt", "cart-empty.txt"]
)
def test_the_real_shop_raises_no_finding(name):
    assert _checks(_page(name)) == []


@pytest.mark.parametrize(
    ("old", "new", "check"),
    [
        ("- paragraph: $24.00", "- paragraph: $12.00", "line_total_mismatch"),
        (
            'row "Cart total (before discounts) $58.00"',
            'row "Cart total (before discounts) $46.00"',
            "subtotal_mismatch",
        ),
        (
            'row "Cart total (after discounts) $52.20"',
            'row "Cart total (after discounts) $58.00"',
            "discount_total_mismatch",
        ),
        ('row "Order total $52.20"', 'row "Order total $58.00"', "order_total_mismatch"),
        (
            "- paragraph: $34.00\n- paragraph: $34.00",
            "- paragraph: -$34.00\n- paragraph: -$34.00",
            "negative_amount",
        ),
        ('- heading "Cart" [level=1]', '- heading "Server Error (500)" [level=1]', "server_error"),
    ],
)
def test_each_inconsistency_in_an_altered_cart_is_flagged(old, new, check):
    page = _page("cart-with-coupon.txt")
    assert old in page, "fixture changed; update the alteration"
    assert check in _checks(page.replace(old, new))


def test_an_item_that_vanishes_from_the_cart_is_flagged():
    state = OSCAR.new_state()
    assert site_checks("open_cart", _page("cart-with-coupon.txt"), state) == []
    # The same cart, later, without the lamp: nothing removed it.
    vanished = site_checks("open_cart", _page("cart-mug-quantity-two.txt"), state)
    assert [check for check, _, _ in vanished] == ["items_vanished"]
    assert "Brass Desk Lamp" in vanished[0][2]


def test_the_quantity_is_changed_while_the_mug_is_the_only_line():
    # Oscar's quantity boxes have no label. With one line in the cart, the gateway's
    # unambiguous locator (the only spinbutton, the only Update button) finds the mug.
    script = SCRIPTS["cart"]
    first_add, change = script.index("add_to_cart"), script.index("set_quantity_two")
    assert first_add < change < script.index("add_to_cart", first_add + 1)


def test_every_scripted_control_exists():
    for journey, script in SCRIPTS.items():
        assert set(script) <= set(OSCAR_CONTROLS[journey])
    assert set(SCRIPTS) == {"search", "cart"}


def test_the_detector_never_sees_the_oracles():
    source = (Path(__file__).parents[2] / "benchmark" / "oscar" / "detector.py").read_text()
    imported = {
        node.module
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert "benchmark.oscar.oracles" not in imported


@pytest.mark.parametrize(
    ("oracle", "page", "passed"),
    [
        ("cart.total_reflects_quantity", "cart-mug-quantity-two.txt", True),
        ("cart.persists_across_pages", "cart-mug-quantity-two.txt", True),
        ("cart.persists_across_pages", "cart-empty.txt", False),
    ],
)
def test_oracles_judge_real_pages(oracle, page, passed):
    verdict = judge(oracle, _page(page))
    assert verdict[0] is passed


def test_the_quantity_oracle_fails_when_the_total_ignores_quantity():
    page = _page("cart-mug-quantity-two.txt").replace("$24.00", "$12.00")
    passed, expected, observed = judge("cart.total_reflects_quantity", page)
    assert (passed, expected, observed) == (False, "Order total $24.00", "Order total $12.00")


def test_the_coupon_oracle_expects_ten_percent_off_the_lamp():
    lamp = _page("cart-with-coupon.txt")
    passed, expected, _ = judge("cart.coupon_takes_ten_percent", lamp)
    # This fixture also holds two mugs, so its order total is not the lamp-only $30.60.
    assert (passed, expected) == (False, "Order total $30.60")


def test_the_oracle_suite_covers_the_cart():
    assert OSCAR_ORACLES.for_journey("cart") == (
        "cart.coupon_takes_ten_percent",
        "cart.persists_across_pages",
        "cart.total_reflects_quantity",
    )
    assert OSCAR_ORACLES.for_journey("login") == ()
    assert all(OSCAR_ORACLES.severity(o) == "high" for o in OSCAR_ORACLES.for_journey("cart"))
