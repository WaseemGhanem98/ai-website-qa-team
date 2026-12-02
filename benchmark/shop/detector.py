"""Deterministic baseline detector for the shop journeys. No model, no cost.

It explores each journey with the named controls and applies generic QA checks that any
tester would use: server errors, negative amounts, arithmetic that does not add up, searches
that say nothing, items that vanish, removed items that stay, and auth outcomes that
contradict the credentials it chose. It must never import the oracles, the defect catalog,
the shop app or the manifest (a test enforces this).

It is a baseline for comparison and an offline demo path, not the AI harness.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from benchmark.shop.controls import SHOP_CONTROLS, Control
from src.browser.gateway import Gateway, Scope
from src.browser.tools import GatewayTools
from src.control_plane.models import Finding, Job, Journey, Result

SECRETS = {"qa_password": "demo-password"}  # synthetic fixture credential

# Exploration order per journey. Plain QA sequences, written from the page structure.
SCRIPTS: dict[str, tuple[str, ...]] = {
    "login": (
        "open_login",
        "enter_username",
        "enter_wrong_password",
        "submit_login",
        "open_login",
        "enter_username",
        "enter_password",
        "submit_login",
        "open_account",
        "log_out",
        "open_account",
    ),
    "search": (
        "open_search",
        "search_ceramic",
        "search_mug",
        "search_mug_capitals",
        "search_tee",
        "search_blank",
        "search_unmatched",
    ),
    "cart": (
        "find_ceramic_mug",
        "add_ceramic_mug",
        "set_mug_quantity_two",
        "find_notebook",
        "add_notebook",
        "open_home",
        "open_cart",
        "remove_notebook",
        "set_mug_quantity_negative",
        "find_lamp",
        "add_desk_lamp",
        "apply_discount",
    ),
}

_MONEY = r"(-?)\$(\d+)\.(\d\d)"
_ROW = re.compile(
    r'row "(?P<name>[^"$]+?) \$(?P<price>\d+\.\d\d) Quantity for [^"]+? (?P<qty>-?\d+) Update'
)
_COUNT = re.compile(r"(\d+) results? for")
_PRODUCT = re.compile(r'button "Add ([^"]+)"')
# Query each search control sends, so results can be compared with names seen earlier.
_QUERIES = {
    "search_ceramic": "Ceramic",
    "search_mug": "mug",
    "search_mug_capitals": "MUG",
    "search_tee": "Tee",
    "search_unmatched": "zzqx",
}


def _cents(match: re.Match[str]) -> int:
    sign, dollars, cents = match.groups()
    return (-1 if sign else 1) * (int(dollars) * 100 + int(cents))


def _amount(label: str, text: str) -> int | None:
    match = re.search(rf"{label}: {_MONEY}", text)
    return _cents(match) if match else None


@dataclass
class _State:
    previous: str | None = None
    items: int | None = None
    counts: dict[str, int] = field(default_factory=dict)
    products: set[str] = field(default_factory=set)
    password: str | None = None
    logged_out: bool = False


def _checks(control: str, text: str, state: _State) -> list[tuple[str, str, str]]:
    """Return (check_id, title, claim) tuples for anything a generic tester would flag."""
    found: list[tuple[str, str, str]] = []
    if "Internal Server Error" in text:
        found.append(("server_error", "Server error page", f"{control} produced a server error."))
    # A discount line is legitimately negative; any other negative amount is suspicious.
    if re.search(r"-\$\d", re.sub(r"Discount: -\$\d+\.\d\d", "", text)):
        found.append(
            (
                "negative_amount",
                "Negative amount shown",
                f"After {control}, a price or total is negative.",
            )
        )
    rows = list(_ROW.finditer(text))
    subtotal = _amount("Subtotal", text)
    if rows and subtotal is not None:
        computed = sum(round(float(r["price"]) * 100) * int(r["qty"]) for r in rows)
        if computed != subtotal:
            found.append(
                (
                    "subtotal_mismatch",
                    "Subtotal does not match line items",
                    f"Line items add up to {computed / 100:.2f} but the subtotal shows {subtotal / 100:.2f}.",
                )
            )
    total, discount = _amount("Total", text), _amount("Discount", text)
    if subtotal is not None and total is not None and subtotal + (discount or 0) != total:
        found.append(
            (
                "total_mismatch",
                "Total does not follow from subtotal and discount",
                "Total differs from subtotal minus discount.",
            )
        )
    items = re.search(r"Items: (-?\d+)", text)
    if items:
        count = int(items.group(1))
        if (
            state.items is not None
            and count < state.items
            and not control.startswith(("remove_", "set_mug_quantity", "log_out"))
        ):
            found.append(
                (
                    "items_vanished",
                    "Cart lost items",
                    f"Item count fell from {state.items} to {count} after {control}.",
                )
            )
        state.items = count
    if control.startswith("search_") and control != "search_blank":
        match = _COUNT.search(text)
        if match:
            state.counts[control] = int(match.group(1))
        elif "No products found" not in text:
            found.append(
                (
                    "search_silent",
                    "Search shows neither results nor a message",
                    f"{control} returned no results and no explanation.",
                )
            )
        else:
            state.counts[control] = 0
        query = _QUERIES.get(control, "")
        known = [name for name in state.products if query and query.lower() in name.lower()]
        if known and state.counts.get(control, 0) == 0:
            found.append(
                (
                    "search_case",
                    "Search misses a product the site already listed",
                    f"Searching {query!r} found nothing, though {known[0]!r} was listed earlier.",
                )
            )
        state.products.update(_PRODUCT.findall(text))
        if control == "search_mug_capitals" and state.counts.get("search_mug") != state.counts.get(
            control
        ):
            found.append(
                (
                    "search_case",
                    "Search results depend on letter case",
                    "Searching MUG and mug returned different result counts.",
                )
            )
    if (
        control == "search_blank"
        and "Internal Server Error" not in text
        and "Enter a search term" not in text
        and not _COUNT.search(text)
    ):
        found.append(
            (
                "search_silent",
                "Empty search gives no guidance",
                "An empty search shows no prompt or message.",
            )
        )
    if control.startswith("remove_"):
        removed = control.removeprefix("remove_").replace("_", " ").title()
        if f'cell "{removed}"' in text:
            found.append(
                (
                    "remove_ineffective",
                    "Removed item is still in the cart",
                    f"{removed} is still listed after removing it.",
                )
            )
    if control in {"enter_password", "enter_wrong_password"}:
        state.password = control
    if control == "submit_login":
        if state.password == "enter_wrong_password" and "Signed in" in text:
            found.append(
                (
                    "wrong_password_accepted",
                    "Wrong password signs the user in",
                    "Login succeeded with a deliberately wrong password.",
                )
            )
        if state.password == "enter_password" and "Invalid username or password" in text:
            found.append(
                (
                    "valid_login_rejected",
                    "Valid credentials are rejected",
                    "Login failed with the synthetic account's correct password.",
                )
            )
    if control == "log_out":
        state.logged_out = True
    if control == "open_account" and state.logged_out and "Signed in" in text:
        found.append(
            (
                "session_survives_logout",
                "Session survives logout",
                "The account page still shows a signed-in user after logging out.",
            )
        )
    state.previous = control
    return found


Checks = Callable[[str, str, Any], list[tuple[str, str, str]]]


@dataclass(frozen=True)
class Site:
    """Everything the baseline detector knows about one target site, chosen by the operator."""

    controls: Mapping[str, Mapping[str, Control]]
    scripts: Mapping[str, tuple[str, ...]]
    checks: Checks
    new_state: Callable[[], Any]
    secrets: Mapping[str, str]
    scope: Callable[[str], Scope]


SHOP = Site(
    controls=SHOP_CONTROLS,
    scripts=SCRIPTS,
    checks=_checks,
    new_state=_State,
    secrets=SECRETS,
    scope=lambda origin: Scope(origin=origin),
)


class BaselineDetector:
    name = "baseline-detector"

    def __init__(self, origin: str, artifacts: Path, site: Site = SHOP):
        self.origin = origin.rstrip("/")
        self.artifacts = artifacts
        self.site = site
        self.states: dict[str, str] = {}

    async def status(self, job_id: str) -> str:
        return self.states.get(job_id, "unknown")

    async def cancel(self, job_id: str) -> None:
        self.states[job_id] = "cancelled"

    async def resume(self, job_id: str) -> None:
        self.states[job_id] = "ready_to_restart"

    async def start(self, task: Job) -> Result:
        if task.request.target_url != self.origin:
            raise ValueError("target_out_of_scope")
        journey: Journey = task.request.journey
        if journey not in self.site.scripts:
            raise ValueError("journey_not_supported")
        self.states[task.id] = "running"
        root = self.artifacts.resolve()
        findings: list[Finding] = []
        seen: set[str] = set()
        screenshots: list[str] = []
        state = self.site.new_state()
        async with Gateway(
            self.site.scope(self.origin),
            job_id=task.id,
            attempt=task.attempt,
            artifacts=root,
            secrets=self.site.secrets,
        ) as gateway:
            tools = GatewayTools(gateway, self.site.controls[journey])
            for control in self.site.scripts[journey]:
                observation = await tools.activate(control)
                reference = observation["evidence_ref"]
                if reference is None:
                    continue  # blocked or failed control: not evidence of a product bug
                screenshots.append(str(root / reference.split("#", 1)[0]))
                for check, title, claim in self.site.checks(
                    control, observation["text"] or "", state
                ):
                    if check in seen:
                        continue
                    seen.add(check)
                    findings.append(
                        Finding(
                            finding_id=f"f{len(findings) + 1}",
                            journey=journey,
                            title=title,
                            claim=claim,
                            evidence_ref=reference,
                        )
                    )
        self.states[task.id] = "completed"
        log = str(root / task.id / str(task.attempt) / "actions.jsonl")
        return Result(
            journey=journey,
            outcome="bug_candidate" if findings else "passed",
            expected="No generic QA check fails",
            observed="; ".join(f.title for f in findings) or "No generic QA check failed",
            reproduction_steps=list(self.site.scripts[journey]),
            severity="high" if findings else "none",
            artifacts=[*screenshots[-5:], log],
            findings=findings,
        )


def baseline_factory(origin: str, artifacts: str) -> BaselineDetector:
    return BaselineDetector(origin, Path(artifacts))
