"""Public assertions for every journey (Round 3, E1).

Each seeded defect has one public property. A probe reads only the page the replay ended on and
the replayed actions that got there. It credits a property only when its own defect is the sole
explanation; anything else is inconclusive. Real-browser cases run the claim on the seeded shop,
the clean shop and a shop with every other defect of the same journey.
"""

from pathlib import Path

import pytest

from benchmark.shop.assertions import SHOP_ASSERTIONS
from benchmark.shop.defects import DEFECTS
from src.browser.gateway import ActionRequest, Gateway, Locator, Scope
from src.verification.models import Assertion, Candidate, Journey
from src.verification.verifier import VerdictSigner
from tests.verification.test_replay_assertion import assertion_verifier
from tests.verification.test_verifier import JOB, PASSWORD, shop


def nav(path: str) -> ActionRequest:
    return ActionRequest(kind="navigate", path=path)


def click(name: str, role: str = "button") -> ActionRequest:
    return ActionRequest(kind="click", locator=Locator(role=role, name=name))


def fill(label: str, value: str | None = None, secret: str | None = None) -> ActionRequest:
    return ActionRequest(kind="fill", locator=Locator(label=label), value=value, secret_ref=secret)


def add(name: str) -> list[ActionRequest]:
    return [nav(f"/search?q={name.split()[0]}"), click(f"Add {name}")]


LOGIN = [nav("/login"), fill("Username", "qa-user")]
VALID = [*LOGIN, fill("Password", secret="qa_password"), click("Log in")]
WRONG = [*LOGIN, fill("Password", "not-the-password"), click("Log in")]

# property -> (journey, operands, steps, the defect that breaks it)
CASES: dict[str, tuple[Journey, dict[str, object], list[ActionRequest], str]] = {
    "login.valid_password_signs_in": ("login", {}, VALID, "login.valid_rejected"),
    "login.wrong_password_rejected": ("login", {}, WRONG, "login.wrong_password_accepted"),
    "login.logout_ends_session": (
        "login",
        {},
        [*VALID, click("Log out"), nav("/account")],
        "login.logout_keeps_session",
    ),
    "search.ignores_letter_case": ("search", {}, [nav("/search?q=MUG")], "search.case_sensitive"),
    "search.lists_every_match": (
        "search",
        {},
        [nav("/search?q=Mug")],
        "search.drops_last_result",
    ),
    "search.empty_query_prompts": (
        "search",
        {},
        [nav("/search?q=")],
        "search.empty_query_error",
    ),
    "search.no_results_message": (
        "search",
        {},
        [nav("/search?q=zzz")],
        "search.no_results_message_missing",
    ),
    "cart.remove_removes_selected": (
        "cart",
        {"item": "Ceramic Mug"},
        [*add("Ceramic Mug"), *add("Travel Mug"), click("Remove Ceramic Mug")],
        "cart.remove_wrong_item",
    ),
    "cart.rejects_non_positive_quantity": (
        "cart",
        {"item": "Ceramic Mug"},
        [*add("Ceramic Mug"), fill("Quantity for Ceramic Mug", "0"), click("Update Ceramic Mug")],
        "cart.negative_quantity_accepted",
    ),
    "cart.keeps_items_across_pages": (
        "cart",
        {},
        [*add("Ceramic Mug"), nav("/"), nav("/cart")],
        "cart.not_persisted",
    ),
    "cart.discount_applied_once": (
        "cart",
        {},
        [*add("Ceramic Mug"), fill("Discount code", "SAVE10"), click("Apply code")],
        "cart.discount_applied_twice",
    ),
}


async def run_claim(
    site: str, root: Path, journey: Journey, steps: list[ActionRequest], assertion: Assertion
) -> Candidate:
    """A scripted stand-in for a detector: perform the steps, then commit to one assertion."""
    async with Gateway(
        Scope(origin=site),
        job_id=JOB,
        attempt=1,
        artifacts=root / "detector",
        secrets={"qa_password": PASSWORD},
    ) as browser:
        for step in steps:
            assert (await browser.perform(step)).outcome == "ok", step
        shot = await browser.perform(ActionRequest(kind="screenshot", label="claim"))
    assert shot.evidence is not None
    return Candidate(
        job_id=JOB,
        attempt=1,
        finding_id="f1",
        journey=journey,
        title=f"Claim on {assertion.property}",
        action_ids=tuple(range(1, len(steps) + 2)),
        evidence=(shot.evidence,),
        assertion=assertion,
    )


