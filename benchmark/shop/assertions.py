"""Public behavior assertions for the shop, checked by the verifier on replayed state.

The property names are public, and a detector may commit to one of them. The mapping to
internal oracle ids (used only for scoring) lives here, on the trusted side. Detectors must
not import this module.

A probe reads the page the replay ended on and the replayed actions that got there, so it
knows what was submitted. It never acts, so an assertion that needs the verifier's own extra
actions to fail earns nothing. A probe fails only when its own defect is the sole explanation
of the page. Anything another defect could also explain is inconclusive.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from benchmark.shop.app import DISCOUNT_CODE, PASSWORD, PRODUCTS, USERNAME
from src.browser.gateway import ActionRequest
from src.verification.models import Assertion, AssertionCheck

type Actions = Sequence[ActionRequest]
type Probe = Callable[[Assertion, str, Actions], AssertionCheck]

_ROW = re.compile(
    r'row "(?P<name>[^"$]+?) \$(?P<price>\d+\.\d\d) Quantity for [^"]+? (?P<qty>-?\d+) Update'
)
_MONEY = re.compile(r"(?P<line>Subtotal|Discount|Total): (?P<sign>-?)\$(?P<d>\d+)\.(?P<c>\d\d)")
_RESULT = re.compile(r"^\s*- text: (?P<name>.+?) \$\d+\.\d\d$", re.M)
_SUMMARY = re.compile(r'status: (?P<n>\d+) results? for "')
_PASSWORD_REF = "qa_password"  # the verifier's name for the fixture password
_SIGNED_IN = f"paragraph: Signed in as {USERNAME}"
_REJECTED = "alert: Invalid username or password"
_LEAVES_CART = frozenset({"/", "/login", "/account", "/search"})
_LEAVE_LINKS = frozenset({"Home", "Search", "Log in", "Account"})


def _cents(price: str) -> int:
    dollars, cents = price.split(".")
    return int(dollars) * 100 + int(cents)


def _money(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}${abs(cents) // 100}.{abs(cents) % 100:02d}"


def _unsure(reason: str) -> AssertionCheck:
    return AssertionCheck(status="inconclusive", reason=reason)


def _verdict(holds: bool, expected: str, observed: str) -> AssertionCheck:
    return AssertionCheck(status="pass" if holds else "fail", expected=expected, observed=observed)


# What the replayed actions did. Fields are named by label, or by a textbox's accessible name.


def _field(action: ActionRequest) -> str | None:
    locator = action.locator
    if action.kind != "fill" or locator is None:
        return None
    return locator.label if locator.label is not None else locator.name


def _clicked(action: ActionRequest, name: str, role: str = "button") -> bool:
    locator = action.locator
    return (
        action.kind == "click"
        and locator is not None
        and locator.role == role
        and locator.name == name
    )


def _submits(action: ActionRequest, button: str) -> bool:
    return _clicked(action, button) or (action.kind == "press" and action.key == "Enter")


def _path(action: ActionRequest) -> str | None:
    return urlsplit(action.path).path if action.kind == "navigate" and action.path else None


def _form(actions: Actions) -> dict[str, ActionRequest]:
    """The fills since the page last changed, for a form submitted by the action after them."""
    fields: dict[str, ActionRequest] = {}
    for action in actions:
        if action.kind in {"navigate", "click", "press"}:
            fields = {}
        elif (name := _field(action)) is not None:
            fields[name] = action
    return fields


# Login


@dataclass(frozen=True)
class _Login:
    username: str | None
    password: str | None
    secret: str | None

    @property
    def valid(self) -> bool:
        right = self.secret == _PASSWORD_REF or (self.secret is None and self.password == PASSWORD)
        return self.username == USERNAME and right

    @property
    def wrong_password(self) -> bool:
        return (
            self.username == USERNAME
            and self.secret is None
            and self.password is not None
            and self.password != PASSWORD
        )


def _last_login(actions: Actions) -> _Login | None:
    if not actions or not _submits(actions[-1], "Log in"):
        return None
    fields = _form(actions[:-1])
    user, word = fields.get("Username"), fields.get("Password")
    return _Login(
        username=user.value if user else None,
        password=word.value if word else None,
        secret=word.secret_ref if word else None,
    )


def _login_page(text: str) -> tuple[bool, bool]:
    signed_in = 'heading "Account"' in text and _SIGNED_IN in text
    rejected = 'heading "Log in"' in text and _REJECTED in text
    return signed_in, rejected


def _valid_login(_: Assertion, text: str, actions: Actions) -> AssertionCheck:
    login = _last_login(actions)
    if login is None:
        return _unsure("subject_not_found")
    if not login.valid:
        return _unsure("subject_mismatch")
    signed_in, rejected = _login_page(text)
    if signed_in == rejected:
        return _unsure("unexpected_page")
    observed = f"Signed in as {USERNAME}" if signed_in else "Invalid username or password"
    return _verdict(signed_in, f"Signed in as {USERNAME}", observed)


def _wrong_password(_: Assertion, text: str, actions: Actions) -> AssertionCheck:
    login = _last_login(actions)
    if login is None:
        return _unsure("subject_not_found")
    if not login.wrong_password:
        return _unsure("subject_mismatch")
    signed_in, rejected = _login_page(text)
    if signed_in == rejected:
        return _unsure("unexpected_page")
    observed = "Invalid username or password" if rejected else f"Signed in as {USERNAME}"
    return _verdict(rejected, "Invalid username or password", observed)


def _logout(_: Assertion, text: str, actions: Actions) -> AssertionCheck:
    if not actions or _path(actions[-1]) != "/account":
        return _unsure("subject_not_found")
    logouts = [i for i, action in enumerate(actions[:-1]) if _clicked(action, "Log out")]
    if not logouts:
        return _unsure("subject_not_found")
    if any(_submits(action, "Log in") for action in actions[logouts[-1] + 1 : -1]):
        return _unsure("subject_mismatch")
    signed_in = _SIGNED_IN in text
    signed_out = 'heading "Log in"' in text
    if signed_in == signed_out:
        return _unsure("unexpected_page")
    observed = "Log in page" if signed_out else f"Signed in as {USERNAME}"
    return _verdict(signed_out, "Log in page", observed)


# Search


def _searched(actions: Actions) -> str | None:
    """The raw query the last action searched for, or None if it did not search."""
    if not actions:
        return None
    last = actions[-1]
    if _path(last) == "/search":
        values = parse_qs(urlsplit(last.path or "").query, keep_blank_values=True).get("q")
        return values[0] if values else None
    if not _submits(last, "Search"):
        return None
    box: str | None = None
    for action in actions[:-1]:
        if action.kind == "navigate":
            on_search = _path(action) == "/search"
            query = parse_qs(urlsplit(action.path or "").query, keep_blank_values=True)
            box = (query.get("q") or [""])[0] if on_search else None
        elif _field(action) == "Search products" and box is not None:
            box = action.value or ""
    return box


def _matches(term: str) -> tuple[list[str], list[str]]:
    """Products matching the term ignoring letter case, then matching it exactly."""
    loose = [p.name for p in PRODUCTS if term.lower() in p.name.lower()]
    exact = [p.name for p in PRODUCTS if term in p.name]
    return loose, exact


def _shown(text: str, term: str) -> list[str] | None:
    """The result names on the search page for the term, or None if the page doesn't say."""
    if 'heading "Search"' not in text:
        return None
    if f'status: No products found for "{term}"' in text:
        return []
    summary = _SUMMARY.search(text)
    names = [m["name"] for m in _RESULT.finditer(text)]
    if summary is None or int(summary["n"]) != len(names):
        return None
    return names


