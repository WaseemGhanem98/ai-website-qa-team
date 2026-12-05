"""The isolated broker serves every evaluation journey with that journey's plan and controls.

The broker is the trusted, supervisor-side half of the isolated detector. It holds the
provider adapter (and so the key), composes every prompt itself, reserves each call in the
run's ledger before sending it and settles it after. The worker only asks for the next
turn or for one named control. The provider here is an httpx.MockTransport.
"""

import json
import sqlite3
from contextlib import asynccontextmanager

import httpx
import pytest

from benchmark.shop.controls import SHOP_CONTROLS
from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.isolated_journey import evaluation_journey
from src.control_plane.mock_broker import AttemptBroker
from src.control_plane.models import JobRequest
from src.control_plane.store import Store
from src.harnesses.budgeted_model import BudgetedModel
from src.harnesses.live_openai import LiveOpenAIModel
from src.harnesses.live_shop import TEST_PLANS
from tests.control_plane.test_mock_broker import send
from tests.harnesses.test_live_model import KEY, key_file

ORIGIN = "http://127.0.0.1:8001"
RESERVATION = LiveOpenAIModel.pricing.reservation  # 32,000 input and 2,048 output tokens
CALL = 900 * 1 + 20 * 5  # the fixture's usage at the rate card


class FakeBrowser:
    """Stands in for the supervisor's gateway. Records what the broker asked it to do."""

    def __init__(self):
        self.calls: list[str] = []

    async def observe(self):
        self.calls.append("observe")
        return {"text": "Page /", "evidence_ref": None}

    async def activate(self, control):
        self.calls.append(control)
        return {"text": f"Page after {control}", "evidence_ref": f"shot-{len(self.calls)}.png"}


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
                "arguments": json.dumps(arguments),
            }
        ],
        "usage": {"input_tokens": 900, "output_tokens": 20},
    }


@asynccontextmanager
async def journey_broker(tmp_path, journey, replies, *, job_cap=10**6, on_send=None):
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

    def handle(request):
        if on_send is not None:
            on_send(ledger, account, len(sent) + 1)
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
    browser = FakeBrowser()
    broker = AttemptBroker(
        store=store,
        account=account,
        attempt=attempt,
        journey=evaluation_journey(journey),
        browser=browser,
        model=BudgetedModel(model, ledger, account, model.rate_card),
        seconds=60,
        cost_limit_microusd=job_cap,
    )
    async with broker.listen(tmp_path / "ipc") as endpoint:
        yield endpoint, broker, browser, ledger, account, sent, headers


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
    assert set(tools) == {"report", "observe", "activate"}  # no assertion tool in the study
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
    assert broker.failure == "invalid_reply"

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
    assert broker.failure == "invalid_reply"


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
