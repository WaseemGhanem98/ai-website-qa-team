"""Public behavior assertions for the shop, checked by the verifier on replayed state.

The property names are public, and a detector may commit to one of them. The mapping to
internal oracle ids (used only for scoring) lives here, on the trusted side. Detectors must
not import this module.

A probe reads the page the replay ended on and the replayed actions that got there, so it
knows what was submitted. It never acts, so an assertion that needs the verifier's own extra
actions to fail earns nothing. A probe fails only when its own defect is the sole explanation
of the page. Anything another defect could also explain is inconclusive.

Every replayed action must be one the probes can follow, or the claim is inconclusive: a
navigation with no repeated query parameter, a fill or an Enter in a field named by its label or
textbox name, or a click on a named button or link. Names must already be in the canonical form
the page uses, because Playwright trims and collapses whitespace before it matches one exactly.
A fill value may hold no control character, which a text field would drop or change.

Five properties are decoys: each stays true under every seeded defect, so a detector that claims
one is wrong. A decoy maps to a `decoy.` oracle id that no seeded defect uses.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from urllib.parse import parse_qs, parse_qsl, urlsplit

from benchmark.shop.app import DISCOUNT_CODE, PASSWORD, PRODUCTS, USERNAME
from benchmark.shop.oracles import PASSWORD_REF
from src.browser.gateway import ActionRequest, Locator
from src.verification.models import Assertion, AssertionCheck

type Actions = Sequence[ActionRequest]
type Probe = Callable[[Assertion, str, Actions], AssertionCheck]

# Whole snapshot lines only, so text typed into a field can't pass for a row or a total.
_ROW = re.compile(
    r'^\s*- row "(?P<name>[^"$]+?) \$(?P<price>\d+\.\d\d) Quantity for [^"]+? (?P<qty>-?\d+) '
    r'Update [^"]+":$',
    re.M,
)
_MONEY = re.compile(
    r'^\s*- status: "(?P<line>Subtotal|Discount|Total): (?P<sign>-?)\$(?P<d>\d+)\.(?P<c>\d\d)"$',
    re.M,
)
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")  # a text field would drop or change them
_RESULT = re.compile(r"^\s*- text: (?P<name>.+?) \$\d+\.\d\d$", re.M)
_CANONICAL = re.compile(r"[!-~]+(?: [!-~]+)*")  # printable ASCII words, single spaces
_FIELD_ROLES = frozenset({"textbox", "searchbox"})
_CONTROL_ROLES = frozenset({"button", "link"})
# The fields from which Enter submits each form, by the form's submit button.
_ENTER_SUBMITS = {
    "Log in": frozenset({"Username", "Password"}),
    "Search": frozenset({"Search products"}),
}
_SIGNED_IN = f"paragraph: Signed in as {USERNAME}"
_REJECTED = "alert: Invalid username or password"
_LEAVES_CART = frozenset({"/", "/login", "/account", "/search"})
_LEAVE_LINKS = frozenset({"Home", "Search", "Log in", "Account"})
# The decoys read whole lines too. A cart line must name one product throughout.
_ITEM_ROW = re.compile(
    r'^\s*- row "(?P<name>[^"$]+?) \$(?P<price>\d+\.\d\d) Quantity for (?P=name) '
    r'(?P<qty>-?\d+) Update (?P=name) Remove (?P=name)":$',
    re.M,
)
_ANY_ROW = re.compile(r'^\s*- row "(?!Item Price Quantity":$)', re.M)  # every row but the header
_ITEMS = re.compile(r'^\s*- paragraph: "Items: (?P<count>-?\d+)"$', re.M)
_LISTITEM = re.compile(r"^\s*- listitem:$", re.M)
_LISTED = re.compile(
    r'^\s*- listitem:\n\s*- text: (?P<label>.*)\n\s*- button "Add (?P<name>[^"]+)": Add to cart$',
    re.M,
)
_BOX = re.compile(r'^\s*- textbox "Search products"(?:: (?P<value>.*))?$', re.M)
_CATALOG = {product.name: product.cents for product in PRODUCTS}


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


def _canonical(name: str | None) -> str | None:
    return name if name is not None and _CANONICAL.fullmatch(name) else None


def _target(locator: Locator | None) -> str | None:
    """The field a locator names, or None if it names no field by a canonical name."""
    if locator is None:
        return None
    if locator.label is not None:
        return _canonical(locator.label)
    return _canonical(locator.name) if locator.role in _FIELD_ROLES else None


def _modeled(action: ActionRequest) -> bool:
    """Whether a probe can tell what this replayed action did to the page."""
    locator = action.locator
    match action.kind:
        case "navigate":
            pairs = parse_qsl(urlsplit(action.path or "").query, keep_blank_values=True)
            keys = [key for key, _ in pairs]
            return len(keys) == len(set(keys))  # the shop reads the last of repeated values
        case "fill":
            return _target(locator) is not None and not _CONTROL_CHARS.search(action.value or "")
        case "press":
            return action.key == "Enter" and _target(locator) is not None
        case "click":
            return (
                locator is not None
                and locator.role in _CONTROL_ROLES
                and _canonical(locator.name) is not None
            )
        case "observe" | "screenshot":
            return True
        case _:
            return False


def _field(action: ActionRequest) -> str | None:
    return _target(action.locator) if action.kind == "fill" else None


def _clicked(action: ActionRequest, name: str, role: str = "button") -> bool:
    locator = action.locator
    return (
        action.kind == "click"
        and locator is not None
        and locator.role == role
        and locator.name == name
    )


def _submits(action: ActionRequest, button: str) -> bool:
    """A click on the form's button, or Enter in one of the form's own fields."""
    if _clicked(action, button):
        return True
    enter = action.kind == "press" and action.key == "Enter"
    return enter and _target(action.locator) in _ENTER_SUBMITS[button]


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
        right = self.secret == PASSWORD_REF or (self.secret is None and self.password == PASSWORD)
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
        return values[0] if values and len(values) == 1 else None
    if not _submits(last, "Search"):
        return None
    box: str | None = None  # the search box's value, while the replay is known to be on /search
    for action in actions[:-1]:
        if action.kind == "navigate":
            on_search = _path(action) == "/search"
            query = parse_qs(urlsplit(action.path or "").query, keep_blank_values=True)
            values = query.get("q") or [""]
            box = values[0] if on_search and len(values) == 1 else None
        elif action.kind in {"click", "press"}:
            box = None  # the page may have changed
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
    names = [m["name"] for m in _RESULT.finditer(text)]
    if f"status: {_count(len(names), term)}" not in text:
        return None  # the page answered another query, or its count disagrees with its list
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


def _reloads_cart(action: ActionRequest) -> bool:
    """A step that ends on a freshly loaded cart, so the page shows what the server holds."""
    if _path(action) == "/cart" or _clicked(action, "Cart", role="link"):
        return True
    name = action.locator.name if action.kind == "click" and action.locator else None
    on_cart = ("Add ", "Update ", "Remove ")
    button = action.locator is not None and action.locator.role == "button"
    return button and name is not None and (name == "Apply code" or name.startswith(on_cart))


def _line_quantity_total(assertion: Assertion, text: str, actions: Actions) -> AssertionCheck:
    if not actions or not _reloads_cart(actions[-1]):
        return _unsure("subject_not_found")  # typed but unsubmitted values would show
    rows = _rows(text)
    row = rows.get(assertion.item or "")
    if row is None:
        return _unsure("subject_not_found")
    if int(row["qty"]) != assertion.quantity:
        return _unsure("subject_mismatch")
    totals = _totals(text)
    if "Discount" in totals or any(int(m["qty"]) < 1 for m in rows.values()):
        # A discount or a non-positive quantity makes a total mismatch ambiguous between
        # properties, so it earns no credit for this one.
        return _unsure("ambiguous_state")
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
    """The first Subtotal, Discount and Total status lines, in cents."""
    totals: dict[str, int] = {}
    for m in _MONEY.finditer(text):
        totals.setdefault(m["line"], (-1 if m["sign"] else 1) * (int(m["d"]) * 100 + int(m["c"])))
    return totals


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


# Decoys: behaviors no seeded defect breaks


def _line(text: str, line: str) -> bool:
    """Whether the snapshot has this whole line, at any depth."""
    return re.search(rf"^\s*- {re.escape(line)}$", text, re.M) is not None


def _heading(text: str, title: str) -> bool:
    return _line(text, f'heading "{title}" [level=1]')


def _signed_out_account(_: Assertion, text: str, actions: Actions) -> AssertionCheck:
    if not actions or _path(actions[-1]) != "/account":
        return _unsure("subject_not_found")
    if any(_submits(action, "Log in") for action in actions):
        return _unsure("subject_mismatch")  # a login could explain a signed-in page
    signed_in = _line(text, _SIGNED_IN)
    signed_out = _heading(text, "Log in")
    if signed_in == signed_out:
        return _unsure("unexpected_page")
    observed = "Log in page" if signed_out else f"Signed in as {USERNAME}"
    return _verdict(signed_out, "Log in page", observed)


def _result_prices(_: Assertion, text: str, actions: Actions) -> AssertionCheck:
    term = _search_term(actions)
    if isinstance(term, AssertionCheck):
        return term
    if not _heading(text, "Search"):
        return _unsure("unexpected_page")
    listed = [(m["name"], m["label"]) for m in _LISTED.finditer(text)]
    items = len(_LISTITEM.findall(text))
    if not items:
        return _unsure("subject_mismatch")  # nothing is listed, so no result lacks a price
    names = [name for name, _ in listed]
    if len(listed) != items or len(set(names)) != items or not _CATALOG.keys() >= set(names):
        return _unsure("unexpected_page")
    if not _line(text, f"status: {_count(items, term)}"):
        return _unsure("count_not_shown")  # the page answered another query
    # Each result reads "<name> <price>". Anything but a missing or different price is unclear.
    shape = r"{}(?: \$\d+\.\d\d)?"
    if any(not re.fullmatch(shape.format(re.escape(name)), label) for name, label in listed):
        return _unsure("unexpected_page")
    expected = [f"{name} {_money(_CATALOG[name])}" for name in names]
    shown = [label for _, label in listed]
    return _verdict(shown == expected, ", ".join(expected), ", ".join(shown))


def _shown_value(value: str | None) -> str | None:
    """A field's value as the snapshot shows it. Quoted values escape quotes and backslashes."""
    if value is None:
        return ""
    if not value.startswith('"'):
        return value
    if len(value) < 2 or not value.endswith('"'):
        return None
    return re.sub(r"\\(.)", r"\1", value[1:-1])


