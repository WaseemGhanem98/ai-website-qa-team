import asyncio
from concurrent.futures import ThreadPoolExecutor

import pytest

from src.control_plane.budget import Account, BudgetError, BudgetLedger, RateCard
from src.control_plane.escalation import ApprovalError, ApprovalScope, Escalations
from src.harnesses.contracts import Limits
from tests.harnesses.test_team_agent import FakeBrowser, FakeModel, call, setup

RATE = RateCard("synthetic", "test-model", "rates-v1", 2, 3)
ACCOUNT = Account("tenant-a", "job-a", "run-a")


def ledger(path, job_cap=100, run_cap=100):
    db = BudgetLedger(path)
    db.configure(ACCOUNT, job_cap=job_cap, run_cap=run_cap)
    return db


def test_concurrent_jobs_share_one_run_ceiling(tmp_path):
    path = str(tmp_path / "control.db")
    ledger(path)
    accounts = [Account("tenant-a", f"job-{n}", "run-a") for n in range(8)]
    for account in accounts:
        BudgetLedger(path).configure(account, job_cap=100, run_cap=100)

    def reserve(account):
        try:
            return BudgetLedger(path).reserve(account, RATE, 20, 0)
        except BudgetError as error:
            assert str(error) == "run_budget_insufficient"  # the run ceiling bound
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert len([item for item in pool.map(reserve, accounts) if item is not None]) == 2
    assert BudgetLedger(path).totals(ACCOUNT) == (0, 80)


def test_durable_uncertain_never_released_without_truth(tmp_path):
    path = str(tmp_path / "control.db")
    db = ledger(path)
    hold = db.reserve(ACCOUNT, RATE, 20, 0)
    db.release(hold)
    assert db.state(hold) == "released"
    sent = db.reserve(ACCOUNT, RATE, 20, 0)
    db.mark_sent(sent)
    db = BudgetLedger(path)
    assert db.state(sent) == "uncertain"
    assert db.totals(ACCOUNT) == (40, 40)
    with pytest.raises(BudgetError, match="invalid_reservation_transition"):
        db.release(sent)
    with pytest.raises(BudgetError, match="invalid_reservation_transition"):
        db.mark_sent(sent)
    with pytest.raises(BudgetError, match="insufficient_budget"):
        db.reserve(ACCOUNT, RATE, 31, 0)
    assert db.settle(sent, input_tokens=3, output_tokens=2) == 12
    assert db.state(sent) == "settled"
    assert db.totals(ACCOUNT) == (12, 12)
    assert db.usage(sent) == (RATE, 3, 2, 12)


def test_record_overrun_and_block_new_requests(tmp_path):
    db = ledger(str(tmp_path / "control.db"))
    hold = db.reserve(ACCOUNT, RATE, 20, 0)
    db.mark_sent(hold)
    assert db.settle(hold, input_tokens=60, output_tokens=0) == 120
    assert db.totals(ACCOUNT) == (120, 120)
    with pytest.raises(BudgetError, match="insufficient_budget"):
        db.reserve(ACCOUNT, RATE, 1, 0)


def scope(*, tenant="tenant-a", worker="worker-a", attempt=1):
    return ApprovalScope(tenant, "job-a", worker, attempt, "fixture_reset", "local-shop", 0)


def test_approval_scope_deny_expiry_and_cancel_survive_restart(tmp_path, monkeypatch):
    path = str(tmp_path / "control.db")
    now = [1_000.0]
    monkeypatch.setattr("src.control_plane.escalation.time", lambda: now[0])
    db = Escalations(path)
    denied = db.request(scope(), ttl_seconds=10)
    db.decide(denied, tenant="tenant-a", actor="operator-a", decision="denied")
    pending = db.request(scope(), ttl_seconds=10)
    expiring = db.request(scope(), ttl_seconds=2)
    approved = db.request(scope(), ttl_seconds=10)
    db.decide(approved, tenant="tenant-a", actor="operator-a", decision="approved")
    db = Escalations(path)
    assert set(db.pending(tenant="tenant-a")) == {pending, expiring}
    assert db.pending(tenant="tenant-b") == []
    with pytest.raises(ApprovalError, match="scope_mismatch"):
        db.consume(approved, scope(attempt=2))
    with pytest.raises(ApprovalError, match="approval_not_found"):
        db.decide(pending, tenant="tenant-b", actor="operator-b", decision="approved")
    now[0] += 3
    with pytest.raises(ApprovalError, match="approval_unavailable"):
        db.consume(expiring, scope())
    assert db.cancel_attempt(scope()) == 2
    for approval in (denied, pending, expiring, approved):
        with pytest.raises(ApprovalError, match="approval_unavailable"):
            db.consume(approval, scope())
    assert [event.event for event in db.history(expiring, tenant="tenant-a")] == [
        "requested",
        "expired",
    ]
    assert db.history(denied, tenant="tenant-a")[-1].actor == "operator-a"