def _search_term(actions: Actions) -> str | AssertionCheck:
    raw = _searched(actions)
    if raw is None:
        return _unsure("subject_not_found")
    term = raw.strip()
    return term if term else _unsure("subject_mismatch")


def _count(n: int, term: str) -> str:
    return f'{n} result{"" if n == 1 else "s"} for "{term}"'


def _letter_case(_: Assertion, text: str, actions: Actions) -> AssertionCheck:
    term = _search_term(actions)
    if isinstance(term, AssertionCheck):
        return term
    loose, exact = _matches(term)
    if loose == exact:
        return _unsure("subject_mismatch")  # this query's letter case changes nothing
    shown = _shown(text, term)
    if shown is None:
        return _unsure("count_not_shown")
    if shown == loose:
        return _verdict(True, _count(len(loose), term), _count(len(shown), term))
    if shown == exact and shown != loose[:-1]:
        return _verdict(False, _count(len(loose), term), _count(len(shown), term))
    return _unsure("ambiguous_state")


def _every_match(_: Assertion, text: str, actions: Actions) -> AssertionCheck:
    term = _search_term(actions)
    if isinstance(term, AssertionCheck):
        return term
    loose, exact = _matches(term)
    if not loose:
        return _unsure("subject_mismatch")
    shown = _shown(text, term)
    if shown is None:
        return _unsure("count_not_shown")
    if shown == loose:
        return _verdict(True, _count(len(loose), term), _count(len(shown), term))
    if shown == loose[:-1] and shown != exact:
        return _verdict(False, _count(len(loose), term), _count(len(shown), term))
    return _unsure("ambiguous_state")


