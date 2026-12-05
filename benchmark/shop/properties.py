"""Public catalog of the shop's behavior properties: what a detector may be told.

One entry per public property: its name, its journey, the operands a report on it carries and
one sentence a tester reads. This module is plain data and imports nothing from the benchmark
or from `src`. How a property is checked, and what a failing check is scored as, stay on the
trusted side in `benchmark/shop/assertions.py`. A test keeps the two tables in step on names,
journeys and operands.

A sentence states how the shop should behave. It names an operand in backticks when the
property takes one. Add a property by adding one entry; `for_journey` returns entries in name
order, so where an entry sits in this table carries no meaning.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class PublicProperty:
    name: str
    journey: str
    operands: tuple[str, ...]
    says: str


_ITEM = ("item",)

PUBLIC_PROPERTIES: tuple[PublicProperty, ...] = (
    PublicProperty(
        "login.valid_password_signs_in",
        "login",
        (),
        "Logging in as the test account with its correct password opens the account page.",
    ),
    PublicProperty(
        "login.wrong_password_rejected",
        "login",
        (),
        "Logging in as the test account with another password is refused with a message.",
    ),
    PublicProperty(
        "login.logout_ends_session",
        "login",
        (),
        "After logging out, opening the account page asks you to log in again.",
    ),
    PublicProperty(
        "search.ignores_letter_case",
        "search",
        (),
        "A search finds the same products whether the query is typed in capitals or small letters.",
    ),
    PublicProperty(
        "search.lists_every_match",
        "search",
        (),
        "A search lists every product whose name contains the query.",
    ),
    PublicProperty(
        "search.empty_query_prompts",
        "search",
        (),
        "Searching with nothing typed shows a prompt on the search page.",
    ),
    PublicProperty(
        "search.no_results_message",
        "search",
        (),
        "A search that matches no product says so in a message.",
    ),
    PublicProperty(
        "cart.line_quantity_total",
        "cart",
        ("item", "quantity"),
        "With `item` in the cart at `quantity`, the total is the sum of each price times its "
        "quantity.",
    ),
    PublicProperty(
        "cart.remove_removes_selected",
        "cart",
        _ITEM,
        "Removing `item` takes that item out of the cart.",
    ),
    PublicProperty(
        "cart.rejects_non_positive_quantity",
        "cart",
        _ITEM,
        "A quantity for `item` that is not a positive number is refused, and the cart keeps its "
        "quantity.",
    ),
    PublicProperty(
        "cart.keeps_items_across_pages",
        "cart",
        (),
        "Items added to the cart are still in it after you visit another page and come back.",
    ),
    PublicProperty(
        "cart.discount_applied_once",
        "cart",
        (),
        "Applying the discount code reduces the total by that code's discount and no more.",
    ),
    PublicProperty(
        "login.signed_out_account_shows_login",
        "login",
        (),
        "Opening the account page while signed out shows the login page.",
    ),
    PublicProperty(
        "search.results_show_prices",
        "search",
        (),
        "Every product in the search results shows its price.",
    ),
    PublicProperty(
        "search.query_kept_in_box",
        "search",
        (),
        "After a search, the search box still holds the query you submitted.",
    ),
    PublicProperty(
        "cart.prices_match_catalog",
        "cart",
        (),
        "Each line in the cart shows the listed price of its product.",
    ),
    PublicProperty(
        "cart.item_count_matches_quantities",
        "cart",
        (),
        "The item count at the top of the page equals the sum of the quantities in the cart.",
    ),
)


def for_journey(journey: str) -> tuple[PublicProperty, ...]:
    """The journey's entries, in name order."""
    return tuple(
        sorted((p for p in PUBLIC_PROPERTIES if p.journey == journey), key=lambda p: p.name)
    )
