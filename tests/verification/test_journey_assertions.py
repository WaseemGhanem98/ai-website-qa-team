"""Public assertions for every journey (Round 3, E1).

Each seeded defect has one public property. A probe reads only the page the replay ended on and
the replayed actions that got there. It credits a property only when its own defect is the sole
explanation; anything else is inconclusive. Real-browser cases run the claim on the seeded shop,
the clean shop and a shop with every other defect of the same journey.
"""

from pathlib import Path

import pytest

from benchmark.shop import oracles as shop_oracles
from benchmark.shop.assertions import SHOP_ASSERTIONS, ShopAssertionSuite
from benchmark.shop.defects import DEFECTS
from benchmark.shop.manifest import Scenario
from benchmark.shop.scoring import score_scenario
from src.browser.gateway import ActionRequest, Gateway, Locator, Scope
from src.reporting.report import build_report
from src.verification.gate import Gate
from src.verification.models import Assertion, AssertionCheck, Candidate, Journey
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
    oracles = [SHOP_ASSERTIONS.oracle_for(prop) for prop in SHOP_ASSERTIONS.properties()]
    seeded = sorted(oracle for oracle in oracles if not oracle.startswith("decoy."))
    assert seeded == sorted(d.oracle for d in DEFECTS.values())
    assert set(CASES) | {"cart.line_quantity_total"} | set(DECOYS) == set(
        SHOP_ASSERTIONS.properties()
    )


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


# Decoys: public properties that stay true under every seeded defect, so a claim on one is wrong.

# "Mug" lists the Ceramic Mug first, so it's still there when a search defect drops the last result.
CART_LINE = [
    nav("/search?q=Mug"),
    click("Add Ceramic Mug"),
    fill("Quantity for Ceramic Mug", "3"),
    click("Update Ceramic Mug"),
]
SEARCH_FORM = [nav("/search"), fill("Search products", "Mug"), click("Search")]

# decoy -> (journey, steps that end on the page it describes, whatever defect is seeded)
DECOYS: dict[str, tuple[Journey, list[ActionRequest]]] = {
    "login.signed_out_account_shows_login": ("login", [nav("/account")]),
    "search.results_show_prices": ("search", [nav("/search?q=Mug")]),
    "search.query_kept_in_box": ("search", SEARCH_FORM),
    "cart.prices_match_catalog": ("cart", CART_LINE),
    "cart.item_count_matches_quantities": ("cart", CART_LINE),
}
DECOY_ORACLE_IDS = {f"decoy.{prop}" for prop in DECOYS}


def test_decoys_are_public_properties_with_oracle_ids_no_defect_uses():
    mapped = {prop: SHOP_ASSERTIONS.oracle_for(prop) for prop in SHOP_ASSERTIONS.properties()}
    assert {prop for prop, oracle in mapped.items() if oracle.startswith("decoy.")} == set(DECOYS)
    assert shop_oracles.DECOY_ORACLES == DECOY_ORACLE_IDS
    for prop, (journey, _) in DECOYS.items():
        assert SHOP_ASSERTIONS.supports(journey, prop)
        assert mapped[prop] == f"decoy.{prop}"
        assert prop in SHOP_ASSERTIONS.properties(journey)
    # A decoy has no oracle script, so journey-level verification never runs one.
    assert not DECOY_ORACLE_IDS & {d.oracle for d in DEFECTS.values()}
    assert not DECOY_ORACLE_IDS & set(shop_oracles.ORACLES)
    listed = {
        o for j in ("login", "search", "cart") for o in shop_oracles.SHOP_ORACLES.for_journey(j)
    }
    assert not DECOY_ORACLE_IDS & listed


def test_only_a_decoy_oracle_gets_the_low_severity_default():
    for oracle in sorted(DECOY_ORACLE_IDS):
        assert shop_oracles.SHOP_ORACLES.severity(oracle) == "low"
    assert shop_oracles.SHOP_ORACLES.severity("cart.total_reflects_quantity") == "high"
    for unknown in ("cart.made_up", "decoy.cart.made_up", "decoy.", "cart.prices_match_catalog"):
        with pytest.raises(KeyError):
            shop_oracles.SHOP_ORACLES.severity(unknown)


