"""Named search and cart controls for the Oscar shop, each a fixed, pre-authorized sequence.

Searches type into the search box in Oscar's page header and press its button, as a person
would. Control names are unique across journeys, because the oracles look them up by name.

Oscar's cart quantity boxes have no accessible name, and every line has its own "Update"
button, so `set_quantity_two` is only unambiguous while the cart holds one line. The detector
script and the oracles use it only then (a test checks the script's order).
"""

from benchmark.shop.controls import Control
from src.browser.gateway import ActionRequest, Locator, Scope

# Product pages, by the slugs Oscar gives the seeded catalogue (benchmark/oscar_site/seed.py).
PRODUCTS = {
    "enamel_mug": "/catalogue/enamel-mug_1/",
    "dot_grid_notebook": "/catalogue/dot-grid-notebook_2/",
    "brass_desk_lamp": "/catalogue/brass-desk-lamp_3/",
}
COUPON = "SAVE10"


def _go(path: str) -> Control:
    return (ActionRequest(kind="navigate", path=path),)


def _click(name: str, role: str = "button") -> ActionRequest:
    return ActionRequest(kind="click", locator=Locator(role=role, name=name))


def _search(term: str) -> Control:
    return (
        ActionRequest(kind="fill", locator=Locator(role="textbox", name="Search"), value=term),
        _click("Search"),
    )


OSCAR_CONTROLS: dict[str, dict[str, Control]] = {
    "search": {
        "open_catalogue": _go("/catalogue/"),
        "search_mug": _search("mug"),
        "search_mug_capitals": _search("MUG"),
        "search_lamp": _search("lamp"),
        "search_blank": _search(""),
        "search_unmatched": _search("zzqx"),
    },
    "cart": {
        **{f"open_{name}": _go(path) for name, path in PRODUCTS.items()},
        "add_to_cart": (_click("Add to cart"),),
        "open_cart": _go("/basket/"),
        "set_quantity_two": (
            ActionRequest(kind="fill", locator=Locator(role="spinbutton"), value="2"),
            _click("Update"),
        ),
        "open_coupon_form": (_click("I have a coupon code...", role="link"),),
        "apply_coupon": (
            ActionRequest(
                kind="fill", locator=Locator(role="textbox", name="Code *"), value=COUPON
            ),
            _click("Add coupon"),
        ),
    },
}


def oscar_scope(origin: str) -> Scope:
    """Oscar's pages run longer than the default observation, and its cart updates in place."""
    return Scope(
        origin=origin,
        observation_limit=4000,
        wait_for_network_idle=True,
        # Stay in the storefront: no checkout, account, staff dashboard or Django admin.
        denied_path_prefixes=("/checkout/", "/accounts/", "/dashboard/", "/admin/"),
    )
