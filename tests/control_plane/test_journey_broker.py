"""The isolated broker serves every evaluation journey with that journey's plan and controls.

The broker is the trusted, supervisor-side half of the isolated detector. It holds the
provider adapter (and so the key), composes every prompt itself, reserves each call in the
run's ledger before sending it and settles it after. The worker only asks for the next
turn or for one named control. The provider here is an httpx.MockTransport.
"""

import asyncio
import json
import shutil
import sqlite3
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from benchmark.shop.controls import SHOP_CONTROLS
from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.isolated_journey import evaluation_journey
from src.control_plane.mock_broker import AttemptBroker
from src.control_plane.models import Assertion, JobRequest
from src.control_plane.store import Store
from src.harnesses.budgeted_model import BudgetedModel
from src.harnesses.live_openai import LiveOpenAIModel
from src.harnesses.live_shop import TEST_PLANS, property_offers
from tests.control_plane.test_mock_broker import send
from tests.harnesses.test_live_model import KEY, key_file

ORIGIN = "http://127.0.0.1:8001"
RESERVATION = LiveOpenAIModel.pricing.reservation  # 32,000 input and 2,048 output tokens
CALL = 900 * 1 + 20 * 5  # the fixture's usage at the rate card


class FakeBrowser:
    """Stands in for the supervisor's gateway. Records what the broker asked it to do."""

    def __init__(self, listing: str = ""):
        self.calls: list[str] = []
        self.listing = listing  # appended to every page after an action

    async def observe(self):
        self.calls.append("observe")
        return {"text": "Page /", "evidence_ref": None}

    async def activate(self, control):
        self.calls.append(control)
        return {
            "text": f"Page after {control}{self.listing}",
            "evidence_ref": f"shot-{len(self.calls)}.png",
        }


def _responses_reply(payload, name, arguments, number):
    return {
        "model": payload["model"],
        "status": "completed",
        "output": [
            {
                "type": "function_call",
                "id": f"fc_{number}",
                "call_id": f"call_{number}",
                "name": name,
                # A string is sent as the model wrote it, malformed or not.
                "arguments": arguments if isinstance(arguments, str) else json.dumps(arguments),
            }
        ],
        "usage": {"input_tokens": 900, "output_tokens": 20},
    }


@asynccontextmanager
async def journey_broker(
    tmp_path,
    journey,
    replies,
    *,
    job_cap=10**6,
    on_send=None,
    delay=0.0,
    seconds=60,
    credit_basis="journey_oracle",
    listing="",
):
    tmp_path.mkdir(parents=True, exist_ok=True)
    store = Store(str(tmp_path / "queue.sqlite3"))
    job = store.create(JobRequest(target_url=ORIGIN, authorized=True, journey=journey))
    _, attempt = store.claim_attempt("isolated-ai-model", lease_seconds=30)
    # As in the evaluation, the run's ledger is its own file, apart from the job store.
    ledger = BudgetLedger(str(tmp_path / "ledger.sqlite3"))
    account = Account("live-demo", job.id, "live-run")
    ledger.configure(account, job_cap=job_cap, run_cap=10**7)
    sent: list[dict] = []
    headers: list[str] = []

    async def handle(request):
        if on_send is not None:
            on_send(ledger, account, len(sent) + 1)
        if delay:
            await asyncio.sleep(delay)  # a provider that has not answered yet
        payload = json.loads(request.content)
        sent.append(payload)
        headers.append(request.headers["authorization"])
        name, arguments = replies[len(sent) - 1]
        return httpx.Response(
            200,
            headers={"x-request-id": f"req_{len(sent)}"},
            json=_responses_reply(payload, name, arguments, len(sent)),
        )

    model = LiveOpenAIModel(key_file(tmp_path), transport=httpx.MockTransport(handle))
    browser = FakeBrowser(listing)
    broker = AttemptBroker(
        store=store,
        account=account,
        attempt=attempt,
        journey=evaluation_journey(journey, credit_basis),
        browser=browser,
        model=BudgetedModel(model, ledger, account, model.rate_card),
        seconds=seconds,
        cost_limit_microusd=job_cap,
    )
    # A short directory: pytest's tmp_path can exceed the 104-byte AF_UNIX path limit.
    sockets = Path(tempfile.mkdtemp(prefix="qa-jb-"))
    try:
        async with broker.listen(sockets / "ipc") as endpoint:
            yield endpoint, broker, browser, ledger, account, sent, headers
    finally:
        shutil.rmtree(sockets, ignore_errors=True)