def assertion_for(prop: str) -> Assertion:
    return Assertion.model_validate({"property": prop, **CASES[prop][1]})


@pytest.fixture
def signer() -> VerdictSigner:
    return VerdictSigner.generate()


def test_every_seeded_defect_has_exactly_one_public_property():
    oracles = sorted(SHOP_ASSERTIONS.oracle_for(prop) for prop in SHOP_ASSERTIONS.properties())
    assert oracles == sorted(d.oracle for d in DEFECTS.values())
    assert set(CASES) | {"cart.line_quantity_total"} == set(SHOP_ASSERTIONS.properties())


@pytest.mark.parametrize("prop", sorted(CASES))
async def test_property_is_reproduced_only_on_its_own_defect(tmp_path, signer, prop):
    journey, _, steps, defect = CASES[prop]
    with shop(defect) as (site, admin, _):
        candidate = await run_claim(site, tmp_path, journey, steps, assertion_for(prop))
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
    assert verdict.verdict == "reproduced", verdict
    assert verdict.oracle_id == DEFECTS[defect].oracle
    assert verdict.assertion == assertion_for(prop) and signer.valid(verdict)
    assert verdict.expected and verdict.observed and verdict.expected != verdict.observed


@pytest.mark.parametrize("prop", sorted(CASES))
async def test_property_holds_on_the_clean_shop(tmp_path, signer, prop):
    journey, _, steps, _ = CASES[prop]
    with shop() as (site, admin, _):
        candidate = await run_claim(site, tmp_path, journey, steps, assertion_for(prop))
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
    assert verdict.verdict == "not_reproduced", verdict


OTHERS = [
    (prop, other.id)
    for prop, (journey, _, _, own) in sorted(CASES.items())
    for other in DEFECTS.values()
    if other.journey == journey and other.id != own
]


@pytest.mark.parametrize(("prop", "other"), OTHERS)
async def test_property_is_never_credited_for_another_defect(tmp_path, signer, prop, other):
    # The claim is made on the clean shop, then replayed on a shop with one other defect of the
    # same journey. A defect that blocks the steps makes the replay diverge, which is no credit.
    journey, _, steps, _ = CASES[prop]
    with shop() as (clean, _, _):
        candidate = await run_claim(clean, tmp_path, journey, steps, assertion_for(prop))
    with shop(other) as (site, admin, _):
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
    assert verdict.verdict in {"not_reproduced", "inconclusive"}, verdict


@pytest.mark.parametrize("prop", ["search.ignores_letter_case", "search.lists_every_match"])
async def test_a_count_both_search_defects_explain_is_inconclusive(tmp_path, signer, prop):
    # "notebook" matches only "Notebook". Dropping the last result and matching case both
    # show zero results, so neither property may claim the missing row.
    with shop("search.drops_last_result") as (site, admin, _):
        candidate = await run_claim(
            site, tmp_path, "search", [nav("/search?q=notebook")], Assertion(property=prop)
        )
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
    assert verdict.verdict == "inconclusive" and verdict.reason == "ambiguous_state", verdict


async def test_the_discount_property_ignores_a_wrong_subtotal(tmp_path, signer):
    # The quantity defect breaks the subtotal, but 10% off that subtotal is still right.
    steps = [
        *add("Ceramic Mug"),
        fill("Quantity for Ceramic Mug", "2"),
        click("Update Ceramic Mug"),
        fill("Discount code", "SAVE10"),
        click("Apply code"),
    ]
    with shop("cart.total_ignores_quantity") as (site, admin, _):
        candidate = await run_claim(
            site, tmp_path, "cart", steps, Assertion(property="cart.discount_applied_once")
        )
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
    assert verdict.verdict == "not_reproduced", verdict


def press(key: str, locator: Locator | None = None) -> ActionRequest:
    return ActionRequest(kind="press", key=key, locator=locator)


def by_text(text: str, value: str | None = None) -> ActionRequest:
    """A click, or with a value a fill, on whatever element shows this text."""
    kind = "click" if value is None else "fill"
    return ActionRequest(kind=kind, locator=Locator(text=text), value=value)