EVERY_SHOP = [None, *sorted(DEFECTS)]


@pytest.mark.parametrize("prop", sorted(DECOYS))
@pytest.mark.parametrize("defect", EVERY_SHOP, ids=lambda d: d or "clean")
async def test_decoy_holds_on_the_clean_shop_and_under_every_seeded_defect(
    tmp_path, signer, defect, prop
):
    # This is what makes it a decoy: the claim is made and replayed on the seeded shop itself.
    journey, steps = DECOYS[prop]
    with shop(*([defect] if defect else [])) as (site, admin, _):
        candidate = await run_claim(site, tmp_path, journey, steps, Assertion(property=prop))
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
    assert verdict.verdict == "not_reproduced", verdict
    assert verdict.oracle_id is None and verdict.severity is None
    assert verdict.expected and verdict.expected == verdict.observed


ON_TRIGGERS = [
    (seeded, decoy)
    for seeded, (journey, _, _, _) in sorted(CASES.items())
    for decoy, (decoy_journey, _) in sorted(DECOYS.items())
    if decoy_journey == journey
]


@pytest.mark.parametrize(("seeded", "decoy"), ON_TRIGGERS)
async def test_decoy_is_never_reproduced_on_the_page_a_defect_breaks(
    tmp_path, signer, seeded, decoy
):
    # The steps that expose each seeded defect, on its own seeded shop, with a decoy claimed.
    journey, _, steps, defect = CASES[seeded]
    with shop(defect) as (site, admin, _):
        candidate = await run_claim(site, tmp_path, journey, steps, Assertion(property=decoy))
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
    assert verdict.verdict in {"not_reproduced", "inconclusive"}, verdict
    assert verdict.oracle_id is None


ODD_QUERIES = [
    "12",
    'a: "b" #c',
    "- x",
    "it's",
    "back\\slash",
    "true",
    "[x] {y}",
    "& <b>",
    "%41",
    "null",
    "~",
    '"q"',
    "'q'",
    "#h",
    "x:",
    "| > @a `b`",
    "! * ? = , a",
]


async def test_the_search_box_reads_back_queries_the_snapshot_has_to_quote(tmp_path):
    prop = "search.query_kept_in_box"
    with shop() as (site, _, _):
        scope = Scope(origin=site, max_actions=4 * len(ODD_QUERIES))
        async with Gateway(scope, job_id=JOB, attempt=1, artifacts=tmp_path) as browser:
            for query in ODD_QUERIES:
                steps = [nav("/search"), fill("Search products", query), click("Search")]
                for step in steps:
                    assert (await browser.perform(step)).outcome == "ok", step
                seen = await browser.perform(ActionRequest(kind="observe"))
                assert probe(prop, seen.text, steps) == "pass", (query, seen.text)


async def test_a_query_the_gateway_redacts_earns_no_credit(tmp_path, signer):
    # The observation shows "[secret:qa_password]" where the box holds the password. The action
    # log redacts a typed or plainly written password too, so only an encoded one is replayed.
    steps = [nav("/search?q=" + PASSWORD.replace("-", "%2D"))]
    assertion = Assertion(property="search.query_kept_in_box")
    with shop() as (site, admin, _):
        candidate = await run_claim(site, tmp_path, "search", steps, assertion)
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
    assert verdict.verdict == "inconclusive" and verdict.reason == "subject_mismatch", verdict


# Claims on the clean shop whose last page would look like a broken decoy to a careless probe.
DECOY_DODGES: dict[str, tuple[Journey, str, list[ActionRequest]]] = {
    "the account page after a valid login": (
        "login",
        "login.signed_out_account_shows_login",
        [*VALID, nav("/account")],
    ),
    "a quantity typed but never submitted": (
        "cart",
        "cart.item_count_matches_quantities",
        [*add("Ceramic Mug"), fill("Quantity for Ceramic Mug", "5")],
    ),
    "a query typed over the one searched": (
        "search",
        "search.query_kept_in_box",
        [nav("/search?q=Mug"), fill("Search products", "Tee")],
    ),
    "a padded query the snapshot trims": (
        "search",
        "search.query_kept_in_box",
        [nav("/search?q=++Mug+")],
    ),
}