def _holds(ledger, account):
    with sqlite3.connect(ledger.path) as db:
        return [
            state
            for (state,) in db.execute(
                "SELECT state FROM budget_reservations WHERE job=? ORDER BY rowid", (account.job,)
            )
        ]


@pytest.mark.parametrize("journey", ["login", "search", "cart"])
async def test_each_journey_sends_its_plan_and_offers_only_its_own_controls(tmp_path, journey):
    async with journey_broker(tmp_path, journey, [("observe", {})]) as (
        endpoint,
        _,
        _,
        _,
        _,
        sent,
        headers,
    ):
        reply = await send(endpoint)
    assert reply["result"]["name"] == "observe"
    (payload,) = sent
    assert payload["input"][0] == {"role": "user", "content": TEST_PLANS[journey]}
    tools = {tool["name"]: tool for tool in payload["tools"]}
    assert set(tools) == {"observe", "activate"}  # no action with eligible evidence yet
    assert tools["activate"]["parameters"]["properties"]["control"]["enum"] == list(
        SHOP_CONTROLS[journey]
    )
    # The key goes only into the supervisor's request header, never to the worker.
    assert headers == [f"Bearer {KEY}"]
    assert KEY not in json.dumps(payload) and KEY not in json.dumps(reply)


async def test_every_request_is_reserved_and_marked_sent_before_it_reaches_the_provider(tmp_path):
    seen: list[list[str]] = []

    def on_send(ledger, account, number):
        holds = _holds(ledger, account)
        seen.append(holds)
        # One durable hold per request, this one's already uncertain before any byte leaves.
        assert holds == ["settled"] * (number - 1) + ["uncertain"]

    replies = [
        ("activate", {"control": "open_login"}),
        ("activate", {"control": "enter_username"}),
        ("report", {"outcome": "passed", "evidence_action": 2}),
    ]
    async with journey_broker(tmp_path, "login", replies, on_send=on_send) as (
        endpoint,
        broker,
        browser,
        ledger,
        account,
        sent,
        _,
    ):
        assert (await send(endpoint))["result"]["name"] == "activate"
        assert "result" in await send(endpoint, seq=2, op="activate", control="open_login")
        assert (await send(endpoint, seq=3))["result"]["name"] == "activate"
        assert "result" in await send(endpoint, seq=4, op="activate", control="enter_username")
        assert (await send(endpoint, seq=5))["result"]["name"] == "report"
        assert await send(endpoint, seq=6, op="complete") == {"result": True}
        result = broker.attempt_result(tmp_path / "agent.jsonl")
    assert len(seen) == len(sent) == 3
    assert browser.calls == ["open_login", "enter_username"]
    usage = ledger.job_usage(account)
    assert (usage.requests, usage.settled_microusd, usage.uncertain_microusd) == (3, 3 * CALL, 0)
    assert (result.outcome, result.expected, result.cost_microusd) == (
        "passed",
        TEST_PLANS["login"],
        3 * CALL,
    )


def test_the_broker_refuses_a_model_that_does_not_reserve_in_the_ledger(tmp_path):
    store = Store(str(tmp_path / "queue.sqlite3"))
    job = store.create(JobRequest(target_url=ORIGIN, authorized=True, journey="search"))
    _, attempt = store.claim_attempt("isolated-ai-model", lease_seconds=30)
    with pytest.raises(ValueError, match="budgeted_model_required"):
        AttemptBroker(
            store=store,
            account=Account("live-demo", job.id, "live-run"),
            attempt=attempt,
            journey=evaluation_journey("search"),
            browser=FakeBrowser(),
            model=LiveOpenAIModel(key_file(tmp_path)),  # type: ignore[arg-type]
            seconds=60,
        )


