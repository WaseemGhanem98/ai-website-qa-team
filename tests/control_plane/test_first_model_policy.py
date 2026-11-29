import pytest

from src.control_plane.budget import Account, BudgetError, BudgetLedger, RateCard
from src.control_plane.escalation import Escalations
from src.control_plane.model_run import ModelRunApproval, ModelRunPolicy
from src.control_plane.models import JobRequest
from src.control_plane.store import Store


def launch(tmp_path):
    path = str(tmp_path / "queue.sqlite3")
    store = Store(path)
    job = store.create(JobRequest(target_url="http://127.0.0.1:8001", authorized=True))
    _, attempt = store.claim_attempt("isolated-cart", lease_seconds=30)
    account = Account("test", job.id, "fixed-run")
    ledger = BudgetLedger(path)
    ledger.configure(account, job_cap=120, run_cap=120)
    rates = RateCard("openai", "synthetic", "test", 2, 1)
    policy = ModelRunPolicy(max_requests=2, timeout_seconds=15, cap_microusd=120)
    approvals = Escalations(path, require_live_attempt=True)
    key = approvals.request(policy.scope(account, attempt, rates, 20, 5), ttl_seconds=20)
    approvals.decide(key, tenant=account.tenant, actor="operator", decision="approved")
    return store, ledger, account, attempt, rates, ModelRunApproval(key, policy), approvals


def test_run_grant_binds_scope_and_count_to_durable_holds(tmp_path):
    _, ledger, account, attempt, rates, grant, approvals = launch(tmp_path)
    with pytest.raises(BudgetError, match="model_approval_scope_mismatch"):
        ledger.reserve(account, rates, 21, 5, attempt=attempt, approval=grant)
    for _ in range(2):
        key = ledger.reserve(account, rates, 20, 5, attempt=attempt, approval=grant)
        ledger.settle(key, input_tokens=2, output_tokens=1)
    with pytest.raises(BudgetError, match="model_request_limit"):
        ledger.reserve(account, rates, 20, 5, attempt=attempt, approval=grant)
    assert ledger.totals(account) == (10, 10)
    assert [row.event for row in approvals.history(grant.key, tenant=account.tenant)] == [
        "requested",
        "approved",
        "consumed",
    ]


@pytest.mark.parametrize("expire_after_first", [False, True])
def test_expired_grant_denies_before_reservation(tmp_path, expire_after_first):
    store, ledger, account, attempt, rates, grant, _ = launch(tmp_path)
    if expire_after_first:
        ledger.reserve(account, rates, 20, 5, attempt=attempt, approval=grant)
    with store.connect() as db:
        db.execute("UPDATE approvals SET expires=0 WHERE id=?", (grant.key,))
    with pytest.raises(BudgetError, match="model_approval_unavailable"):
        ledger.reserve(account, rates, 20, 5, attempt=attempt, approval=grant)
    assert ledger.totals(account) == (45 if expire_after_first else 0,) * 2


def test_reconciliation_requires_complete_scoped_usage_and_keeps_audit(tmp_path):
    _, ledger, account, attempt, rates, grant, _ = launch(tmp_path)
    key = ledger.reserve(account, rates, 20, 5, attempt=attempt, approval=grant)
    with pytest.raises(BudgetError, match="reconciliation_incomplete"):
        ledger.reconcile(
            key,
            account,
            actor="operator",
            receipt_sha256="a" * 64,
            input_tokens=3,
            output_tokens=None,
        )
    with pytest.raises(BudgetError, match="reconciliation_scope_mismatch"):
        ledger.reconcile(
            key,
            Account("another", account.job, account.run),
            actor="operator",
            receipt_sha256="a" * 64,
            input_tokens=3,
            output_tokens=2,
        )
    assert BudgetLedger(ledger.path).totals(account) == (45, 45)
    assert (
        ledger.reconcile(
            key, account, actor="operator", receipt_sha256="a" * 64, input_tokens=3, output_tokens=2
        )
        == 8
    )
    assert ledger.reconciliation(key) == ("operator", "a" * 64)
    with pytest.raises(BudgetError, match="invalid_reservation_transition"):
        ledger.reconcile(
            key, account, actor="operator", receipt_sha256="b" * 64, input_tokens=1, output_tokens=1
        )


def test_model_requester_cannot_approve_its_own_grant(tmp_path):
    from src.control_plane.escalation import ApprovalError

    _, _, account, attempt, rates, grant, approvals = launch(tmp_path)
    key = approvals.request(grant.policy.scope(account, attempt, rates, 20, 5), ttl_seconds=10)
    with pytest.raises(ApprovalError, match="requester_cannot_approve"):
        approvals.decide(key, tenant=account.tenant, actor=attempt.worker, decision="approved")


def test_receipt_digest_cannot_settle_two_reservations_after_restart(tmp_path):
    _, ledger, account, attempt, rates, grant, _ = launch(tmp_path)
    first = ledger.reserve(account, rates, 20, 5, attempt=attempt, approval=grant)
    second = ledger.reserve(account, rates, 20, 5, attempt=attempt, approval=grant)
    receipt = "a" * 64
    assert (
        ledger.reconcile(
            first,
            account,
            actor="operator",
            receipt_sha256=receipt,
            input_tokens=3,
            output_tokens=2,
        )
        == 8
    )

    reopened = BudgetLedger(ledger.path)
    with pytest.raises(BudgetError, match="reconciliation_receipt_replayed"):
        reopened.reconcile(
            second,
            account,
            actor="operator",
            receipt_sha256=receipt,
            input_tokens=3,
            output_tokens=2,
        )
    assert reopened.state(second) == "uncertain"
    assert reopened.reconciliation(second) == (None, None)
    assert reopened.totals(account) == (53, 53)


def test_concurrent_reconciliation_has_one_winner_per_receipt(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    _, ledger, account, attempt, rates, grant, _ = launch(tmp_path)
    keys = [
        ledger.reserve(account, rates, 20, 5, attempt=attempt, approval=grant) for _ in range(2)
    ]

    def reconcile(key):
        try:
            return ledger.reconcile(
                key,
                account,
                actor="operator",
                receipt_sha256="b" * 64,
                input_tokens=3,
                output_tokens=2,
            )
        except BudgetError as error:
            return str(error)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(reconcile, keys))
    assert results.count(8) == 1
    assert results.count("reconciliation_receipt_replayed") == 1
    assert sorted(ledger.state(key) for key in keys) == ["settled", "uncertain"]
    assert ledger.totals(account) == (53, 53)