def test_approval_can_be_consumed_once_under_concurrency(tmp_path):
    path = str(tmp_path / "control.db")
    db = Escalations(path)
    approval = db.request(scope(), ttl_seconds=60)
    db.decide(approval, tenant="tenant-a", actor="operator-a", decision="approved")

    def consume(_):
        try:
            Escalations(path).consume(approval, scope())
            return True
        except ApprovalError as error:
            assert str(error) == "approval_unavailable"
            return False

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert sum(pool.map(consume, range(6))) == 1


async def test_harness_cancellation_keeps_inflight_reservation(tmp_path):
    from src.harnesses.contracts import Pricing

    ready = asyncio.Event()

    class Waiting(FakeModel):
        pricing = Pricing(
            max_input_tokens=10,
            max_output_tokens=2,
            input_microusd_per_token=2,
            output_microusd_per_token=3,
        )

        async def call(self, system, history, tools):
            ready.set()
            await asyncio.Future()

    model = Waiting(call("observe", "{}"))
    harness, browser, assignment = setup(
        tmp_path, model, limits=Limits(cost_microusd=100), durable=False
    )
    assert isinstance(browser, FakeBrowser)
    account = Account("tenant-a", assignment.job_id.hex, "run-a")
    path = str(tmp_path / "control.db")
    db = BudgetLedger(path)
    db.configure(account, job_cap=100, run_cap=100)
    from src.harnesses.budgeted_model import BudgetedModel

    harness.model = BudgetedModel(model, db, account, RATE)
    run = asyncio.create_task(harness.run(assignment))
    await asyncio.wait_for(ready.wait(), 1)
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run
    assert BudgetLedger(path).totals(account) == (26, 26)
    assert browser.closes == 1


async def test_priced_harness_requires_bound_ledger_before_opening_gateway(tmp_path):
    from src.harnesses.contracts import HarnessError, Pricing

    model = FakeModel(call("observe", "{}"))
    model.pricing = Pricing(
        max_input_tokens=10,
        max_output_tokens=2,
        input_microusd_per_token=2,
        output_microusd_per_token=3,
    )
    harness, browser, assignment = setup(
        tmp_path, model, limits=Limits(cost_microusd=100), durable=False
    )
    with pytest.raises(HarnessError, match="durable_budget_required"):
        await harness.run(assignment)
    assert not model.history and browser.opens == 0


def test_metering_anomaly_freezes_run_even_with_headroom(tmp_path):
    db = ledger(str(tmp_path / "control.db"), job_cap=1000, run_cap=1000)
    sibling = Account("tenant-a", "job-b", "run-a")
    db.configure(sibling, job_cap=1000, run_cap=1000)
    held = db.reserve(ACCOUNT, RATE, 5, 0)
    db.mark_sent(held)
    assert db.settle(held, input_tokens=6, output_tokens=0) == 12
    with pytest.raises(BudgetError, match="budget_accounting_anomaly"):
        db.reserve(sibling, RATE, 1, 0)


@pytest.mark.parametrize(
    ("job_cap", "run_cap", "code"),
    [
        (30, 100, "insufficient_budget"),  # the job's own cap binds
        (100, 30, "run_budget_insufficient"),  # only the run's cap binds
        (30, 30, "insufficient_budget"),  # both: the job's cap is checked first
    ],
)
def test_a_refusal_names_which_cap_bound(tmp_path, job_cap, run_cap, code):
    path = str(tmp_path / "control.db")
    BudgetLedger(path).configure(ACCOUNT, job_cap=job_cap, run_cap=run_cap)
    with pytest.raises(BudgetError) as refused:
        BudgetLedger(path).reserve(ACCOUNT, RATE, 20, 0)
    assert str(refused.value) == code
