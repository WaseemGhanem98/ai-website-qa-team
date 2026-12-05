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
        "Searching with nothing typed asks you to enter a search term.",
    ),
    PublicProperty(
        "search.no_results_message",
        "search",
        (),
        "A search that matches no product says that no products were found.",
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
        "Setting the quantity of `item` to zero or less is refused, and the cart keeps its "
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
        "The discount code takes ten percent off the subtotal, one time.",
    ),
)


def for_journey(journey: str) -> tuple[PublicProperty, ...]:
    """The journey's entries, in name order."""
    return tuple(
        sorted((p for p in PUBLIC_PROPERTIES if p.journey == journey), key=lambda p: p.name)
    )
