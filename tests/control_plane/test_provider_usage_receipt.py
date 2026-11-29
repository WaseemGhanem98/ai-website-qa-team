from dataclasses import replace

import pytest

from src.control_plane.budget import BudgetError, BudgetLedger
from src.control_plane.usage_receipt import UsageReceipt
from tests.control_plane.test_first_model_policy import launch

_SECRET = b"synthetic-signing-key-for-tests-only"


@pytest.fixture
def held(tmp_path):
    _, ledger, account, attempt, rates, grant, _ = launch(tmp_path)
    keys = [
        ledger.reserve(account, rates, 20, 5, attempt=attempt, approval=grant) for _ in range(2)
    ]
    for key in keys:
        ledger.authorize_broker_send(key, account, attempt, grant.key)
    receipt = UsageReceipt(
        reservation=keys[0],
        tenant=account.tenant,
        job=account.job,
        run=account.run,
        attempt=attempt.number,
        approval=grant.key,
        provider=rates.provider,
        model=rates.model,
        rate_version=rates.version,
        project="project-fixture",
        upstream_id="req-fixture",
        input_tokens=4,
        output_tokens=2,
    )
    return ledger, account, receipt, keys[1]


def accept(ledger, receipt, tag=None, project="project-fixture"):
    return ledger.settle_broker_receipt(
        receipt.reservation,
        receipt,
        tag=tag if tag is not None else receipt.sign(_SECRET),
        key=_SECRET,
        project=project,
    )


def test_authenticated_receipt_settles_exact_hold_and_replay_is_atomic(held):
    ledger, account, receipt, second = held
    assert accept(ledger, receipt) == 10
    reopened = BudgetLedger(ledger.path)
    with pytest.raises(BudgetError, match="invalid_reservation_transition"):
        accept(reopened, receipt)
    with pytest.raises(BudgetError, match="provider_request_replayed"):
        accept(reopened, replace(receipt, reservation=second))
    assert reopened.usage(receipt.reservation)[1:] == (4, 2, 10)
    assert reopened.reconciliation(receipt.reservation)[0] == "authenticated-broker"
    assert reopened.reconciliation(second) == (None, None)
    assert reopened.state(second) == "uncertain"
    assert reopened.totals(account) == (55, 55)


@pytest.mark.parametrize(
    "field,value",
    [
        ("tenant", "another"),
        ("job", "another"),
        ("run", "another"),
        ("attempt", 2),
        ("approval", "another"),
        ("provider", "another"),
        ("model", "another"),
        ("rate_version", "another"),
        ("project", "another"),
    ],
)
def test_wrong_scope_even_with_valid_mac_preserves_hold(held, field, value):
    ledger, account, receipt, _ = held
    with pytest.raises(BudgetError, match="broker_receipt_scope_mismatch"):
        accept(ledger, replace(receipt, **{field: value}))
    assert ledger.totals(account) == (90, 90)


def test_forged_usage_or_missing_receipt_preserves_hold(held):
    ledger, account, receipt, _ = held
    with pytest.raises(BudgetError, match="broker_receipt_unauthenticated"):
        accept(ledger, replace(receipt, input_tokens=0), tag=receipt.sign(_SECRET))
    with pytest.raises(BudgetError, match="broker_receipt_unauthenticated"):
        accept(ledger, receipt, tag="")
    assert BudgetLedger(ledger.path).totals(account) == (90, 90)


def test_missing_usage_is_not_valid_receipt(held):
    _, _, receipt, _ = held
    with pytest.raises(ValueError, match="invalid_policy_quantity"):
        replace(receipt, output_tokens=None)


def test_wrong_expected_reservation_rejects_valid_receipt(held):
    ledger, account, receipt, second = held
    with pytest.raises(BudgetError, match="broker_receipt_scope_mismatch"):
        ledger.settle_broker_receipt(
            second, receipt, tag=receipt.sign(_SECRET), key=_SECRET, project=receipt.project
        )
    assert ledger.totals(account) == (90, 90)


def test_prebound_request_id_cannot_be_overridden(held):
    ledger, account, receipt, _ = held
    ledger.bind_provider_request(receipt.reservation, "a" * 64)
    with pytest.raises(BudgetError, match="broker_receipt_request_mismatch"):
        accept(ledger, receipt)
    assert ledger.totals(account) == (90, 90)


def test_broker_send_is_single_use_and_requires_current_lease(tmp_path):
    store, ledger, account, attempt, rates, grant, _ = launch(tmp_path)
    first = ledger.reserve(account, rates, 20, 5, attempt=attempt, approval=grant)
    second = ledger.reserve(account, rates, 20, 5, attempt=attempt, approval=grant)
    ledger.authorize_broker_send(first, account, attempt, grant.key)
    with pytest.raises(BudgetError, match="broker_send_already_authorized"):
        ledger.authorize_broker_send(first, account, attempt, grant.key)
    with store.connect() as db:
        db.execute("UPDATE attempts SET lease_until=0 WHERE job_id=?", (account.job,))
    with pytest.raises(BudgetError, match="attempt_inactive"):
        ledger.authorize_broker_send(second, account, attempt, grant.key)
    assert ledger.totals(account) == (90, 90)


def test_expired_grant_prevents_broker_send_after_reserve(tmp_path):
    store, ledger, account, attempt, rates, grant, _ = launch(tmp_path)
    key = ledger.reserve(account, rates, 20, 5, attempt=attempt, approval=grant)
    with store.connect() as db:
        db.execute("UPDATE approvals SET expires=0 WHERE id=?", (grant.key,))
    with pytest.raises(BudgetError, match="model_approval_unavailable"):
        ledger.authorize_broker_send(key, account, attempt, grant.key)
    assert ledger.totals(account) == (45, 45)


def test_even_authentic_receipt_requires_durable_send_fence(tmp_path):
    _, ledger, account, attempt, rates, grant, _ = launch(tmp_path)
    key = ledger.reserve(account, rates, 20, 5, attempt=attempt, approval=grant)
    receipt = UsageReceipt(
        reservation=key,
        tenant=account.tenant,
        job=account.job,
        run=account.run,
        attempt=attempt.number,
        approval=grant.key,
        provider=rates.provider,
        model=rates.model,
        rate_version=rates.version,
        project="project-fixture",
        upstream_id="req-fixture",
        input_tokens=4,
        output_tokens=2,
    )
    with pytest.raises(BudgetError, match="broker_send_not_authorized"):
        accept(ledger, receipt)
    assert ledger.totals(account) == (45, 45)


@pytest.mark.parametrize("settlement", ["ordinary", "operator"])
def test_broker_hold_cannot_settle_through_unsigned_paths(held, settlement):
    ledger, account, receipt, _ = held
    with pytest.raises(BudgetError, match="authenticated_broker_usage_required"):
        if settlement == "ordinary":
            ledger.settle(receipt.reservation, input_tokens=0, output_tokens=0)
        else:
            ledger.reconcile(
                receipt.reservation,
                account,
                actor="operator",
                receipt_sha256="a" * 64,
                input_tokens=0,
                output_tokens=0,
            )
    assert ledger.totals(account) == (90, 90)