async def test_a_control_of_another_journey_is_refused_in_a_reply_and_in_a_request(tmp_path):
    # A model reply naming a Cart control during Login is refused and stops the attempt.
    async with journey_broker(
        tmp_path, "login", [("activate", {"control": "add_ceramic_mug"})]
    ) as (
        endpoint,
        broker,
        browser,
        _,
        _,
        sent,
        _,
    ):
        assert await send(endpoint) == {"error": "denied"}
        assert await send(endpoint, seq=2) == {"error": "denied"}
    assert len(sent) == 1 and browser.calls == []
    assert broker.failure == "browser_action_denied"

    # The worker asking for a Cart control during Login is refused without a browser action.
    async with journey_broker(
        tmp_path / "b", "login", [("activate", {"control": "open_login"})]
    ) as (
        endpoint,
        _,
        browser,
        _,
        _,
        _,
        _,
    ):
        assert (await send(endpoint))["result"]["name"] == "activate"
        assert await send(endpoint, seq=2, op="activate", control="add_ceramic_mug") == {
            "error": "denied"
        }
    assert browser.calls == []


async def test_the_broker_closes_the_actions_at_the_journeys_limit_and_keeps_the_report(tmp_path):
    # Sixteen turns and fourteen actions, as in the in-process live harness: after the
    # fourteenth action the model is offered only the report, and another action is refused.
    replies = [("activate", {"control": "search_mug"})] * 15
    async with journey_broker(tmp_path, "search", replies) as (
        endpoint,
        broker,
        browser,
        _,
        _,
        sent,
        _,
    ):
        seq = 0
        for _ in range(14):
            seq += 1
            assert (await send(endpoint, seq=seq))["result"]["name"] == "activate"
            seq += 1
            assert "result" in await send(endpoint, seq=seq, op="activate", control="search_mug")
        assert await send(endpoint, seq=seq + 1) == {"error": "denied"}
    assert len(browser.calls) == 14 and len(sent) == 15
    assert all({tool["name"] for tool in payload["tools"]} >= {"activate"} for payload in sent[:14])
    assert {tool["name"] for tool in sent[14]["tools"]} == {"report"}
    assert broker.failure == "action_budget_exhausted"  # the in-process harness's code


async def test_a_spent_share_is_refused_before_anything_is_reserved_or_sent(tmp_path):
    # 42,000 left is less than one 42,240 reservation. The in-process harness refuses with
    # cost_budget_exhausted before sending; the broker gives the same reason.
    async with journey_broker(tmp_path, "cart", [], job_cap=42_000) as (
        endpoint,
        broker,
        _,
        ledger,
        account,
        sent,
        _,
    ):
        assert await send(endpoint) == {"error": "budget_exhausted"}
    assert sent == [] and _holds(ledger, account) == []
    assert broker.failure == "cost_budget_exhausted"
    assert broker.failure_code() == "cost_budget_exhausted"


async def test_a_report_citing_no_activated_control_is_diagnosed_after_the_worker_quits(tmp_path):
    replies = [("observe", {}), ("report", {"outcome": "passed", "evidence_action": 1})]
    async with journey_broker(tmp_path, "search", replies) as (endpoint, broker, *_):
        assert (await send(endpoint))["result"]["name"] == "observe"
        assert "result" in await send(endpoint, seq=2, op="observe")
        assert (await send(endpoint, seq=3))["result"]["name"] == "report"
        # The worker's own check refuses this report, so it never asks to complete.
    assert broker.failure is None
    assert broker.failure_code() == "invalid_report_evidence"
    assert RESERVATION == 42_240


# --- the same failure codes as the in-process harness ----------------------------------

SEARCH = ("activate", {"control": "search_mug"})
PARITY = [
    pytest.param("search", [], ("activate", "{not json"), "malformed_tool_arguments", id="json"),
    pytest.param("search", [], ("activate", "[]"), "malformed_tool_arguments", id="not-object"),
    pytest.param("search", [], ("navigate", {}), "unknown_tool", id="unknown-tool"),
    pytest.param(
        "login",
        [],
        ("activate", {"control": "add_ceramic_mug"}),
        "browser_action_denied",
        id="foreign-control",
    ),
    pytest.param(
        "search",
        [],
        ("activate", {"control": "search_mug", "extra": 1}),
        "browser_action_denied",
        id="extra-argument",
    ),
    pytest.param("search", [], ("observe", {"x": 1}), "browser_action_denied", id="observe-args"),
    pytest.param("search", [SEARCH] * 14, SEARCH, "action_budget_exhausted", id="action-limit"),
]