def _empty_query(_: Assertion, text: str, actions: Actions) -> AssertionCheck:
    raw = _searched(actions)
    if raw is None:
        return _unsure("subject_not_found")
    if raw.strip():
        return _unsure("subject_mismatch")
    if "alert: Enter a search term" in text:
        return _verdict(True, "Enter a search term", "Enter a search term")
    if "Internal Server Error" in text and 'heading "Search"' not in text:
        return _verdict(False, "Enter a search term", "Internal Server Error")
    return _unsure("unexpected_page")


def _no_results(_: Assertion, text: str, actions: Actions) -> AssertionCheck:
    term = _search_term(actions)
    if isinstance(term, AssertionCheck):
        return term
    if _matches(term)[0]:
        return _unsure("subject_mismatch")  # some product matches, so this is no empty search
    message = f'No products found for "{term}"'
    if f"status: {message}" in text:
        return _verdict(True, message, message)
    on_page = 'heading "Search"' in text and f'textbox "Search products": {term}' in text
    if on_page and "status:" not in text and "alert:" not in text:
        return _verdict(False, message, "no message")
    return _unsure("unexpected_page")


# Cart


def _rows(text: str) -> dict[str, re.Match[str]]:
    return {m["name"]: m for m in _ROW.finditer(text)}


def _line_quantity_total(assertion: Assertion, text: str, _: Actions) -> AssertionCheck:
    rows = _rows(text)
    row = rows.get(assertion.item or "")
    if row is None:
        return _unsure("subject_not_found")
    if int(row["qty"]) != assertion.quantity:
        return _unsure("subject_mismatch")
    if "Discount: " in text or any(int(m["qty"]) < 1 for m in rows.values()):
        # A discount or a non-positive quantity makes a total mismatch ambiguous between
        # properties, so it earns no credit for this one.
        return _unsure("ambiguous_state")
    totals = _totals(text)
    if "Total" not in totals:
        return _unsure("total_not_shown")
    lines = sum(_cents(m["price"]) * int(m["qty"]) for m in rows.values())
    shown = totals["Total"]
    return _verdict(shown == lines, f"Total: {_money(lines)}", f"Total: {_money(shown)}")


def _remove(assertion: Assertion, text: str, actions: Actions) -> AssertionCheck:
    item = assertion.item or ""
    if not actions or not _clicked(actions[-1], f"Remove {item}"):
        return _unsure("subject_not_found")
    if 'heading "Cart"' not in text:
        return _unsure("unexpected_page")
    still = item in _rows(text)
    return _verdict(
        not still, f"{item} removed", f"{item} still in the cart" if still else "removed"
    )


def _non_positive(assertion: Assertion, text: str, actions: Actions) -> AssertionCheck:
    item = assertion.item or ""
    if not actions or not _clicked(actions[-1], f"Update {item}"):
        return _unsure("subject_not_found")
    typed = _form(actions[:-1]).get(f"Quantity for {item}")
    if typed is None or typed.value is None:
        return _unsure("subject_not_found")
    try:
        quantity = int(typed.value.strip())
    except ValueError:
        return _unsure("subject_mismatch")
    if quantity > 0:
        return _unsure("subject_mismatch")
    row = _rows(text).get(item)
    if row is None:
        return _unsure("subject_not_found")
    shown = int(row["qty"])
    expected = "Quantity must be between 1 and 99"
    if shown == quantity:
        return _verdict(False, expected, f"Quantity for {item} {shown}")
    if f"alert: {expected}" in text and shown >= 1:
        return _verdict(True, expected, expected)
    return _unsure("ambiguous_state")


def _persists(_: Assertion, text: str, actions: Actions) -> AssertionCheck:
    if not actions:
        return _unsure("subject_not_found")
    last = actions[-1]
    if _path(last) != "/cart" and not _clicked(last, "Cart", role="link"):
        return _unsure("subject_not_found")
    added: list[str] = []
    kept: list[str] = []  # items added before the replay last left the cart
    for action in actions[:-1]:
        locator = action.locator
        name = locator.name if action.kind == "click" and locator else None
        if name is not None and name.startswith("Remove "):
            return _unsure("subject_mismatch")  # a removal could explain a missing item
        if name is not None and locator is not None and locator.role == "button":
            if name.startswith("Add "):
                added.append(name.removeprefix("Add "))
        leaves = _path(action) in _LEAVES_CART or (
            name in _LEAVE_LINKS and locator is not None and locator.role == "link"
        )
        if leaves:
            kept = list(added)
    if not kept:
        return _unsure("subject_mismatch")
    if 'heading "Cart"' not in text:
        return _unsure("unexpected_page")
    rows = _rows(text)
    missing = [item for item in dict.fromkeys(kept) if item not in rows]
    observed = "Your cart is empty" if not rows else f"{', '.join(missing) or 'nothing'} missing"
    return _verdict(not missing, f"{', '.join(dict.fromkeys(kept))} still in the cart", observed)