# Claims made on the clean shop with steps a probe could misread: a repeated query value, an
# element found by its text or by its role alone, or keys that move focus or submit from
# elsewhere. The page is right, so none of them may earn credit (review of #122).
DODGES: dict[str, tuple[Journey, Assertion, list[ActionRequest]]] = {
    "the server searches the last of two query values": (
        "search",
        Assertion(property="search.lists_every_match"),
        [nav("/search?q=Mug&q=Ceramic")],
    ),
    "two query values, one of them in another letter case": (
        "search",
        Assertion(property="search.ignores_letter_case"),
        [nav("/search?q=L&q=Lamp")],
    ),
    "the search box is filled by its text": (
        "search",
        Assertion(property="search.lists_every_match"),
        [nav("/search?q=Mug"), by_text("Search products", "Ceramic"), click("Search")],
    ),
    "an item is removed by its text": (
        "cart",
        Assertion(property="cart.keeps_items_across_pages"),
        [*add("Ceramic Mug"), by_text("Remove Ceramic Mug"), nav("/"), nav("/cart")],
    ),
    "an item is removed with the keyboard": (
        "cart",
        Assertion(property="cart.keeps_items_across_pages"),
        [
            *add("Ceramic Mug"),
            fill("Quantity for Ceramic Mug", "1"),
            press("Tab"),
            press("Tab"),
            press("Enter"),
            ActionRequest(kind="observe"),
            nav("/"),
            nav("/cart"),
        ],
    ),
    "Enter on a link, not the login form": (
        "login",
        Assertion(property="login.wrong_password_rejected"),
        [
            *VALID,
            nav("/login"),
            fill("Username", "qa-user"),
            fill("Password", "not-the-password"),
            press("Enter", Locator(role="link", name="Account")),
            ActionRequest(kind="observe"),  # lets the page settle before the claim's screenshot
        ],
    ),
    "the username is filled again by its text": (
        "login",
        Assertion(property="login.valid_password_signs_in"),
        [*VALID[:-1], by_text("Username", "someone-else"), click("Log in")],
    ),
    "the search box is filled as the page's only textbox": (
        "search",
        Assertion(property="search.lists_every_match"),
        [
            nav("/search?q=Mug"),
            ActionRequest(kind="fill", locator=Locator(role="textbox"), value="Ceramic"),
            click("Search"),
        ],
    ),
    # Playwright trims and collapses whitespace before it matches a name or label exactly.
    "the password is filled again under a label with a trailing space": (
        "login",
        Assertion(property="login.valid_password_signs_in"),
        [*VALID[:-1], fill("Password ", "not-the-password"), click("Log in")],
    ),
    "a second login after logging out, by a button name with a trailing space": (
        "login",
        Assertion(property="login.logout_ends_session"),
        [*VALID, click("Log out"), *VALID[:-1], click("Log in "), nav("/account")],
    ),
    "an item added by a button name with a trailing space": (
        "cart",
        Assertion(property="cart.keeps_items_across_pages"),
        [nav("/search?q=Ceramic"), click("Add Ceramic Mug "), nav("/"), nav("/cart")],
    ),
    # The page shows typed values the server never received.
    "a quantity typed but never submitted": (
        "cart",
        Assertion(property="cart.line_quantity_total", item="Ceramic Mug", quantity=2),
        [*add("Ceramic Mug"), fill("Quantity for Ceramic Mug", "2")],
    ),
    "a total typed into the discount box": (
        "cart",
        Assertion(property="cart.line_quantity_total", item="Ceramic Mug", quantity=1),
        [*add("Ceramic Mug"), fill("Discount code", "Total: $99.00")],
    ),
}


@pytest.mark.parametrize("dodge", sorted(DODGES))
async def test_steps_a_probe_cannot_follow_earn_no_credit(tmp_path, signer, dodge):
    journey, assertion, steps = DODGES[dodge]
    with shop() as (site, admin, _):
        candidate = await run_claim(site, tmp_path, journey, steps, assertion)
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
    assert verdict.verdict == "inconclusive", verdict


async def test_enter_in_a_login_field_counts_as_logging_in(tmp_path, signer):
    steps = [*VALID[:-1], press("Enter", Locator(label="Password"))]
    prop = "login.valid_password_signs_in"
    with shop("login.valid_rejected") as (site, admin, _):
        candidate = await run_claim(site, tmp_path, "login", steps, Assertion(property=prop))
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
    assert verdict.verdict == "reproduced", verdict


# Probe rules that need no browser: the subject must match what the replay actually did.

