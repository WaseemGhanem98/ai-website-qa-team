"""The AI-model executor for the matched evaluation, with the provider mocked.

Every test replaces OpenAI with httpx.MockTransport. Nothing reaches the network, and the
shop, gateway, verifier and gate are the real ones on loopback.
"""

from pathlib import Path

import httpx
import pytest

from benchmark.shop.manifest import Scenario
from src.control_plane.process_worker import ProcessWorker
from src.evaluation.model_session import JourneyRecord, SpendCapWatch, model_shop, process_worker
from src.evaluation.runner import Budget, WorkerAssignment
from src.harnesses.live_shop import live_factory
from tests.harnesses.test_live_model import CART, key_file, provider

SEEDED = Scenario(id="seeded", defects=("cart.total_ignores_quantity",))
CLEAN = Scenario(id="clean", defects=())


def mocked(tmp_path: Path, script, sent: list[dict]):
    """An in-process live worker whose provider is a script, for tests and the dry run."""
    key = key_file(tmp_path)

    def worker(origin: str, artifacts: Path, ledger: str, job_cap: int, run_cap: int):
        return live_factory(
            origin=origin,
            artifacts=str(artifacts),
            key_file=str(key),
            ledger=ledger,
            job_cap_microusd=str(job_cap),
            run_cap_microusd=str(run_cap),
            transport=provider(script, sent),
        )

    return worker


def assignment(journeys, cost_microusd, trial="t1"):
    return WorkerAssignment(
        trial, 0, 7, journeys, Budget(500, 1_000_000, 100_000, cost_microusd, 120), None
    )


async def test_a_model_worker_runs_its_journey_and_reports_the_ledger_spend(tmp_path):
    sent: list[dict] = []
    log: list[JourneyRecord] = []
    prepare = model_shop(
        tmp_path / "scratch",
        ledger=tmp_path / "ledger.sqlite3",
        run_cap_microusd=2_000_000,
        worker=mocked(tmp_path, CART, sent),
        log=log,
    )
    async with prepare(SEEDED) as execute:
        receipt = await execute(assignment(("cart",), 250_000))

    assert receipt.outcome == "completed"
    assert receipt.objectives == ("cart",)
    (report,) = receipt.reports
    assert [item["oracle_id"] for item in report["verified"]] == ["cart.total_reflects_quantity"]
    # Four calls of 900 input and 20 output tokens at 1 and 5 micro-USD per token.
    assert (receipt.cost_microusd, receipt.uncertain_microusd) == (4 * 1000, 0)
    assert (receipt.input_tokens, receipt.output_tokens) == (3600, 80)
    assert receipt.actions > 0
    assert receipt.detector_label is None  # a model, not the scripted detector
    assert len(sent) == 4
    (record,) = log
    assert (record.trial_id, record.slot, record.journey) == ("t1", 0, "cart")
    assert (record.state, record.outcome, record.failure) == ("COMPLETED", "bug_candidate", None)
    assert record.candidates == 1
    assert record.verified == ("cart.total_reflects_quantity",)
    assert len(record.claims) == 1
    assert (record.settled_microusd, record.uncertain_microusd, record.requests) == (4000, 0, 4)
    assert not list((tmp_path / "scratch").glob("*"))


async def test_a_later_journey_gets_only_what_the_worker_has_left(tmp_path):
    # The worker's share is 46,000. Cart's four calls settle 4,000 and leave 42,000, less
    # than the 42,240 one call reserves, so search is refused before any request is sent.
    sent: list[dict] = []
    log: list[JourneyRecord] = []
    prepare = model_shop(
        tmp_path / "scratch",
        ledger=tmp_path / "ledger.sqlite3",
        run_cap_microusd=2_000_000,
        worker=mocked(tmp_path, CART, sent),
        log=log,
    )
    async with prepare(CLEAN) as execute:
        receipt = await execute(assignment(("cart", "search"), 46_000))

    assert len(sent) == 4
    assert receipt.outcome == "completed"
    assert receipt.objectives == ("cart",)  # the failed journey is not scored
    assert receipt.cost_microusd + receipt.uncertain_microusd <= 46_000
    cart, search = log
    assert (cart.journey, cart.state, cart.candidates, cart.verified) == (
        "cart",
        "COMPLETED",
        1,
        (),
    )
    assert (search.journey, search.state, search.requests) == ("search", "FAILED", 0)
    assert search.failure == "cost_budget_exhausted"  # the harness refuses before sending


