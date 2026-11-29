"""The worker's IPC can only advance one live, explicitly provisioned attempt."""

import asyncio
import hashlib
import json
from contextlib import asynccontextmanager

import httpx
import pytest

from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.mock_broker import MockAttemptBroker
from src.control_plane.models import JobRequest, State
from src.control_plane.store import Store
from src.harnesses.contracts import HarnessError
from src.harnesses.openai_model import OpenAIModel


@asynccontextmanager
async def broker_fixture(
    tmp_path,
    *,
    cap_factor=4,
    fail=None,
    usage=None,
    blocked=None,
    browser=None,
    on_broker=None,
    report_after_action=False,
    receipt_id=True,
    request_ids=None,
    status=200,
    answer='{"control":"open_cart"}',
):
    path = str(tmp_path / "queue.sqlite3")
    store = Store(path)
    request = JobRequest(target_url="http://127.0.0.1:8001", authorized=True, journey="cart")
    job = store.create(request)
    _, attempt = store.claim_attempt("fixture", lease_seconds=30)
    ledger = BudgetLedger(path)
    account = Account("mock", job.id, "run")
    hold = OpenAIModel.pricing.reservation
    ledger.configure(account, job_cap=cap_factor * hold, run_cap=cap_factor * hold)
    traffic = []

    async def transport(request):
        assert request.headers["authorization"] == "Bearer synthetic-broker-canary"
        assert ledger.totals(account)[0] >= hold
        traffic.append(json.loads(request.content))
        if request_ids is not None:
            request_ids.append(request.headers.get("X-Client-Request-Id"))
        headers = {}
        if receipt_id is True:
            headers["x-request-id"] = f"req_fixture_{len(traffic)}"
        elif receipt_id is not None:
            headers["x-request-id"] = receipt_id
        if blocked is not None:
            entered, resume = blocked
            entered.set()
            await resume.wait()
        if usage is not None:
            return httpx.Response(200, headers=headers, content=usage)
        if fail:
            raise fail("synthetic-broker-canary")
        report = report_after_action and len(traffic) == 2
        return httpx.Response(
            status,
            headers=headers,
            json={
                "model": OpenAIModel.rate_card.model,
                "usage": {"prompt_tokens": 3, "completion_tokens": 1},
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "tool_calls": [
                                {
                                    "type": "function",
                                    "function": {
                                        "name": "report" if report else "activate",
                                        "arguments": (
                                            '{"outcome":"passed","evidence_action":1}'
                                            if report
                                            else answer
                                        ),
                                    },
                                }
                            ]
                        },
                    }
                ],
            },
        )

    broker = MockAttemptBroker(
        store=store,
        ledger=ledger,
        account=account,
        attempt=attempt,
        controls=("open_cart",),
        browser=browser,
        transport=httpx.MockTransport(transport),
        credential="synthetic-broker-canary",
        seconds=20,
    )
    if on_broker is not None:
        on_broker(broker)
    async with broker.listen(tmp_path / "ipc") as endpoint:
        yield endpoint, store, ledger, account, attempt, traffic


async def send(endpoint, **changes):
    message = endpoint.request(1, "model") | changes
    reader, writer = await asyncio.open_unix_connection(endpoint.path)
    try:
        writer.write(json.dumps(message).encode() + b"\n")
        await writer.drain()
        return json.loads(await reader.readline())
    finally:
        writer.close()
        await writer.wait_closed()


@pytest.mark.parametrize(
    "override",
    [
        {"job": "unknown"},
        {"attempt": 2},
        {"run": "other"},
        {"token": "bad"},
        {"provider": "other"},
        {"model": "other"},
        {"tools": []},
        {"url": "invalid"},
    ],
)
async def test_rejects_scope_and_parameter_overrides(tmp_path, override):
    async with broker_fixture(tmp_path) as (endpoint, _, _, _, _, traffic):
        assert await send(endpoint, **override) == {"error": "denied"}
        assert traffic == []