ACCOUNT = '- main:\n  - heading "Account" [level=1]\n  - paragraph: Signed in as qa-user\n'
REJECTED = '- main:\n  - heading "Log in" [level=1]\n  - alert: Invalid username or password\n'


def probe(prop: str, text: str, actions: list[ActionRequest], **operands: object) -> str:
    check = SHOP_ASSERTIONS.probe(
        Assertion.model_validate({"property": prop, **operands}), text, actions
    )
    return check.status if check.status != "inconclusive" else str(check.reason)


@pytest.mark.parametrize(
    ("prop", "text", "actions", "expected"),
    [
        ("login.valid_password_signs_in", REJECTED, VALID, "fail"),
        ("login.valid_password_signs_in", ACCOUNT, VALID, "pass"),
        ("login.valid_password_signs_in", REJECTED, WRONG, "subject_mismatch"),
        ("login.valid_password_signs_in", REJECTED, [*VALID, nav("/login")], "subject_not_found"),
        ("login.wrong_password_rejected", ACCOUNT, WRONG, "fail"),
        ("login.wrong_password_rejected", ACCOUNT, VALID, "subject_mismatch"),
        (
            "login.wrong_password_rejected",
            ACCOUNT,
            [*LOGIN, fill("Password", PASSWORD), click("Log in")],
            "subject_mismatch",
        ),
        ("login.logout_ends_session", ACCOUNT, [*VALID, nav("/account")], "subject_not_found"),
        ("login.wrong_password_rejected", "- text: Something else\n", WRONG, "unexpected_page"),
    ],
)
def test_login_probes_use_the_replayed_submission(prop, text, actions, expected):
    assert probe(prop, text, actions) == expected


@pytest.mark.parametrize(
    ("prop", "operands", "expected"),
    [
        ("cart.discount_applied_once", {"item": "Ceramic Mug"}, "operands_mismatch"),
        ("cart.remove_removes_selected", {}, "operands_mismatch"),
        (
            "cart.remove_removes_selected",
            {"item": "Ceramic Mug", "quantity": 2},
            "operands_mismatch",
        ),
        ("cart.line_quantity_total", {"item": "Ceramic Mug"}, "operands_mismatch"),
        ("login.logout_ends_session", {"quantity": 1}, "operands_mismatch"),
    ],
)
def test_each_property_takes_exactly_its_operands(prop, operands, expected):
    assert probe(prop, "- text: anything\n", [nav("/cart")], **operands) == expected


MUG_RESULTS = (
    '- main:\n  - heading "Search" [level=1]\n  - status: 1 result for "Ceramic"\n'
    "  - list:\n    - listitem:\n      - text: Ceramic Mug $12.00\n"
)


@pytest.mark.parametrize(
    ("actions", "expected"),
    [
        ([nav("/search?q=Mug&q=Ceramic")], "unmodeled_action"),
        (
            [
                nav("/search?q=Mug"),
                ActionRequest(kind="select", locator=Locator(label="Sort"), value="Price"),
            ],
            "unmodeled_action",
        ),
        ([nav("/search?q=Mug"), by_text("Search")], "unmodeled_action"),
        ([nav("/search?q=Mug"), click("Search", role="checkbox")], "unmodeled_action"),
        (
            [nav("/search?q=Mug"), ActionRequest(kind="click", locator=Locator(role="button"))],
            "unmodeled_action",
        ),
        (
            [
                nav("/search?q=Mug"),
                ActionRequest(kind="click", locator=Locator(label="Search products")),
            ],
            "unmodeled_action",
        ),
        (
            [
                nav("/search?q=Mug"),
                ActionRequest(kind="fill", locator=Locator(test_id="q"), value="x"),
            ],
            "unmodeled_action",
        ),
        (
            [nav("/search?q=Mug"), press("Escape", Locator(label="Search products"))],
            "unmodeled_action",
        ),
        ([nav("/search?q=Mug"), press("Enter")], "unmodeled_action"),
        ([nav("/search?q=Mug"), click("Search\u00a0")], "unmodeled_action"),
        ([nav("/search?q=Mug"), click("Sea\u200brch")], "unmodeled_action"),
        (
            [nav("/search?q=x"), fill("Search  products", "Mug"), click("Search")],
            "unmodeled_action",
        ),
        (
            [nav("/search?q=Mug"), press("Enter", Locator(role="button", name="Search"))],
            "unmodeled_action",
        ),
        # The summary must name the very term the replay searched for.
        ([nav("/search?q=Mug")], "count_not_shown"),
        # Enter in the search box submits the search; Enter in another field doesn't.
        (
            [
                nav("/search?q=x"),
                fill("Search products", "Mug"),
                press("Enter", Locator(label="Search products")),
            ],
            "count_not_shown",
        ),
        (
            [
                nav("/search?q=x"),
                fill("Search products", "Mug"),
                press("Enter", Locator(label="Discount code")),
            ],
            "subject_not_found",
        ),
        # A click between the query and the submit may have changed the page and the box.
        (
            [nav("/search?q=Mug"), click("Search", role="link"), click("Search")],
            "subject_not_found",
        ),
    ],
)
def test_search_probes_follow_only_steps_they_can_model(actions, expected):
    assert probe("search.lists_every_match", MUG_RESULTS, actions) == expected


