"""The worker's IPC can only advance one live, explicitly provisioned attempt."""

import asyncio
import json
from contextlib import asynccontextmanager

import httpx
import pytest

from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.mock_broker import MockAttemptBroker
from src.control_plane.models import JobRequest, State
from src.control_plane.store import Store
from src.harnesses.openai_model import OpenAIModel


@asynccontextmanager
async def broker_fixture(tmp_path, *, cap_factor=4, fail=None, answer='{"control":"open_cart"}'):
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

    def transport(request):
        assert request.headers["authorization"] == "Bearer synthetic-broker-canary"
        assert ledger.totals(account)[0] >= hold
        traffic.append(json.loads(request.content))
        if fail:
            raise fail("synthetic-broker-canary")
        return httpx.Response(
            200,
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
                                        "name": "activate",
                                        "arguments": answer,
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
        browser=None,
        transport=httpx.MockTransport(transport),
        credential="synthetic-broker-canary",
        seconds=20,
    )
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