async def test_live_attempt_settles_and_denies_duplicate_and_cancelled(tmp_path):
    async with broker_fixture(tmp_path) as (endpoint, store, ledger, account, _, traffic):
        assert (await send(endpoint))["result"]["name"] == "activate"
        assert ledger.totals(account) == (8, 8)
        assert await send(endpoint) == {"error": "denied"}
        store.transition(account.job, State.CANCELLED)
        assert await send(endpoint, seq=2) == {"error": "denied"}
        assert len(traffic) == 1


async def test_exhausted_budget_never_calls_transport(tmp_path):
    async with broker_fixture(tmp_path, cap_factor=0) as (endpoint, _, _, _, _, traffic):
        assert await send(endpoint) == {"error": "budget_exhausted"}
        assert traffic == []


async def test_expired_attempt_never_calls_transport(tmp_path):
    async with broker_fixture(tmp_path) as (endpoint, store, _, account, _, traffic):
        with store.connect() as db:
            db.execute("UPDATE attempts SET lease_until=0 WHERE job_id=?", (account.job,))
        assert await send(endpoint) == {"error": "denied"}
        assert traffic == []


@pytest.mark.parametrize(
    "answer",
    [
        '{"control":"unlisted"}',
        '{"control":"open_cart","extra":"synthetic-broker-canary"}',
    ],
)
async def test_broker_refuses_unoffered_model_arguments(tmp_path, answer):
    async with broker_fixture(tmp_path, answer=answer) as (
        endpoint,
        _,
        ledger,
        account,
        _,
        traffic,
    ):
        assert await send(endpoint) == {"error": "denied"}
        assert len(traffic) == 1
        assert ledger.totals(account) == (8, 8)


async def test_provider_timeout_retains_uncertain_cost_and_sanitizes_error(tmp_path):
    async with broker_fixture(tmp_path, fail=httpx.ReadTimeout) as (
        endpoint,
        _,
        ledger,
        account,
        _,
        traffic,
    ):
        assert await send(endpoint) == {"error": "provider_timeout"}
        hold = OpenAIModel.pricing.reservation
        assert ledger.totals(account) == (hold, hold)
        assert await send(endpoint) == {"error": "denied"}
        assert len(traffic) == 1


def test_openai_adapter_cannot_enable_real_transport():
    with pytest.raises(ValueError, match="real_provider_disabled"):
        OpenAIModel()


async def test_mock_adapter_requires_explicit_synthetic_credential(monkeypatch):
    from src.harnesses.budgeted_model import BudgetedModel
    from src.harnesses.contracts import HarnessError

    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-ambient-canary")

    def unexpected(_request):
        pytest.fail("ambient credentials must not reach the mock request")

    adapter = OpenAIModel(transport=httpx.MockTransport(unexpected))
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as directory:
        ledger = BudgetLedger(directory + "/ledger.sqlite3")
        account = Account("mock", "job")
        ledger.configure(account, job_cap=OpenAIModel.pricing.reservation)
        model = BudgetedModel(adapter, ledger, account, adapter.rate_card)
        with pytest.raises(HarnessError, match="provider_not_configured"):
            await model.call("test", [], [])


@pytest.mark.parametrize(
    "usage", ['{"prompt_tokens":3}', '{"prompt_tokens":3,"prompt_tokens":0,"completion_tokens":1}']
)
async def test_partial_or_ambiguous_provider_usage_retains_full_hold(tmp_path, usage):
    body = (
        '{"model":'
        + json.dumps(OpenAIModel.rate_card.model)
        + ',"choices":[{"finish_reason":"tool_calls","message":{"tool_calls":['
        + '{"type":"function","function":{"name":"observe","arguments":"{}"}}]}}],'
        + '"usage":'
        + usage
        + "}"
    )
    async with broker_fixture(tmp_path, usage=body) as (endpoint, _, ledger, account, _, traffic):
        assert await send(endpoint) == {"error": "denied"}
        assert len(traffic) == 1
        assert ledger.totals(account) == (OpenAIModel.pricing.reservation,) * 2