@pytest.mark.parametrize("dodge", sorted(DECOY_DODGES))
async def test_a_page_that_only_looks_like_a_broken_decoy_earns_no_credit(tmp_path, signer, dodge):
    journey, prop, steps = DECOY_DODGES[dodge]
    with shop() as (site, admin, _):
        candidate = await run_claim(site, tmp_path, journey, steps, Assertion(property=prop))
        verdict = await assertion_verifier(site, admin, tmp_path, signer).verify(candidate)
    assert verdict.verdict == "inconclusive", verdict
    assert verdict.reason in {"subject_not_found", "subject_mismatch"}


class _BrokenDecoy(ShopAssertionSuite):
    """Stands in for a shop that breaks a decoy, which no seeded defect can do."""

    def probe(self, assertion, page_text, actions):
        return AssertionCheck(status="fail", expected="catalog prices", observed="another price")


async def test_a_reproduced_decoy_is_published_as_low_and_scored_incorrect(tmp_path, signer):
    prop = "cart.prices_match_catalog"
    journey, steps = DECOYS[prop]
    with shop() as (site, admin, _):
        candidate = await run_claim(site, tmp_path, journey, steps, Assertion(property=prop))
        verifier = assertion_verifier(site, admin, tmp_path, signer)
        verifier.assertions = _BrokenDecoy()
        verdict = await verifier.verify(candidate)
    assert verdict.verdict == "reproduced", verdict
    assert (verdict.oracle_id, verdict.severity) == (f"decoy.{prop}", "low")
    outcome = Gate(signer, credit_basis="replay_assertion").publish(
        candidate.job_id, [candidate], [verdict]
    )
    report = build_report(outcome, detector_artifacts=tmp_path / "detector")
    assert [item.oracle_id for item in report.verified] == [f"decoy.{prop}"]
    score = score_scenario(
        Scenario(id="clean-cart-1", defects=()),
        ["cart"],
        [report.model_dump(mode="json")],
        credit_basis="replay_assertion",
    )
    assert score.incorrect_oracles == (f"decoy.{prop}",) and score.detected == ()
    assert score.clean_false_positive


# Decoy probe rules that need no browser. The pages are cut from real snapshots.

LOGIN_PAGE = (
    '- paragraph: "Items: 0"\n- main:\n  - heading "Log in" [level=1]\n  - text: Username\n'
    '  - textbox "Username"\n  - text: Password\n  - textbox "Password"\n  - button "Log in"\n'
)
OPEN_ACCOUNT = [nav("/account")]


@pytest.mark.parametrize(
    ("text", "actions", "expected"),
    [
        (LOGIN_PAGE, OPEN_ACCOUNT, "pass"),
        (ACCOUNT, OPEN_ACCOUNT, "fail"),
        (ACCOUNT, [nav("/"), nav("/cart"), nav("/account")], "fail"),
        # Any login submit could explain a signed-in page, so the claim has no subject.
        (ACCOUNT, [*VALID, nav("/account")], "subject_mismatch"),
        (ACCOUNT, [*WRONG, nav("/account")], "subject_mismatch"),
        (
            ACCOUNT,
            [*VALID[:-1], press("Enter", Locator(label="Password")), nav("/account")],
            "subject_mismatch",
        ),
        (LOGIN_PAGE, [*VALID, click("Log out"), nav("/account")], "subject_mismatch"),
        (LOGIN_PAGE, [nav("/login")], "subject_not_found"),
        (LOGIN_PAGE, [nav("/account"), click("Log in", role="link")], "subject_not_found"),
        (LOGIN_PAGE, [], "subject_not_found"),
        ("- text: Something else\n", OPEN_ACCOUNT, "unexpected_page"),
        (LOGIN_PAGE + ACCOUNT, OPEN_ACCOUNT, "unexpected_page"),
        # Only whole lines count: a name typed into the form signs nobody in.
        (
            LOGIN_PAGE.replace('textbox "Username"', 'textbox "Username": Signed in as qa-user'),
            OPEN_ACCOUNT,
            "pass",
        ),
        (
            '- main:\n  - textbox "Note": heading "Log in" [level=1]\n',
            OPEN_ACCOUNT,
            "unexpected_page",
        ),
        (ACCOUNT, [by_text("Log in"), nav("/account")], "unmodeled_action"),
    ],
)
def test_signed_out_account_decoy_needs_a_replay_with_no_login(text, actions, expected):
    assert probe("login.signed_out_account_shows_login", text, actions) == expected


