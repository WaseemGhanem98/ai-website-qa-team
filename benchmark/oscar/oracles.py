"""Expected-behavior oracles for the Oscar shop's search and cart. Verifier-side: detectors
never see it.

Each oracle drives a fresh gateway (fresh browser, so a fresh cart) through a fixed script and
checks one behavior the shop promises. It is `inconclusive` when its own script cannot run, so
a broken check is never reported as a bug. `judge` holds each oracle's verdict on the final
page, so it can be tested on captured pages.
"""

from collections.abc import Awaitable, Callable

from benchmark.oscar.controls import OSCAR_CONTROLS, oscar_scope
from benchmark.oscar.detector import read_cart, read_search
from src.browser.gateway import ActionRequest, Gateway
from src.verification.models import OracleVerdict, Severity

__all__ = ["OSCAR_ORACLES", "judge", "oscar_scope"]


class _Inconclusive(Exception):
    pass


# Control names are unique across journeys (a test checks this), so one lookup serves all.
_CONTROLS = {name: c for controls in OSCAR_CONTROLS.values() for name, c in controls.items()}


class _Run:
    def __init__(self, gateway: Gateway):
        self.gateway = gateway
        self.ids: list[int] = []

    async def control(self, name: str) -> None:
        for request in _CONTROLS[name]:
            result = await self.gateway.perform(request)
            self.ids.append(result.action_id)
            if result.outcome != "ok":
                raise _Inconclusive(f"{name}: {request.kind} {result.outcome} {result.reason}")

    async def text(self) -> str:
        result = await self.gateway.perform(ActionRequest(kind="observe"))
        self.ids.append(result.action_id)
        return result.text


def _order(text: str) -> str:
    order = read_cart(text).order
    return "no order total shown" if order is None else f"${order / 100:.2f}"


_SCRIPTS: dict[str, tuple[str, ...]] = {
    "search.finds_product_by_name": ("open_catalogue", "search_mug"),
    "search.ignores_letter_case": ("open_catalogue", "search_mug_capitals"),
    "search.unmatched_lists_nothing": ("open_catalogue", "search_unmatched"),
    "cart.total_reflects_quantity": (
        "open_enamel_mug",
        "add_to_cart",
        "open_cart",
        "set_quantity_two",
    ),
    "cart.coupon_takes_ten_percent": (
        "open_brass_desk_lamp",
        "add_to_cart",
        "open_cart",
        "open_coupon_form",
        "apply_coupon",
    ),
    "cart.persists_across_pages": (
        "open_enamel_mug",
        "add_to_cart",
        "open_dot_grid_notebook",
        "open_cart",
    ),
}


def _search_term(oracle: str) -> str:
    """What the oracle's script typed: the value of its last control's fill."""
    fill = _CONTROLS[_SCRIPTS[oracle][-1]][0]
    assert fill.kind == "fill" and fill.value is not None
    return fill.value


def _listed(text: str, term: str) -> tuple[list[str], str]:
    """The names listed for `term`, and what the page shows, in words."""
    page = read_search(text)
    if page is None:
        return [], "no search results page"
    if page.query != term:
        return [], f'Results for "{page.query}" instead'
    names = [name for name, _ in page.results]
    if not names:
        return [], f'No results for "{term}"'
    noun = "result" if len(names) == 1 else "results"
    return names, f'{len(names)} {noun} for "{term}": {", ".join(names)}'


def judge(oracle: str, text: str) -> tuple[bool, str, str]:
    """The oracle's verdict on its final page: (passed, expected, observed)."""
    if oracle in ("search.finds_product_by_name", "search.ignores_letter_case"):
        term = _search_term(oracle)
        names, observed = _listed(text, term)
        return "Enamel Mug" in names, f'Enamel Mug listed for "{term}"', observed
    if oracle == "search.unmatched_lists_nothing":
        term = _search_term(oracle)
        page = read_search(text)
        names, observed = _listed(text, term)
        passed = page is not None and page.query == term and not names and page.count == 0
        return passed, f'No results for "{term}"', observed
    if oracle == "cart.total_reflects_quantity":
        observed = _order(text)
        return observed == "$24.00", "Order total $24.00", f"Order total {observed}"
    if oracle == "cart.coupon_takes_ten_percent":
        observed = _order(text)
        return observed == "$30.60", "Order total $30.60", f"Order total {observed}"
    if oracle == "cart.persists_across_pages":
        names = [line[0] for line in read_cart(text).lines]
        kept = "Enamel Mug" in names
        return kept, "Enamel Mug still in cart", ", ".join(names) or "empty cart"
    raise KeyError(oracle)


Check = Callable[[_Run], Awaitable[tuple[bool, str, str]]]
_SEVERITY: dict[str, Severity] = {
    name: "medium" if name == "search.ignores_letter_case" else "high" for name in _SCRIPTS
}


async def run_oracle(oracle: str, gateway: Gateway) -> OracleVerdict:
    run = _Run(gateway)
    try:
        for control in _SCRIPTS[oracle]:
            await run.control(control)
        passed, expected, observed = judge(oracle, await run.text())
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


class OscarOracleSuite:
    """The Oscar shop's search and cart oracles in the shape the verifier expects."""

    def for_journey(self, journey: str) -> tuple[str, ...]:
        return tuple(sorted(name for name in _SCRIPTS if name.startswith(f"{journey}.")))

    def severity(self, oracle: str) -> Severity:
        return _SEVERITY[oracle]

    async def run(self, oracle: str, gateway: Gateway) -> OracleVerdict:
        return await run_oracle(oracle, gateway)


OSCAR_ORACLES = OscarOracleSuite()
