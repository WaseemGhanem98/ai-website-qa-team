"""Expected-behavior oracles for the shop. Verifier-side code: detector workers never see it.

Each oracle drives a fresh gateway through a fixed script and checks one behavior.
It returns `inconclusive` when its own script cannot run, so a broken check is never a bug.
"""

import re
from collections.abc import Awaitable, Callable

from src.browser.gateway import ActionRequest, ActionResult, Gateway, Locator
from src.verification.models import OracleVerdict, Severity

USERNAME = "qa-user"
PASSWORD_REF = "qa_password"


class _Inconclusive(Exception):
    pass


class _Run:
    def __init__(self, gateway: Gateway):
        self.gateway = gateway
        self.ids: list[int] = []

    async def do(self, request: ActionRequest, *, allow_blocked: bool = False) -> ActionResult:
        result = await self.gateway.perform(request)
        self.ids.append(result.action_id)
        if result.outcome == "error" or (result.outcome == "blocked" and not allow_blocked):
            raise _Inconclusive(f"{request.kind} {result.outcome}: {result.reason}")
        return result

    async def go(self, path: str) -> ActionResult:
        return await self.do(ActionRequest(kind="navigate", path=path))

    async def click(self, name: str, role: str = "button") -> ActionResult:
        return await self.do(ActionRequest(kind="click", locator=Locator(role=role, name=name)))

    async def fill(self, label: str, value: str | None = None, secret: str | None = None) -> None:
        await self.do(
            ActionRequest(kind="fill", locator=Locator(label=label), value=value, secret_ref=secret)
        )

    async def text(self) -> str:
        return (await self.do(ActionRequest(kind="observe"))).text

    async def login(self, password: str | None = None) -> None:
        await self.go("/login")
        await self.fill("Username", USERNAME)
        if password is None:
            await self.fill("Password", secret=PASSWORD_REF)
        else:
            await self.fill("Password", password)
        await self.click("Log in")

    async def add(self, query: str, product: str) -> None:
        await self.go(f"/search?q={query}")
        await self.click(f"Add {product}")


def _total(text: str) -> str:
    match = re.search(r"Total: (-?\$\d+\.\d\d)", text)
    return match.group(1) if match else "no total shown"


def _first_line(text: str, needles: tuple[str, ...]) -> str:
    for line in text.splitlines():
        if any(needle in line for needle in needles):
            return line.strip(" -")
    return "not shown"


Check = Callable[[_Run], Awaitable[tuple[bool, str, str]]]


async def _valid_login(run: _Run) -> tuple[bool, str, str]:
    await run.login()
    text = await run.text()
    return (
        "Signed in as qa-user" in text,
        "Signed in as qa-user",
        _first_line(text, ("Signed in", "Invalid")),
    )


async def _invalid_login(run: _Run) -> tuple[bool, str, str]:
    await run.login(password="wrong-password")
    text = await run.text()
    rejected = "Invalid username or password" in text and "Signed in" not in text
    return rejected, "Invalid username or password", _first_line(text, ("Signed in", "Invalid"))


async def _logout(run: _Run) -> tuple[bool, str, str]:
    await run.login()
    await run.click("Log out")
    result = await run.go("/account")
    text = await run.text()
    observed = f"{result.url}: {_first_line(text, ('Signed in', 'Log in'))}"
    return result.url == "/login" and "Signed in" not in text, "/login after logout", observed


async def _search_count(run: _Run, query: str, expected: int) -> tuple[bool, str, str]:
    await run.go(f"/search?q={query}")
    text = await run.text()
    match = re.search(r"(\d+) results? for", text)
    found = int(match.group(1)) if match else 0
    want = f"{expected} results for {query}"
    observed = f"{found} results" if match else _first_line(text, ("No products", "result"))
    return found == expected, want, observed


async def _case_insensitive(run: _Run) -> tuple[bool, str, str]:
    return await _search_count(run, "MUG", 2)


async def _all_matches(run: _Run) -> tuple[bool, str, str]:
    return await _search_count(run, "Tee", 2)


async def _empty_query(run: _Run) -> tuple[bool, str, str]:
    await run.go("/search?q=")
    text = await run.text()
    observed = _first_line(text, ("Enter a search term", "Internal Server Error"))
    return "Enter a search term" in text, "Enter a search term", observed


async def _no_results(run: _Run) -> tuple[bool, str, str]:
    await run.go("/search?q=zzqx")
    text = await run.text()
    shown = 'No products found for "zzqx"' in text
    return shown, 'No products found for "zzqx"', _first_line(text, ("No products", "result"))


async def _total_quantity(run: _Run) -> tuple[bool, str, str]:
    await run.add("Ceramic", "Ceramic Mug")
    await run.fill("Quantity for Ceramic Mug", "2")
    await run.click("Update Ceramic Mug")
    text = await run.text()
    return _total(text) == "$24.00", "Total: $24.00", f"Total: {_total(text)}"