async def test_cancelled_attempt_suppresses_inflight_result_and_keeps_known_charge(tmp_path):
    entered, resume = asyncio.Event(), asyncio.Event()
    async with broker_fixture(tmp_path, blocked=(entered, resume)) as (
        endpoint,
        store,
        ledger,
        account,
        _,
        traffic,
    ):
        inflight = asyncio.create_task(send(endpoint))
        try:
            await asyncio.wait_for(entered.wait(), timeout=2)
            store.transition(account.job, State.CANCELLED)
            resume.set()
            assert await asyncio.wait_for(inflight, timeout=2) == {"error": "denied"}
            assert await send(endpoint, seq=2) == {"error": "denied"}
            assert ledger.totals(account) == (8, 8)
            assert len(traffic) == 1
        finally:
            if not inflight.done():
                inflight.cancel()
                await asyncio.gather(inflight, return_exceptions=True)


async def test_closing_broker_with_inflight_request_keeps_hold_on_reopen(tmp_path):
    entered, resume = asyncio.Event(), asyncio.Event()
    async with broker_fixture(tmp_path, blocked=(entered, resume)) as (
        endpoint,
        _,
        ledger,
        account,
        _,
        traffic,
    ):
        inflight = asyncio.create_task(send(endpoint))
        await asyncio.wait_for(entered.wait(), timeout=2)
        assert ledger.totals(account) == (OpenAIModel.pricing.reservation,) * 2
    await asyncio.gather(inflight, return_exceptions=True)
    assert len(traffic) == 1
    assert BudgetLedger(ledger.path).totals(account) == (OpenAIModel.pricing.reservation,) * 2


@pytest.mark.parametrize("terminal", ["cancel", "lease_expired"])
async def test_browser_observation_is_withheld_when_attempt_ends_during_action(tmp_path, terminal):
    entered, release = asyncio.Event(), asyncio.Event()

    class PausingBrowser:
        async def activate(self, control):
            assert control == "open_cart"
            entered.set()
            await release.wait()
            return {"text": "late fixture observation", "evidence_ref": None}

    async with broker_fixture(tmp_path, browser=PausingBrowser()) as (
        endpoint,
        store,
        ledger,
        account,
        _,
        traffic,
    ):
        assert (await send(endpoint))["result"]["name"] == "activate"
        action = asyncio.create_task(send(endpoint, seq=2, op="activate", control="open_cart"))
        try:
            await asyncio.wait_for(entered.wait(), timeout=3)
            if terminal == "cancel":
                store.transition(account.job, State.CANCELLED)
            else:
                with store.connect() as db:
                    db.execute("UPDATE attempts SET lease_until=0 WHERE job_id=?", (account.job,))
        finally:
            release.set()
        assert await asyncio.wait_for(action, timeout=3) == {"error": "denied"}
        assert await send(endpoint, seq=3) == {"error": "denied"}
        assert len(traffic) == 1
        assert ledger.totals(account) == (8, 8)


@pytest.mark.parametrize("after_ack", ["live", "cancelled", "expired"])
async def test_completed_ipc_cannot_create_result_trace_after_attempt_loses_lease(
    tmp_path, after_ack
):
    brokers = []

    class Browser:
        async def activate(self, control):
            assert control == "open_cart"
            return {"text": "Cart fixture", "evidence_ref": "fixture.png"}

    async with broker_fixture(
        tmp_path, browser=Browser(), on_broker=brokers.append, report_after_action=True
    ) as (endpoint, store, ledger, account, _, traffic):
        assert (await send(endpoint))["result"]["name"] == "activate"
        assert "result" in await send(endpoint, seq=2, op="activate", control="open_cart")
        assert (await send(endpoint, seq=3))["result"]["name"] == "report"
        assert await send(endpoint, seq=4, op="complete") == {"result": True}

    if after_ack == "cancelled":
        store.transition(account.job, State.CANCELLED)
    elif after_ack == "expired":
        with store.connect() as db:
            db.execute("UPDATE attempts SET lease_until=0 WHERE job_id=?", (account.job,))
        assert store.recover_expired() == 1

    trace = tmp_path / "agent.jsonl"
    (broker,) = brokers
    if after_ack == "live":
        result = broker.attempt_result(trace)
        assert (result.input_tokens, result.output_tokens, result.cost_microusd) == (6, 2, 16)
        assert trace.is_file()
    else:
        with pytest.raises(HarnessError, match="worker_result_stale"):
            broker.attempt_result(trace)
        assert not trace.exists()
        assert store.get(account.job).result is None
    assert ledger.totals(account) == (16, 16) and len(traffic) == 2