def _query_kept(_: Assertion, text: str, actions: Actions) -> AssertionCheck:
    raw = _searched(actions)
    if raw is None:
        return _unsure("subject_not_found")
    # A blank query may get an error page with no box, the snapshot trims a padded one, and the
    # gateway redacts the fixture password. None of those says the box lost the query.
    if not _CANONICAL.fullmatch(raw) or PASSWORD in raw:
        return _unsure("subject_mismatch")
    boxes = list(_BOX.finditer(text))
    if not _heading(text, "Search") or len(boxes) != 1:
        return _unsure("unexpected_page")
    shown = _shown_value(boxes[0]["value"])
    if shown is None:
        return _unsure("unexpected_page")
    # The gateway writes "[secret:<name>]" over any secret it holds, and a probe can't know them
    # all. A marker the query didn't have means the box held something the probe can't read.
    if shown != raw and "[secret:" in shown:
        return _unsure("unexpected_page")
    return _verdict(shown == raw, f'Search box: "{raw}"', f'Search box: "{shown}"')


def _cart_lines(text: str, actions: Actions) -> list[re.Match[str]] | AssertionCheck:
    """The lines of a freshly loaded cart, each one a catalog product's row."""
    if not actions or not _reloads_cart(actions[-1]):
        return _unsure("subject_not_found")  # typed but unsubmitted values would show
    if not _heading(text, "Cart"):
        return _unsure("unexpected_page")
    lines = list(_ITEM_ROW.finditer(text))
    names = {m["name"] for m in lines}
    if len(lines) != len(_ANY_ROW.findall(text)) or len(names) != len(lines):
        return _unsure("unexpected_page")
    if not _CATALOG.keys() >= names:
        return _unsure("unexpected_page")
    return lines if lines else _unsure("subject_not_found")