async def _remove_selected(run: _Run) -> tuple[bool, str, str]:
    await run.add("Ceramic", "Ceramic Mug")
    await run.add("Notebook", "Notebook")
    await run.click("Remove Notebook")
    text = await run.text()
    kept = "Ceramic Mug" in text and "Notebook" not in text
    items = [name for name in ("Ceramic Mug", "Notebook") if name in text]
    return kept, "Ceramic Mug only", ", ".join(items) or "empty cart"


async def _non_positive(run: _Run) -> tuple[bool, str, str]:
    await run.add("Ceramic", "Ceramic Mug")
    await run.fill("Quantity for Ceramic Mug", "-1")
    await run.click("Update Ceramic Mug")
    text = await run.text()
    rejected = "Quantity must be between 1 and 99" in text and _total(text) == "$12.00"
    return rejected, "Quantity rejected, Total: $12.00", f"Total: {_total(text)}"


async def _persists(run: _Run) -> tuple[bool, str, str]:
    await run.add("Ceramic", "Ceramic Mug")
    await run.go("/")
    await run.go("/cart")
    text = await run.text()
    kept = "Ceramic Mug" in text and "Items: 1" in text
    return kept, "Ceramic Mug still in cart", "Ceramic Mug in cart" if kept else "cart emptied"


async def _discount_once(run: _Run) -> tuple[bool, str, str]:
    await run.add("Lamp", "Desk Lamp")
    await run.fill("Discount code", "SAVE10")
    await run.click("Apply code")
    text = await run.text()
    return _total(text) == "$31.50", "Total: $31.50", f"Total: {_total(text)}"


ORACLES: dict[str, Check] = {
    "login.valid_credentials_grant_access": _valid_login,
    "login.invalid_password_rejected": _invalid_login,
    "login.logout_ends_session": _logout,
    "search.case_insensitive_match": _case_insensitive,
    "search.returns_all_matches": _all_matches,
    "search.empty_query_prompts": _empty_query,
    "search.no_results_message": _no_results,
    "cart.total_reflects_quantity": _total_quantity,
    "cart.remove_removes_selected_item": _remove_selected,
    "cart.rejects_non_positive_quantity": _non_positive,
    "cart.persists_across_pages": _persists,
    "cart.discount_applied_once": _discount_once,
}


async def run_oracle(oracle: str, gateway: Gateway) -> OracleVerdict:
    """Run one oracle on a freshly opened gateway (fresh browser context, fresh cookies)."""
    check = ORACLES[oracle]
    run = _Run(gateway)
    try:
        passed, expected, observed = await check(run)
    except _Inconclusive as error:
        return OracleVerdict(
            oracle=oracle,
            status="inconclusive",
            expected="oracle script completes",
            observed=str(error),
            action_ids=tuple(run.ids),
        )
    return OracleVerdict(
        oracle=oracle,
        status="pass" if passed else "fail",
        expected=expected,
        observed=observed,
        action_ids=tuple(run.ids),
    )


_SEVERITY: dict[str, Severity] = {
    "login.valid_credentials_grant_access": "critical",
    "login.invalid_password_rejected": "critical",
    "login.logout_ends_session": "high",
    "search.case_insensitive_match": "medium",
    "search.returns_all_matches": "medium",
    "search.empty_query_prompts": "medium",
    "search.no_results_message": "low",
    "cart.total_reflects_quantity": "high",
    "cart.remove_removes_selected_item": "high",
    "cart.rejects_non_positive_quantity": "medium",
    "cart.persists_across_pages": "high",
    "cart.discount_applied_once": "high",
}


# Oracle ids of the decoy properties in benchmark/shop/assertions.py: behaviors that stay true
# under every seeded defect. They have no script here, so journey-level verification never runs
# one, and no seeded defect uses one, so a reproduced decoy never scores as a detection.
DECOY_ORACLES: frozenset[str] = frozenset(
    {
        "decoy.login.signed_out_account_shows_login",
        "decoy.search.results_show_prices",
        "decoy.search.query_kept_in_box",
        "decoy.cart.prices_match_catalog",
        "decoy.cart.item_count_matches_quantities",
    }
)


class ShopOracleSuite:
    """The shop's oracles in the shape the verifier expects."""

    def for_journey(self, journey: str) -> tuple[str, ...]:
        return tuple(sorted(name for name in ORACLES if name.startswith(f"{journey}.")))

    def severity(self, oracle: str) -> Severity:
        return "low" if oracle in DECOY_ORACLES else _SEVERITY[oracle]

    async def run(self, oracle: str, gateway: Gateway) -> OracleVerdict:
        return await run_oracle(oracle, gateway)


SHOP_ORACLES = ShopOracleSuite()