def _totals(text: str) -> dict[str, int]:
    return {
        m["line"]: (-1 if m["sign"] else 1) * (int(m["d"]) * 100 + int(m["c"]))
        for m in _MONEY.finditer(text)
    }


def _discount(_: Assertion, text: str, actions: Actions) -> AssertionCheck:
    if not actions or not _clicked(actions[-1], "Apply code"):
        return _unsure("subject_not_found")
    code = _form(actions[:-1]).get("Discount code")
    if code is None or (code.value or "").strip().upper() != DISCOUNT_CODE:
        return _unsure("subject_mismatch")
    totals = _totals(text)
    if "Subtotal" not in totals or "Total" not in totals:
        return _unsure("unexpected_page")
    subtotal, total = totals["Subtotal"], totals["Total"]
    if subtotal == 0:
        return _unsure("ambiguous_state")
    once, twice = subtotal * 0.9, subtotal * 0.81
    expected = f"Total: {_money(round(once))}"
    if abs(total - once) <= 1:
        return _verdict(True, expected, f"Total: {_money(total)}")
    if abs(total - twice) <= 1:
        return _verdict(False, expected, f"Total: {_money(total)}")
    return _unsure("ambiguous_state")


@dataclass(frozen=True)
class _Property:
    journey: str
    oracle: str  # internal, for scoring only
    operands: frozenset[str]
    probe: Probe


_NONE: frozenset[str] = frozenset()
_ITEM = frozenset({"item"})

# Public property -> journey, internal oracle id, required operands and probe.
_PROPERTIES: dict[str, _Property] = {
    "login.valid_password_signs_in": _Property(
        "login", "login.valid_credentials_grant_access", _NONE, _valid_login
    ),
    "login.wrong_password_rejected": _Property(
        "login", "login.invalid_password_rejected", _NONE, _wrong_password
    ),
    "login.logout_ends_session": _Property("login", "login.logout_ends_session", _NONE, _logout),
    "search.ignores_letter_case": _Property(
        "search", "search.case_insensitive_match", _NONE, _letter_case
    ),
    "search.lists_every_match": _Property(
        "search", "search.returns_all_matches", _NONE, _every_match
    ),
    "search.empty_query_prompts": _Property(
        "search", "search.empty_query_prompts", _NONE, _empty_query
    ),
    "search.no_results_message": _Property(
        "search", "search.no_results_message", _NONE, _no_results
    ),
    "cart.line_quantity_total": _Property(
        "cart",
        "cart.total_reflects_quantity",
        frozenset({"item", "quantity"}),
        _line_quantity_total,
    ),
    "cart.remove_removes_selected": _Property(
        "cart", "cart.remove_removes_selected_item", _ITEM, _remove
    ),
    "cart.rejects_non_positive_quantity": _Property(
        "cart", "cart.rejects_non_positive_quantity", _ITEM, _non_positive
    ),
    "cart.keeps_items_across_pages": _Property(
        "cart", "cart.persists_across_pages", _NONE, _persists
    ),
    "cart.discount_applied_once": _Property("cart", "cart.discount_applied_once", _NONE, _discount),
}


class ShopAssertionSuite:
    def properties(self, journey: str | None = None) -> tuple[str, ...]:
        return tuple(
            name for name, p in _PROPERTIES.items() if journey is None or p.journey == journey
        )

    def supports(self, journey: str, prop: str) -> bool:
        found = _PROPERTIES.get(prop)
        return found is not None and found.journey == journey

    def oracle_for(self, prop: str) -> str:
        return _PROPERTIES[prop].oracle

    def probe(self, assertion: Assertion, page_text: str, actions: Actions) -> AssertionCheck:
        found = _PROPERTIES.get(assertion.property)
        if found is None:
            return _unsure("unsupported_assertion")
        given = {name for name in ("item", "quantity") if getattr(assertion, name) is not None}
        if given != found.operands:
            return _unsure("operands_mismatch")
        return found.probe(assertion, page_text, actions)


SHOP_ASSERTIONS = ShopAssertionSuite()