async def test_an_unanswered_request_keeps_its_hold_against_later_journeys(tmp_path):
    # The first Cart request is sent and never answered, so its 42,240 hold stays charged.
    # With a 60,000 share that leaves 17,760, less than one reservation: Search is refused
    # before it sends anything.
    sent: list[str] = []

    def unreachable(request: httpx.Request) -> httpx.Response:
        sent.append(str(request.url))
        raise httpx.ConnectError("provider unreachable", request=request)

    key = key_file(tmp_path)

    def worker(origin: str, artifacts: Path, ledger: str, job_cap: int, run_cap: int):
        return live_factory(
            origin=origin,
            artifacts=str(artifacts),
            key_file=str(key),
            ledger=ledger,
            job_cap_microusd=str(job_cap),
            run_cap_microusd=str(run_cap),
            transport=httpx.MockTransport(unreachable),
        )

    log: list[JourneyRecord] = []
    prepare = model_shop(
        tmp_path / "scratch",
        ledger=tmp_path / "ledger.sqlite3",
        run_cap_microusd=2_000_000,
        worker=worker,
        log=log,
    )
    async with prepare(CLEAN) as execute:
        receipt = await execute(assignment(("cart", "search"), 60_000))

    assert len(sent) == 1
    assert receipt.outcome == "behavioral_failure"
    assert (receipt.cost_microusd, receipt.uncertain_microusd) == (0, 42_240)
    cart, search = log
    assert (cart.requests, cart.uncertain_microusd) == (1, 42_240)
    assert (search.requests, search.failure) == (0, "cost_budget_exhausted")


async def test_a_worker_with_no_completed_journey_is_a_behavioral_failure(tmp_path):
    sent: list[dict] = []
    log: list[JourneyRecord] = []
    prepare = model_shop(
        tmp_path / "scratch",
        ledger=tmp_path / "ledger.sqlite3",
        run_cap_microusd=2_000_000,
        worker=mocked(tmp_path, CART, sent),
        log=log,
    )
    async with prepare(CLEAN) as execute:
        receipt = await execute(assignment(("cart",), 42_000))
    assert receipt.outcome == "behavioral_failure"
    assert (receipt.objectives, receipt.reports, receipt.cost_microusd) == ((), (), 0)
    assert sent == []
    assert [(r.journey, r.failure) for r in log] == [("cart", "cost_budget_exhausted")]


async def test_the_model_executor_does_not_emit_a_fixed_claim(tmp_path):
    prepare = model_shop(
        tmp_path / "scratch",
        ledger=tmp_path / "ledger.sqlite3",
        run_cap_microusd=2_000_000,
        worker=mocked(tmp_path, CART, []),
        log=[],
    )
    task = WorkerAssignment(
        "t1", 0, 7, ("cart",), Budget(500, 0, 0, 250_000, 60), "Something looks wrong."
    )
    async with prepare(CLEAN) as execute:
        with pytest.raises(ValueError, match="model_does_not_emit_fixed_claim"):
            await execute(task)


def test_the_paid_worker_runs_in_its_own_process_with_the_key_path_not_the_key(tmp_path):
    key = key_file(tmp_path)
    worker = process_worker(key)(
        "http://127.0.0.1:8001", tmp_path / "detector", str(tmp_path / "ledger"), 120_000, 9_000_000
    )
    assert isinstance(worker, ProcessWorker)
    assert worker.factory == "src.harnesses.live_shop:live_factory"
    assert worker.config == {
        "origin": "http://127.0.0.1:8001",
        "artifacts": str(tmp_path / "detector"),
        "key_file": str(key),
        "ledger": str(tmp_path / "ledger"),
        "job_cap_microusd": "120000",
        "run_cap_microusd": "9000000",
    }
    assert key.read_text().strip() not in str(worker.config)


