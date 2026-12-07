from concurrent.futures import ThreadPoolExecutor

import pytest

from src.control_plane.budget import Account, BudgetError, BudgetLedger, RateCard
from src.control_plane.deep_scan import DeepScanStore, consolidate
from src.control_plane.models import JobRequest, State


def test_three_fixed_members_and_atomic_cancel(tmp_path):
    store = DeepScanStore(str(tmp_path / "deep.sqlite3"))
    request = JobRequest(target_url="http://127.0.0.1:8001", journey="cart", authorized=True)
    scan = store.launch("team-a", request, cap=50)
    assert [task.job.request.journey for task in scan.tasks] == ["cart"] * 3
    assert len({task.job.id for task in scan.tasks}) == 3
    with pytest.raises(KeyError):
        store.read("team-b", scan.id)
    with pytest.raises(ValueError, match="scan_already_active"):
        store.launch("team-b", request, cap=50)
    first = store.claim("worker")
    assert first is not None
    assert set(store.cancel_scan("team-a", scan.id)) == {task.job.id for task in scan.tasks}
    assert all(task.job.state == State.CANCELLED for task in store.read("team-a", scan.id).tasks)
    assert store.claim("worker") is None
    assert store.cancel_scan("team-a", scan.id) == []


def test_shared_cap_includes_concurrent_holds_and_total_includes_previous_scans(tmp_path):
    ledger = BudgetLedger(str(tmp_path / "ledger.sqlite3"))
    ledger.configure_total_cap(130)
    rate = RateCard("mock", "test", "1", 1, 1)
    accounts = [Account("team", f"agent-{n}", "scan") for n in range(3)]
    for account in accounts:
        ledger.configure(account, job_cap=100, run_cap=80)

    def reserve(account):
        try:
            return ledger.reserve(account, rate, 30, 10)
        except BudgetError as error:
            return str(error)

    with ThreadPoolExecutor(3) as workers:
        results = list(workers.map(reserve, accounts))
    assert results.count("run_budget_insufficient") == 1
    ledger.mark_sent(next(value for value in results if value != "run_budget_insufficient"))
    other = Account("other-team", "other-job", "other-scan")
    reopened = BudgetLedger(ledger.path)
    reopened.configure(other, job_cap=100, run_cap=80)
    with pytest.raises(BudgetError, match="total_budget_insufficient"):
        reopened.reserve(other, rate, 50, 10)


def test_consolidation_uses_operands_and_verified_observation_with_full_attribution():
    finding = {
        "journey": "cart",
        "oracle_id": "cart.total_reflects_quantity",
        "finding_id": "f1",
        "assertion": {"property": "cart.line_total", "item": "Mug", "quantity": 2},
        "expected": "24.00",
        "observed": "12.00",
        "verifier_evidence": [{"path": "a.png"}],
        "detector_evidence": [{"path": "detector.png"}],
    }
    explorer = {"verified": [finding], "invalid_findings": [{"finding_id": "bad"}]}
    challenger = {
        "verified": [
            finding | {"title": "different wording", "verifier_evidence": [{"path": "b.png"}]},
            finding | {"assertion": finding["assertion"] | {"item": "Notebook"}},
            finding | {"observed": "18.00"},
        ],
        "unresolved": [{"reason": "inconclusive"}, {"reason": "not_reproduced"}],
    }
    summary = consolidate([("Explorer", "a", explorer), ("Challenger", "b", challenger)])
    assert summary["duplicate_count"] == 1
    assert len(summary["verified"]) == 3
    assert [source["agent"] for source in summary["verified"][0]["sources"]] == [
        "Explorer",
        "Challenger",
    ]
    assert summary["verified"][0]["sources"][1]["finding"]["verifier_evidence"] == [
        {"path": "b.png"}
    ]
    assert len(summary["rejected"]) == 2
    assert len(summary["unresolved"]) == 1


def test_launcher_requires_two_explicit_deep_scan_caps():
    from scripts.start_local import _args

    with pytest.raises(SystemExit):
        _args(["--deep-scan-cap-usd", "0.50"])
    with pytest.raises(SystemExit):
        _args(["--ai-model", "--deep-scan-cap-usd", "0.50"])
    args = _args(
        [
            "--ai-model",
            "--deep-scan-cap-usd",
            "0.50",
            "--deep-scan-total-cap-usd",
            "1.00",
        ]
    )
    assert (str(args.deep_scan_cap_usd), str(args.deep_scan_total_cap_usd)) == ("0.50", "1.00")


def test_historical_scan_keeps_neutral_labels_when_new_roles_are_introduced(tmp_path):
    store = DeepScanStore(str(tmp_path / "legacy.sqlite3"))
    request = JobRequest(target_url="http://127.0.0.1:8001", journey="cart", authorized=True)
    historical = store.launch("team-a", request, cap=50)
    assert store.cancel_scan("team-a", historical.id)
    # Restore the previous release's schema with its persisted batch and jobs intact.
    with store.connect() as db:
        if any(
            row["name"] == "perspective_version"
            for row in db.execute("PRAGMA table_info(deep_scans)")
        ):
            db.execute("ALTER TABLE deep_scans DROP COLUMN perspective_version")

    upgraded = DeepScanStore(store.path)
    past = upgraded.read("team-a", historical.id)
    assert [upgraded.agent_for(task.job.id).name for task in past.tasks] == [
        "Independent Tester 1",
        "Independent Tester 2",
        "Independent Tester 3",
    ]
    scan = upgraded.launch("team-a", request, cap=50)
    assert [upgraded.agent_for(task.job.id).name for task in scan.tasks] == [
        "Explorer",
        "Challenger",
        "Inspector",
    ]


@pytest.mark.parametrize(
    ("journey", "priorities"),
    [
        ("login", ("valid sign-in", "invalid credentials", "through sign-out")),
        ("search", ("matching products", "blank and unmatched", "letter case")),
        ("cart", ("add an item", "empty cart and invalid quantities", "across navigation")),
    ],
)
def test_role_objectives_prioritize_distinct_behaviors_on_every_journey(
    tmp_path,
    journey,
    priorities,
):
    from benchmark.shop.controls import SHOP_CONTROLS
    from src.control_plane.deep_scan_worker import DeepScanWorker
    from src.harnesses.live_openai import LiveOpenAIModel

    path = tmp_path / "key"
    path.write_text("fixture-provider-key-no-live-access")
    path.chmod(0o600)
    origin = "http://127.0.0.1:8001"
    store = DeepScanStore(str(tmp_path / "deep.sqlite3"))
    detector = DeepScanWorker(
        "local-test",
        store=store,
        ledger=BudgetLedger(store.path),
        model=LiveOpenAIModel(path),
        origin=origin,
        artifacts=tmp_path,
    )
    store.launch(
        "team-a", JobRequest(target_url=origin, journey=journey, authorized=True), cap=500_000
    )
    responsibilities = ("Functional Testing", "Edge Case Testing", "Consistency Testing")
    for index, priority in enumerate(priorities):
        job = store.claim("local-test")
        assert job is not None
        spec = detector._journey(job)
        assert spec.journey == journey
        assert set(spec.controls) == set(SHOP_CONTROLS[journey])
        assert responsibilities[index] in spec.objective
        assert priority in spec.objective
        assert all(other not in spec.objective for other in priorities if other != priority)
        assert "cite its evidence action" in spec.objective