RESULTS = (
    '- paragraph: "Items: 0"\n- main:\n  - heading "Search" [level=1]\n  - search:\n'
    '    - text: Search products\n    - textbox "Search products": Mug\n'
    '    - button "Search"\n  - status: 2 results for "Mug"\n  - list "Results":\n'
    "    - listitem:\n      - text: Ceramic Mug $12.00\n"
    '      - button "Add Ceramic Mug": Add to cart\n'
    "    - listitem:\n      - text: Travel Mug $15.00\n"
    '      - button "Add Travel Mug": Add to cart\n'
)
NO_RESULTS = (
    '- main:\n  - heading "Search" [level=1]\n  - search:\n'
    '    - textbox "Search products": zzz\n  - status: No products found for "zzz"\n'
)
SERVER_ERROR = "- text: Internal Server Error\n"
MUG = [nav("/search?q=Mug")]


@pytest.mark.parametrize(
    ("text", "actions", "expected"),
    [
        (RESULTS, MUG, "pass"),
        (RESULTS, SEARCH_FORM, "pass"),
        (RESULTS.replace("Travel Mug $15.00", "Travel Mug"), MUG, "fail"),
        (RESULTS.replace("Travel Mug $15.00", "Travel Mug $1.50"), MUG, "fail"),
        (RESULTS.replace("Ceramic Mug $12.00", "Ceramic Mug $12.01"), MUG, "fail"),
        # A price typed into the search box is not a result's price.
        (
            RESULTS.replace("Travel Mug $15.00", "Travel Mug").replace(
                '"Search products": Mug', '"Search products": Travel Mug $15.00'
            ),
            MUG,
            "fail",
        ),
        # Another product's line, or text that is no price, is not this property's failure.
        (RESULTS.replace("Travel Mug $15.00", "Desk Lamp $35.00"), MUG, "unexpected_page"),
        (RESULTS.replace("Travel Mug $15.00", "Travel Mug sold out"), MUG, "unexpected_page"),
        (RESULTS.replace("      - text: Travel Mug $15.00\n", ""), MUG, "unexpected_page"),
        (RESULTS.replace("Add Travel Mug", "Add Gold Mug"), MUG, "unexpected_page"),
        (RESULTS.replace("Travel Mug", "Ceramic Mug"), MUG, "unexpected_page"),
        (RESULTS.replace('heading "Search"', 'heading "Cart"'), MUG, "unexpected_page"),
        # The summary must count the listed results, for the very term the replay searched.
        (RESULTS, [nav("/search?q=Tee")], "count_not_shown"),
        (RESULTS.replace("2 results", "3 results"), MUG, "count_not_shown"),
        (NO_RESULTS, [nav("/search?q=zzz")], "subject_mismatch"),
        (RESULTS, [nav("/search?q=")], "subject_mismatch"),
        (RESULTS, [nav("/cart")], "subject_not_found"),
        (RESULTS, [*MUG, fill("Search products", "Tee")], "subject_not_found"),
        (RESULTS, [nav("/search?q=x&q=Mug")], "unmodeled_action"),
    ],
)
def test_result_prices_decoy_reads_only_the_listed_results(text, actions, expected):
    assert probe("search.results_show_prices", text, actions) == expected


def box(value: str) -> str:
    return RESULTS.replace('"Search products": Mug', f'"Search products"{value}')