async def _in_process_code(tmp_path, journey, replies, credit_basis="journey_oracle", listing=""):
    """The in-process live harness (live_shop's), driven by the same replies."""
    from src.harnesses.agent import AgentHarness
    from src.harnesses.contracts import Assignment, HarnessError, Limits, ModelCall, Pricing

    class Scripted:
        pricing = Pricing(
            max_input_tokens=32_000,
            max_output_tokens=2_048,
            input_microusd_per_token=0,
            output_microusd_per_token=0,
        )

        def __init__(self):
            self.turn = 0

        async def call(self, system, history, tools):
            name, arguments = replies[self.turn]
            self.turn += 1
            text = arguments if isinstance(arguments, str) else json.dumps(arguments)
            return ModelCall(name=name, arguments=text, input_tokens=900, output_tokens=20)

    @asynccontextmanager
    async def browser(_assignment):
        yield FakeBrowser(listing)

    plan = evaluation_journey(journey)
    harness = AgentHarness(
        model=Scripted(),
        browser=browser,
        origin=ORIGIN,
        controls=plan.controls,
        limits=Limits(turns=plan.max_turns, actions=plan.max_actions),
        trace_root=tmp_path,
        # live_factory's offers on this basis, taken from the catalog, not from the broker.
        assertion_properties=(
            property_offers(journey) if credit_basis == "replay_assertion" else ()
        ),
    )
    assignment = Assignment(
        job_id=UUID(int=1), attempt=1, origin=ORIGIN, objective=plan.objective, timeout_seconds=60
    )
    with pytest.raises(HarnessError) as error:
        await harness.run(assignment)
    return str(error.value)


@pytest.mark.parametrize(("journey", "before", "bad", "code"), PARITY)
async def test_a_refused_reply_gets_the_in_process_harness_code(
    tmp_path, journey, before, bad, code
):
    # journey_failures must stay comparable with the earlier, in-process studies.
    assert await _in_process_code(tmp_path / "in-process", journey, [*before, bad]) == code
    async with journey_broker(tmp_path / "broker", journey, [*before, bad]) as (
        endpoint,
        broker,
        browser,
        *_,
    ):
        seq = 0
        for _, arguments in before:
            seq += 1
            assert "result" in await send(endpoint, seq=seq)
            seq += 1
            control = arguments["control"]
            assert "result" in await send(endpoint, seq=seq, op="activate", control=control)
        assert await send(endpoint, seq=seq + 1) == {"error": "denied"}
        assert await send(endpoint, seq=seq + 2) == {"error": "denied"}
    assert len(browser.calls) == len(before)
    assert broker.failure == broker.failure_code() == code


# --- replay-assertion credit: each journey's public properties --------------------------

MUG_ROW = '\n- row "Ceramic Mug $12.00 2"'
ADD_MUG = ("activate", {"control": "add_ceramic_mug"})
SEARCH_MUG = ("activate", {"control": "search_mug"})


def _assert(prop, evidence=1, **operands):
    return ("report_assertion", {"evidence_action": evidence, "property": prop, **operands})


@pytest.mark.parametrize("journey", ["login", "search", "cart"])
async def test_on_assertion_credit_the_broker_offers_the_journeys_properties(tmp_path, journey):
    control = next(iter(SHOP_CONTROLS[journey]))
    async with journey_broker(
        tmp_path,
        journey,
        [("activate", {"control": control}), ("observe", {})],
        credit_basis="replay_assertion",
    ) as (endpoint, _, _, _, _, sent, _):
        assert (await send(endpoint))["result"]["name"] == "activate"
        assert "result" in await send(endpoint, seq=2, op="activate", control=control)
        assert (await send(endpoint, seq=3))["result"]["name"] == "observe"
    before, payload = sent
    assert {tool["name"] for tool in before["tools"]} == {"observe", "activate"}
    tools = {tool["name"]: tool for tool in payload["tools"]}
    assert set(tools) == {"report", "report_assertion", "observe", "activate"}
    variants = tools["report_assertion"]["parameters"]["properties"]["claim"]["anyOf"]
    offered = [branch["properties"]["property"]["enum"][0] for branch in variants]
    evidence = tools["report_assertion"]["parameters"]["properties"]["evidence_action"]
    assert evidence == {"type": "integer", "minimum": 1, "maximum": 1, "enum": [1]}
    assert offered == [offer.name for offer in property_offers(journey)]
    for offer in property_offers(journey):
        assert offer.says in tools["report_assertion"]["description"]