def test_the_isolated_worker_gets_a_supervisor_side_model_and_no_key_path(tmp_path):
    from src.control_plane.isolated_team import IsolatedEvaluationWorker
    from src.control_plane.store import Store
    from src.evaluation.model_session import Isolated, isolated_worker
    from src.harnesses.live_openai import LiveOpenAIModel

    key = key_file(tmp_path)
    factory = isolated_worker(LiveOpenAIModel(key))
    assert isinstance(factory, Isolated)
    worker = factory.build(
        Store(str(tmp_path / "queue.sqlite3")),
        "http://127.0.0.1:8001",
        tmp_path / "detector",
        str(tmp_path / "ledger"),
        120_000,
        9_000_000,
    )
    assert isinstance(worker, IsolatedEvaluationWorker)
    assert worker.name == "isolated-ai-model"
    assert worker.factory == "src.harnesses.detector_entry:main"
    assert worker.config == {}
    assert str(key) not in repr(vars(worker))  # the key file path; the launch tests cover the key


@pytest.mark.parametrize("journey", ["login", "search", "cart"])
def test_the_isolated_worker_on_assertion_credit_offers_its_journeys_properties(tmp_path, journey):
    from src.control_plane.models import JobRequest
    from src.control_plane.store import Store
    from src.evaluation.model_session import isolated_worker
    from src.harnesses.live_openai import LiveOpenAIModel
    from src.harnesses.live_shop import property_offers

    origin = "http://127.0.0.1:8001"
    store = Store(str(tmp_path / "queue.sqlite3"))
    job = store.create(
        JobRequest(target_url=origin, authorized=True, journey=journey, timeout_seconds=120)
    ).model_copy(update={"attempt": 1})  # as the worker sees it once claimed
    model = LiveOpenAIModel(key_file(tmp_path))
    built = {}
    for basis in ("journey_oracle", "replay_assertion"):
        factory = isolated_worker(model, basis)
        assert factory.credit_basis == basis
        worker = factory.build(store, origin, tmp_path / "d", str(tmp_path / "l"), 1, 1)
        built[basis] = worker._journey(job).assertions
    assert built == {"journey_oracle": (), "replay_assertion": property_offers(journey)}


def test_model_shop_refuses_an_isolated_worker_on_another_credit_basis(tmp_path):
    from src.evaluation.model_session import isolated_worker
    from src.harnesses.live_openai import LiveOpenAIModel

    model = LiveOpenAIModel(key_file(tmp_path))
    for worker_basis, shop_basis in (
        ("journey_oracle", "replay_assertion"),
        ("replay_assertion", "journey_oracle"),
    ):
        with pytest.raises(ValueError, match="credit_basis_mismatch"):
            model_shop(
                tmp_path / "scratch",
                ledger=tmp_path / "ledger.sqlite3",
                run_cap_microusd=1_000_000,
                worker=isolated_worker(model, worker_basis),
                log=[],
                credit_basis=shop_basis,
            )


async def test_a_refusal_at_the_run_cap_is_flagged_for_the_runner(tmp_path):
    # The worker's share is ample, the run's cap is not. Cart's four calls settle 4,000 of
    # the run's 46,000, leaving 42,000: less than the 42,240 one call reserves, so Search is
    # refused by the run cap, and the worker stops there.
    sent: list[dict] = []
    log: list[JourneyRecord] = []
    watch = SpendCapWatch()
    prepare = model_shop(
        tmp_path / "scratch",
        ledger=tmp_path / "ledger.sqlite3",
        run_cap_microusd=46_000,
        worker=mocked(tmp_path, CART, sent),
        log=log,
        watch=watch,
    )
    async with prepare(CLEAN) as execute:
        await execute(assignment(("cart", "search", "login"), 1_000_000))

    assert watch.hit is True
    assert len(sent) == 4
    assert [(r.journey, r.state) for r in log] == [("cart", "COMPLETED"), ("search", "FAILED")]
    assert log[1].failure == "run_budget_insufficient"


