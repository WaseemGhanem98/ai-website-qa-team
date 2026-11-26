"""Named controls for the shop, per journey, for the #15 harness's `activate(control)` tool.

Each control is a fixed gateway action sequence that an operator pre-authorized. The model
chooses which controls to use and in what order; it never supplies selectors, URLs or values.

Caveat for evaluation: a hand-written control list encodes test design. These controls cover
each journey's normal operations and were written from the page structure, not from the
defect list, but they overlap with what the oracles exercise. Discovered-element mode (the
alternative in docs/CONTRACTS_V2.md) avoids this; that choice is a joint decision.
"""

from src.browser.gateway import ActionRequest, Locator

Control = tuple[ActionRequest, ...]


def _go(path: str) -> Control:
    return (ActionRequest(kind="navigate", path=path),)


def _click(name: str) -> Control:
    return (ActionRequest(kind="click", locator=Locator(role="button", name=name)),)


def _fill(label: str, value: str) -> ActionRequest:
    return ActionRequest(kind="fill", locator=Locator(label=label), value=value)


SHOP_CONTROLS: dict[str, dict[str, Control]] = {
    "login": {
        "open_login": _go("/login"),
        "enter_username": (_fill("Username", "qa-user"),),
        "enter_password": (
            ActionRequest(kind="fill", locator=Locator(label="Password"), secret_ref="qa_password"),
        ),
        "enter_wrong_password": (_fill("Password", "wrong-password"),),
        "submit_login": _click("Log in"),
        "open_account": _go("/account"),
        "log_out": _click("Log out"),
    },
    "search": {
        "search_ceramic": _go("/search?q=Ceramic"),
        "search_mug": _go("/search?q=mug"),
        "search_mug_capitals": _go("/search?q=MUG"),
        "search_tee": _go("/search?q=Tee"),
        "search_blank": _go("/search?q="),
        "search_unmatched": _go("/search?q=zzqx"),
        "open_search": _go("/search"),
    },
    "cart": {
        "find_ceramic_mug": _go("/search?q=Ceramic"),
        "find_notebook": _go("/search?q=Notebook"),
        "find_lamp": _go("/search?q=Lamp"),
        "add_ceramic_mug": _click("Add Ceramic Mug"),
        "add_notebook": _click("Add Notebook"),
        "add_desk_lamp": _click("Add Desk Lamp"),
        "open_cart": _go("/cart"),
        "open_home": _go("/"),
        "set_mug_quantity_two": (
            _fill("Quantity for Ceramic Mug", "2"),
            *_click("Update Ceramic Mug"),
        ),
        "set_mug_quantity_negative": (
            _fill("Quantity for Ceramic Mug", "-1"),
            *_click("Update Ceramic Mug"),
        ),
        "remove_notebook": _click("Remove Notebook"),
        "apply_discount": (_fill("Discount code", "SAVE10"), *_click("Apply code")),
    },
}