def test_enter_submits_the_login_form_only_from_its_own_fields():
    wrong = WRONG[:-1]
    assert (
        probe(
            "login.wrong_password_rejected",
            ACCOUNT,
            [*wrong, press("Enter", Locator(label="Password"))],
        )
        == "fail"
    )
    assert (
        probe(
            "login.wrong_password_rejected",
            ACCOUNT,
            [*wrong, press("Enter", Locator(role="textbox", name="Username"))],
        )
        == "fail"
    )
    assert (
        probe(
            "login.wrong_password_rejected",
            ACCOUNT,
            [*wrong, press("Enter", Locator(label="Discount code"))],
        )
        == "subject_not_found"
    )


@pytest.mark.parametrize("typed", [f"{PASSWORD}\n", f"{PASSWORD}\r", f"{PASSWORD}\t"])
def test_a_value_the_browser_would_change_is_unmodeled(typed):
    # A single-line field drops line breaks, so the server would get the right password.
    steps = [*LOGIN, fill("Password", typed), click("Log in")]
    assert probe("login.wrong_password_rejected", ACCOUNT, steps) == "unmodeled_action"


CART_PAGE = (
    '- main:\n  - heading "Cart" [level=1]\n  - status: "Subtotal: $12.00"\n'
    '  - status: "Total: $12.00"\n  - table:\n    - rowgroup:\n'
    '      - row "Ceramic Mug $12.00 Quantity for Ceramic Mug 1 Update Ceramic Mug Remove'
    ' Ceramic Mug":\n        - cell "Ceramic Mug"\n'
)


@pytest.mark.parametrize(
    ("page", "last", "expected"),
    [
        (CART_PAGE, nav("/cart"), "pass"),
        (CART_PAGE, click("Update Ceramic Mug"), "pass"),
        (CART_PAGE, fill("Quantity for Ceramic Mug", "1"), "subject_not_found"),
        (CART_PAGE, click("Log in"), "subject_not_found"),
        # Only the status lines count, and the first total wins.
        (
            CART_PAGE.replace(
                '  - status: "Subtotal', '  - textbox "Note": "Total: $9.00"\n  - status: "Subtotal'
            ),
            nav("/cart"),
            "pass",
        ),
        (CART_PAGE + '  - textbox "Discount code": "Total: $99.00"\n', nav("/cart"), "pass"),
        (
            CART_PAGE.replace('"Total: $12.00"', '"Total: $12.00"\n  - status: "Total: $9.00"'),
            nav("/cart"),
            "pass",
        ),
    ],
)
def test_the_total_is_read_from_a_freshly_loaded_cart(page, last, expected):
    steps = [*add("Ceramic Mug"), last]
    got = probe("cart.line_quantity_total", page, steps, item="Ceramic Mug", quantity=1)
    assert got == expected


def test_remove_probe_needs_the_remove_click_to_be_last():
    steps = [*add("Ceramic Mug"), click("Remove Ceramic Mug"), nav("/cart")]
    text = '- row "Ceramic Mug $12.00 Quantity for Ceramic Mug 1 Update Ceramic Mug Remove Ceramic Mug":'
    assert probe("cart.remove_removes_selected", text, steps, item="Ceramic Mug") == (
        "subject_not_found"
    )


def test_persistence_probe_does_not_credit_a_removed_item():
    steps = [*add("Ceramic Mug"), click("Remove Ceramic Mug"), nav("/"), nav("/cart")]
    assert probe("cart.keeps_items_across_pages", "- paragraph: Your cart is empty\n", steps) == (
        "subject_mismatch"
    )