async def test_a_sibling_settling_after_the_refusal_does_not_hide_it(tmp_path, monkeypatch):
    # A sibling worker's 42,240 hold leaves the run 37,760, so this worker's first call is
    # refused by the run, while its own 50,000 share had room. The sibling then settles far
    # below its hold, before anyone looks at the totals. The refusal must still count.
    import src.evaluation.model_session as session
    from src.control_plane.budget import Account, BudgetLedger
    from src.harnesses.live_openai import LiveOpenAIModel
    from src.harnesses.live_shop import TENANT

    path = tmp_path / "ledger.sqlite3"
    run_cap = 80_000
    sibling = Account(TENANT, "sibling", f"live-{run_cap}")
    BudgetLedger(str(path)).configure(sibling, job_cap=run_cap, run_cap=run_cap)
    hold = BudgetLedger(str(path)).reserve(sibling, LiveOpenAIModel.rate_card, 32_000, 2_048)
    journey = session._journey

    async def then_settle(*args, **kwargs):
        job = await journey(*args, **kwargs)
        ledger = BudgetLedger(str(path))
        ledger.mark_sent(hold)
        ledger.settle(hold, input_tokens=10, output_tokens=1)
        return job

    monkeypatch.setattr(session, "_journey", then_settle)
    watch = SpendCapWatch()
    prepare = model_shop(
        tmp_path / "scratch",
        ledger=path,
        run_cap_microusd=run_cap,
        worker=mocked(tmp_path, CART, []),
        log=[],
        watch=watch,
    )
    async with prepare(CLEAN) as execute:
        await execute(assignment(("cart",), 50_000))
    assert watch.hit is True


async def test_a_job_whose_cap_is_the_run_cap_halts_when_it_runs_out(tmp_path):
    # The worker's share is above the run cap, so the job's cap is the run cap itself. Its
    # own harness stops at the third call (2,000 + 42,240 > 44,000): the run is spent too.
    sent: list[dict] = []
    log: list[JourneyRecord] = []
    watch = SpendCapWatch()
    prepare = model_shop(
        tmp_path / "scratch",
        ledger=tmp_path / "ledger.sqlite3",
        run_cap_microusd=44_000,
        worker=mocked(tmp_path, CART, sent),
        log=log,
        watch=watch,
    )
    async with prepare(CLEAN) as execute:
        await execute(assignment(("cart", "search"), 1_000_000))
    assert len(sent) == 2
    assert [(r.journey, r.failure) for r in log] == [("cart", "cost_budget_exhausted")]
    assert watch.hit is True


async def test_a_refusal_within_the_workers_own_share_is_not_a_run_cap_halt(tmp_path):
    sent: list[dict] = []
    watch = SpendCapWatch()
    prepare = model_shop(
        tmp_path / "scratch",
        ledger=tmp_path / "ledger.sqlite3",
        run_cap_microusd=2_000_000,
        worker=mocked(tmp_path, CART, sent),
        log=[],
        watch=watch,
    )
    async with prepare(CLEAN) as execute:
        await execute(assignment(("cart", "search"), 46_000))
    assert watch.hit is False


async def test_the_verifier_runs_on_the_credit_basis_it_is_given(tmp_path):
    prepare = model_shop(
        tmp_path / "scratch",
        ledger=tmp_path / "ledger.sqlite3",
        run_cap_microusd=2_000_000,
        worker=mocked(tmp_path, CART, []),
        log=[],
        credit_basis="replay_assertion",
    )
    async with prepare(SEEDED) as execute:
        receipt = await execute(assignment(("cart",), 250_000))
    (report,) = receipt.reports
    assert report["credit_basis"] == "replay_assertion"
    # This script's finding names no assertion, so nothing is credited on this basis.
    assert report["verified"] == []