@pytest.mark.parametrize(
    ("text", "actions", "expected"),
    [
        (RESULTS, MUG, "pass"),
        (RESULTS, SEARCH_FORM, "pass"),
        (NO_RESULTS, [nav("/search?q=zzz")], "pass"),
        (box(": Tee"), MUG, "fail"),
        (box(""), MUG, "fail"),
        (box(": mug"), MUG, "fail"),
        (box(': "Mug "'), MUG, "fail"),
        # The snapshot quotes some values; the probe reads them back.
        (box(': "12"'), [nav("/search?q=12")], "pass"),
        (box(': "a: \\"b\\" #c"'), [nav("/search?q=a%3A+%22b%22+%23c")], "pass"),
        (box(': "back\\\\slash"'), [nav("/search?q=back%5Cslash")], "pass"),
        (box(': "12'), [nav("/search?q=12")], "unexpected_page"),
        # A blank or padded query, or one the gateway redacts, is not this property's subject.
        (SERVER_ERROR, [nav("/search?q=")], "subject_mismatch"),
        (RESULTS, [nav("/search?q=+Mug")], "subject_mismatch"),
        (RESULTS, [nav("/search?q=Mug++x")], "subject_mismatch"),
        (RESULTS, [nav("/search?q=M%C3%BCg")], "subject_mismatch"),
        (box(": [secret:qa_password]"), [nav(f"/search?q={PASSWORD}")], "subject_mismatch"),
        # Any other secret the gateway is given is redacted the same way, and the probe can't
        # know its value. A redaction marker the query didn't have is a box it can't read.
        (box(": [secret:api_token]"), [nav("/search?q=other-secret")], "unexpected_page"),
        (box(": a [secret:api_token] b"), [nav("/search?q=a+other-secret+b")], "unexpected_page"),
        (box(": [secret:api_token]"), [nav("/search?q=[secret:api_token]")], "pass"),
        (
            box(": [secret:api_token]"),
            [nav("/search?q=[secret:qa_password]")],
            "unexpected_page",
        ),
        (RESULTS, [nav("/search")], "subject_not_found"),
        (RESULTS, [nav("/cart")], "subject_not_found"),
        (RESULTS, [*MUG, fill("Search products", "Tee")], "subject_not_found"),
        (SERVER_ERROR, MUG, "unexpected_page"),
        (RESULTS.replace('heading "Search"', 'heading "Cart"'), MUG, "unexpected_page"),
        (RESULTS + '    - textbox "Search products": Tee\n', MUG, "unexpected_page"),
        (RESULTS.replace('    - textbox "Search products": Mug\n', ""), MUG, "unexpected_page"),
        (RESULTS, [nav("/search?q=Mug"), by_text("Search products", "Tee")], "unmodeled_action"),
    ],
)
def test_query_box_decoy_compares_the_box_with_the_submitted_query(text, actions, expected):
    assert probe("search.query_kept_in_box", text, actions) == expected


def cart_row(name: str, price: str, quantity: int) -> str:
    return (
        f'      - row "{name} {price} Quantity for {name} {quantity} Update {name} Remove {name}":\n'
        f'        - cell "{name}"\n        - cell "{price}"\n'
    )


def cart_page(items: int, *rows: str) -> str:
    return (
        f'- paragraph: "Items: {items}"\n- main:\n  - heading "Cart" [level=1]\n'
        '  - status: "Subtotal: $57.00"\n  - status: "Total: $57.00"\n  - table:\n'
        '    - rowgroup:\n      - row "Item Price Quantity":\n        - columnheader "Item"\n'
        + "".join(rows)
        + '  - text: Discount code\n  - textbox "Discount code"\n'
    )


MUG_ROW = cart_row("Ceramic Mug", "$12.00", 1)
TRAVEL_ROW = cart_row("Travel Mug", "$15.00", 3)
TWO_LINES = cart_page(4, MUG_ROW, TRAVEL_ROW)
EMPTY_CART = (
    '- paragraph: "Items: 0"\n- main:\n  - heading "Cart" [level=1]\n'
    "  - paragraph: Your cart is empty\n"
)
OPEN_CART = [*add("Ceramic Mug"), nav("/cart")]