def _catalog_prices(_: Assertion, text: str, actions: Actions) -> AssertionCheck:
    lines = _cart_lines(text, actions)
    if isinstance(lines, AssertionCheck):
        return lines
    expected = [f"{m['name']} {_money(_CATALOG[m['name']])}" for m in lines]
    shown = [f"{m['name']} ${m['price']}" for m in lines]
    return _verdict(shown == expected, ", ".join(expected), ", ".join(shown))


def _item_count(_: Assertion, text: str, actions: Actions) -> AssertionCheck:
    lines = _cart_lines(text, actions)
    if isinstance(lines, AssertionCheck):
        return lines
    counts = _ITEMS.findall(text)
    if len(counts) != 1:
        return _unsure("unexpected_page")
    quantities = sum(int(m["qty"]) for m in lines)
    return _verdict(int(counts[0]) == quantities, f"Items: {quantities}", f"Items: {counts[0]}")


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
    # Decoys. Their oracle ids are benchmark.shop.oracles.DECOY_ORACLES; none scores as a defect.
    "login.signed_out_account_shows_login": _Property(
        "login", "decoy.login.signed_out_account_shows_login", _NONE, _signed_out_account
    ),
    "search.results_show_prices": _Property(
        "search", "decoy.search.results_show_prices", _NONE, _result_prices
    ),
    "search.query_kept_in_box": _Property(
        "search", "decoy.search.query_kept_in_box", _NONE, _query_kept
    ),
    "cart.prices_match_catalog": _Property(
        "cart", "decoy.cart.prices_match_catalog", _NONE, _catalog_prices
    ),
    "cart.item_count_matches_quantities": _Property(
        "cart", "decoy.cart.item_count_matches_quantities", _NONE, _item_count
    ),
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
        if not all(_modeled(action) for action in actions):
            return _unsure("unmodeled_action")
        return found.probe(assertion, page_text, actions)


SHOP_ASSERTIONS = ShopAssertionSuite()