# Per-finding receipts (Study 3, gap G5). The provider is a script; the shop, gateway,
# verifier, gate and service are real.

_ASSERT_TOTAL = (
    "report_assertion",
    {
        "evidence_action": 3,
        "property": "cart.line_quantity_total",
        "item": "Ceramic Mug",
        "quantity": 2,
    },
)
_ASSERT_DECOY = (
    "report_assertion",
    {"evidence_action": 3, "property": "cart.prices_match_catalog"},
)
_SEARCH_EMPTY = [
    ("activate", {"control": "search_mug"}),
    ("report_assertion", {"evidence_action": 1, "property": "search.empty_query_prompts"}),
]


class _Forged:
    """A detector that replaces its finding's evidence reference with one of its own."""

    def __init__(self, worker):
        self.worker = worker
        self.name = worker.name

    async def start(self, task):
        result = await self.worker.start(task)
        findings = [f.model_copy(update={"evidence_ref": "forged.png"}) for f in result.findings]
        return result.model_copy(update={"findings": findings})

    async def status(self, job_id):
        return await self.worker.status(job_id)

    async def cancel(self, job_id):
        await self.worker.cancel(job_id)

    async def resume(self, job_id):
        await self.worker.resume(job_id)


def _replay_worker(tmp_path: Path, script, *, forged: bool = False):
    key = key_file(tmp_path)

    def worker(origin: str, artifacts: Path, ledger: str, job_cap: int, run_cap: int):
        built = live_factory(
            origin=origin,
            artifacts=str(artifacts),
            key_file=str(key),
            ledger=ledger,
            job_cap_microusd=str(job_cap),
            run_cap_microusd=str(run_cap),
            transport=provider(script, []),
            credit_basis="replay_assertion",
        )
        return _Forged(built) if forged else built

    return worker


_TOTAL = [*CART[:-1], _ASSERT_TOTAL]


@pytest.mark.parametrize(
    ("scenario", "journey", "script", "forged", "expected"),
    [
        (SEEDED, "cart", _TOTAL, False, ("cart.line_quantity_total", False, "reproduced", None)),
        (CLEAN, "cart", _TOTAL, False, ("cart.line_quantity_total", False, "not_reproduced", None)),
        (
            CLEAN,
            "cart",
            [*CART[:-1], _ASSERT_DECOY],
            False,
            ("cart.prices_match_catalog", True, "not_reproduced", None),
        ),
        (
            CLEAN,
            "search",
            _SEARCH_EMPTY,
            False,
            ("search.empty_query_prompts", False, "inconclusive", "subject_mismatch"),
        ),
        (
            SEEDED,
            "cart",
            _TOTAL,
            True,
            ("cart.line_quantity_total", False, "invalid", "malformed_evidence_ref"),
        ),
    ],
    ids=["credited", "not-reproduced", "decoy", "inconclusive", "invalid"],
)
async def test_each_finding_records_its_property_decoy_verdict_and_reason(
    tmp_path, scenario, journey, script, forged, expected
):
    log: list[JourneyRecord] = []
    prepare = model_shop(
        tmp_path / "scratch",
        ledger=tmp_path / "ledger.sqlite3",
        run_cap_microusd=2_000_000,
        worker=_replay_worker(tmp_path, script, forged=forged),
        log=log,
        credit_basis="replay_assertion",
    )
    async with prepare(scenario) as execute:
        receipt = await execute(assignment((journey,), 250_000))
    (record,) = log
    assert record.failure is None
    (finding,) = record.findings
    assert (finding.property, finding.decoy, finding.verdict, finding.reason) == expected
    assert finding.claim.startswith("[untrusted detector claim]")
    # The decoy flag is the trusted side's: the stored report never carries it.
    (report,) = receipt.reports
    assert "decoy" not in {key for item in report["unresolved"] for key in item}
    assert all("decoy" not in item for item in report["invalid_findings"])