@pytest.mark.parametrize(
    ("journey", "before", "report", "expected"),
    [
        pytest.param(
            "cart",
            ADD_MUG,
            _assert("cart.line_quantity_total", item="Ceramic Mug", quantity=2),
            Assertion(property="cart.line_quantity_total", item="Ceramic Mug", quantity=2),
            id="cart-two-operands",
        ),
        pytest.param(
            "cart",
            ADD_MUG,
            _assert("cart.discount_applied_once"),
            Assertion(property="cart.discount_applied_once"),
            id="cart-no-operand",
        ),
        pytest.param(
            "search",
            SEARCH_MUG,
            _assert("search.lists_every_match"),
            Assertion(property="search.lists_every_match"),
            id="search",
        ),
        pytest.param(
            "login",
            ("activate", {"control": "open_login"}),
            _assert("login.wrong_password_rejected"),
            Assertion(property="login.wrong_password_rejected"),
            id="login",
        ),
    ],
)
async def test_an_assertion_on_an_offered_property_completes_with_that_assertion(
    tmp_path, journey, before, report, expected
):
    async with journey_broker(
        tmp_path, journey, [before, report], credit_basis="replay_assertion", listing=MUG_ROW
    ) as (endpoint, broker, *_):
        assert (await send(endpoint))["result"]["name"] == "activate"
        control = before[1]["control"]
        assert "result" in await send(endpoint, seq=2, op="activate", control=control)
        assert (await send(endpoint, seq=3))["result"]["name"] == "report_assertion"
        assert await send(endpoint, seq=4, op="complete") == {"result": True}
        result = broker.attempt_result(tmp_path / "agent.jsonl")
    assert (result.outcome, result.assertion) == ("bug_candidate", expected)


ASSERTION_PARITY = [
    pytest.param(
        "cart",
        ADD_MUG,
        _assert("login.logout_ends_session"),
        "assertion_not_offered",
        id="other-journeys-property",
    ),
    pytest.param(
        "cart", ADD_MUG, _assert("cart.made_up"), "assertion_not_offered", id="unknown-property"
    ),
    pytest.param(
        "cart",
        ADD_MUG,
        _assert("cart.line_quantity_total", item="Ceramic Mug", quantity=None),
        "assertion_operand_missing",
        id="operand-missing",
    ),
    pytest.param(
        "cart",
        ADD_MUG,
        _assert("cart.discount_applied_once", item="Ceramic Mug"),
        "assertion_operand_not_taken",
        id="operand-not-taken",
    ),
    pytest.param(
        "search",
        SEARCH_MUG,
        _assert("search.lists_every_match", item="Ceramic Mug"),
        "assertion_operand_not_taken",
        id="search-operand",
    ),
    pytest.param(
        "cart",
        ADD_MUG,
        ("report", {"outcome": "bug_candidate", "evidence_action": 1}),
        "report_requires_assertion",
        id="plain-bug-report",
    ),
    pytest.param(
        "cart",
        ADD_MUG,
        _assert("cart.discount_applied_once", note="x"),
        "invalid_report",
        id="extra-field",
    ),
    pytest.param(
        "cart",
        ADD_MUG,
        _assert("cart.line_quantity_total", item="Ceramic Mug", quantity="invalid quantity"),
        "invalid_report_quantity",
        id="invalid-quantity",
    ),
    pytest.param(
        "cart",
        ADD_MUG,
        _assert("cart.remove_removes_selected", item="Notebook"),
        "assertion_item_not_observed",
        id="item-not-on-page",
    ),
    pytest.param(
        "cart",
        ADD_MUG,
        _assert("cart.remove_removes_selected", item="Ceramic"),
        "assertion_item_not_observed",
        id="item-fragment",
    ),
    pytest.param(
        "cart",
        ADD_MUG,
        _assert("cart.discount_applied_once", evidence=2),
        "invalid_report_evidence",
        id="evidence-beyond",
    ),
]