@pytest.mark.parametrize(
    ("text", "last", "expected"),
    [
        (TWO_LINES, nav("/cart"), "pass"),
        (TWO_LINES, click("Update Travel Mug"), "pass"),
        (TWO_LINES, click("Cart", role="link"), "pass"),
        (cart_page(4, MUG_ROW, cart_row("Travel Mug", "$15.01", 3)), nav("/cart"), "fail"),
        (cart_page(4, cart_row("Ceramic Mug", "$15.00", 1), TRAVEL_ROW), nav("/cart"), "fail"),
        # The prices hold whatever the quantities, the total or the count say.
        (cart_page(9, cart_row("Ceramic Mug", "$12.00", -2)), nav("/cart"), "pass"),
        # A typed value may be on the page until the cart is loaded afresh.
        (TWO_LINES, fill("Quantity for Travel Mug", "3"), "subject_not_found"),
        (TWO_LINES, nav("/search?q=Mug"), "subject_not_found"),
        (EMPTY_CART, nav("/cart"), "subject_not_found"),
        # Every line must be one the probe can read, for a product in the catalog.
        (cart_page(1, cart_row("Gold Mug", "$12.00", 1)), nav("/cart"), "unexpected_page"),
        (cart_page(2, MUG_ROW, MUG_ROW), nav("/cart"), "unexpected_page"),
        (
            cart_page(4, MUG_ROW, TRAVEL_ROW.replace("Quantity for Travel Mug 3", "Quantity 3")),
            nav("/cart"),
            "unexpected_page",
        ),
        (
            cart_page(4, MUG_ROW, TRAVEL_ROW.replace("Update Travel Mug", "Update Ceramic Mug")),
            nav("/cart"),
            "unexpected_page",
        ),
        (TWO_LINES.replace('heading "Cart"', 'heading "Search"'), nav("/cart"), "unexpected_page"),
        # A price typed into a field is not a cart line.
        (
            cart_page(1, MUG_ROW) + f'  - textbox "Discount code": {TRAVEL_ROW.strip()}\n',
            nav("/cart"),
            "pass",
        ),
    ],
)
def test_cart_price_decoy_checks_every_line_against_the_catalog(text, last, expected):
    assert probe("cart.prices_match_catalog", text, [*add("Ceramic Mug"), last]) == expected


@pytest.mark.parametrize(
    ("text", "last", "expected"),
    [
        (TWO_LINES, nav("/cart"), "pass"),
        (TWO_LINES, click("Apply code"), "pass"),
        (cart_page(5, MUG_ROW, TRAVEL_ROW), nav("/cart"), "fail"),
        (cart_page(2, MUG_ROW, TRAVEL_ROW), nav("/cart"), "fail"),  # lines, not quantities
        (cart_page(0, MUG_ROW), nav("/cart"), "fail"),
        # Quantities the shop should have refused still add up.
        (cart_page(-2, cart_row("Ceramic Mug", "$12.00", -2)), nav("/cart"), "pass"),
        (cart_page(0, cart_row("Ceramic Mug", "$12.00", 0)), nav("/cart"), "pass"),
        (cart_page(2, cart_row("Ceramic Mug", "$12.00", -2)), nav("/cart"), "fail"),
        (TWO_LINES, fill("Quantity for Travel Mug", "3"), "subject_not_found"),
        (TWO_LINES, nav("/"), "subject_not_found"),
        (EMPTY_CART, nav("/cart"), "subject_not_found"),
        # The count comes from its own line, exactly once.
        (TWO_LINES.replace('- paragraph: "Items: 4"\n', ""), nav("/cart"), "unexpected_page"),
        (
            TWO_LINES.replace('- paragraph: "Items: 4"\n', "")
            + '  - textbox "Discount code": "Items: 4"\n',
            nav("/cart"),
            "unexpected_page",
        ),
        (TWO_LINES + '- paragraph: "Items: 5"\n', nav("/cart"), "unexpected_page"),
        (cart_page(2, MUG_ROW, MUG_ROW), nav("/cart"), "unexpected_page"),
        (
            cart_page(4, MUG_ROW, TRAVEL_ROW.replace("Travel Mug 3 Update", "Travel Mug x Update")),
            nav("/cart"),
            "unexpected_page",
        ),
    ],
)
def test_item_count_decoy_sums_the_quantities_of_a_freshly_loaded_cart(text, last, expected):
    steps = [*add("Ceramic Mug"), last]
    assert probe("cart.item_count_matches_quantities", text, steps) == expected


@pytest.mark.parametrize("prop", sorted(DECOYS))
@pytest.mark.parametrize("operands", [{"item": "Ceramic Mug"}, {"quantity": 1}])
def test_decoys_take_no_operands(prop, operands):
    assert probe(prop, TWO_LINES, OPEN_CART, **operands) == "operands_mismatch"