async def test_mock_request_identity_stays_in_trusted_ledger(tmp_path):
    request_ids = []
    async with broker_fixture(tmp_path, request_ids=request_ids) as (
        endpoint,
        store,
        ledger,
        account,
        attempt,
        traffic,
    ):
        reply = await send(endpoint)
        assert set(reply["result"]) == {"name", "arguments", "input_tokens", "output_tokens"}
        assert len(traffic) == 1
        assert request_ids[0] is not None
        with store.connect() as db:
            row = db.execute(
                "SELECT id, tenant, job, run, attempt_number, model, provider_request_sha256 "
                "FROM budget_reservations WHERE job=?",
                (account.job,),
            ).fetchone()
        assert tuple(row) == (
            request_ids[0],
            account.tenant,
            account.job,
            account.run,
            attempt.number,
            OpenAIModel.rate_card.model,
            hashlib.sha256(b"req_fixture_1").hexdigest(),
        )
        assert ledger.state(request_ids[0]) == "settled"


@pytest.mark.parametrize("receipt_id", [None, "invalid, ambiguous"])
async def test_missing_or_invalid_provider_identity_keeps_uncertain_hold(tmp_path, receipt_id):
    async with broker_fixture(tmp_path, receipt_id=receipt_id) as (
        endpoint,
        _,
        ledger,
        account,
        _,
        traffic,
    ):
        assert await send(endpoint) == {"error": "denied"}
        assert len(traffic) == 1
        hold = OpenAIModel.pricing.reservation
        assert ledger.totals(account) == (hold, hold)
        assert await send(endpoint, seq=2) == {"error": "denied"}


async def test_replayed_provider_identity_cannot_settle_another_request(tmp_path):
    class Browser:
        async def activate(self, control):
            assert control == "open_cart"
            return {"text": "Cart fixture", "evidence_ref": "fixture.png"}

    request_ids = []
    async with broker_fixture(
        tmp_path, browser=Browser(), receipt_id="req_replayed", request_ids=request_ids
    ) as (endpoint, _, ledger, account, _, traffic):
        assert (await send(endpoint))["result"]["name"] == "activate"
        assert "result" in await send(endpoint, seq=2, op="activate", control="open_cart")
        assert await send(endpoint, seq=3) == {"error": "denied"}
        assert len(set(request_ids)) == len(traffic) == 2
        assert BudgetLedger(ledger.path).state(request_ids[1]) == "uncertain"
        total = OpenAIModel.pricing.reservation + 8
        assert ledger.totals(account) == (total, total)


async def test_provider_failure_keeps_request_mapping_and_uncertain_hold(tmp_path):
    request_ids = []
    async with broker_fixture(tmp_path, status=503, request_ids=request_ids) as (
        endpoint,
        store,
        ledger,
        account,
        _,
        traffic,
    ):
        assert await send(endpoint) == {"error": "denied"}
        assert len(traffic) == 1
        with store.connect() as db:
            row = db.execute(
                "SELECT provider_request_sha256 FROM budget_reservations WHERE id=?",
                (request_ids[0],),
            ).fetchone()
        assert row[0] == hashlib.sha256(b"req_fixture_1").hexdigest()
        assert ledger.state(request_ids[0]) == "uncertain"
        hold = OpenAIModel.pricing.reservation
        assert ledger.totals(account) == (hold, hold)