@pytest.mark.parametrize(("journey", "before", "bad", "code"), ASSERTION_PARITY)
async def test_a_refused_assertion_gets_the_in_process_harness_code(
    tmp_path, journey, before, bad, code
):
    in_process = await _in_process_code(
        tmp_path / "in-process", journey, [before, bad], "replay_assertion", MUG_ROW
    )
    assert in_process == code
    async with journey_broker(
        tmp_path / "broker",
        journey,
        [before, bad],
        credit_basis="replay_assertion",
        listing=MUG_ROW,
    ) as (endpoint, broker, *_):
        assert (await send(endpoint))["result"]["name"] == "activate"
        control = before[1]["control"]
        assert "result" in await send(endpoint, seq=2, op="activate", control=control)
        reply = await send(endpoint, seq=3)
        if "result" in reply:  # refused only once the cited page is checked
            assert await send(endpoint, seq=4, op="complete") == {"error": "denied"}
    assert broker.failure == broker.failure_code() == code


# --- the broker's own deadline, a provider timeout and a lost lease ----------------------


async def _send_raw(endpoint, **changes):
    message = endpoint.request(1, "model") | changes
    reader, writer = await asyncio.open_unix_connection(endpoint.path)
    try:
        writer.write(json.dumps(message).encode() + b"\n")
        await writer.drain()
        return await reader.readline()
    finally:
        writer.close()


async def test_the_attempt_deadline_during_a_call_fails_the_attempt_and_keeps_the_hold(tmp_path):
    async with journey_broker(tmp_path, "search", [SEARCH], delay=5, seconds=0.5) as (
        endpoint,
        broker,
        browser,
        ledger,
        account,
        *_,
    ):
        assert await _send_raw(endpoint) == b""  # the deadline closes the connection
        assert broker.closed
        assert await send(endpoint, seq=2) == {"error": "denied"}
    # The request may have reached the provider: its hold stays uncertain, never released.
    assert _holds(ledger, account) == ["uncertain"]
    assert broker.failure == broker.failure_code() == "attempt_deadline_exceeded"
    assert browser.calls == []


async def test_a_provider_timeout_keeps_the_hold_uncertain_and_closes_the_broker(tmp_path):
    async with journey_broker(tmp_path, "search", [SEARCH, SEARCH], delay=5) as (
        endpoint,
        broker,
        browser,
        ledger,
        account,
        sent,
        _,
    ):
        broker.call_timeout = 0.2
        assert await send(endpoint) == {"error": "provider_timeout"}
        assert broker.closed
        assert await send(endpoint, seq=2) == {"error": "denied"}
    assert _holds(ledger, account) == ["uncertain"]
    assert broker.failure == "provider_timeout"
    assert browser.calls == []


async def test_a_lease_lost_during_a_call_settles_the_hold_and_takes_no_action(tmp_path):
    def lose_lease(_ledger, _account, _number):
        # The supervisor gave the attempt up while the provider was answering.
        with sqlite3.connect(tmp_path / "queue.sqlite3") as db:
            db.execute("UPDATE attempts SET lease_until = 0")

    async with journey_broker(tmp_path, "search", [SEARCH, SEARCH], on_send=lose_lease) as (
        endpoint,
        broker,
        browser,
        ledger,
        account,
        sent,
        _,
    ):
        assert await send(endpoint) == {"error": "denied"}
        assert await send(endpoint, seq=2, op="activate", control="search_mug") == {
            "error": "denied"
        }
        assert await send(endpoint, seq=2) == {"error": "denied"}
    assert len(sent) == 1
    assert _holds(ledger, account) == ["settled"]
    assert broker.failure == "attempt_inactive"
    assert browser.calls == []
