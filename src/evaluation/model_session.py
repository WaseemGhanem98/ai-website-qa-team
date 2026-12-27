"""Run the AI-model detector on fresh loopback shops for the matched evaluation.

Each worker in a trial gets its own shop, database, artifacts, verifier and signing key, as
the deterministic arms do (`shop_session`). The difference is the detector: the team harness
driven by a real model (`src.harnesses.live_shop`), every call reserved in a durable ledger
before it is sent.

A worker runs its journeys one after another. Each journey's job cap is what the worker's
share has left, so a width-one worker and three specialists spend from the same trial
total. Spend comes from the ledger, not from the model's own result, so failed and
unanswered calls are counted too.

`process_worker` runs the detector in a child process that reads the key file itself.
`isolated_worker` runs it under bubblewrap with no key at all: the model adapter stays in
this process, behind a broker that reserves each call before sending it (Linux only).

The trusted evaluator alone gets `log`: one record per journey, including the model's
claims, for the trusted-side analysis. Records carry no scenario identity; the caller joins
them to the scenario through the trial id. Keep anything written from them out of the
repository, as with the runner's trial receipts.
"""

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from benchmark.shop.app import create_shop
from benchmark.shop.assertions import SHOP_ASSERTIONS
from benchmark.shop.detector import SECRETS
from benchmark.shop.manifest import Scenario
from benchmark.shop.oracles import DECOY_ORACLES, SHOP_ORACLES
from scripts.loopback import serve_loopback
from src.browser.gateway import Scope
from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.engine import ControlPlane, Worker
from src.control_plane.evidence import read_attempt_actions
from src.control_plane.isolated_team import IsolatedEvaluationWorker
from src.control_plane.models import Job, JobRequest, Journey, State
from src.control_plane.process_worker import ProcessWorker
from src.control_plane.store import Store
from src.evaluation.runner import (
    DEFAULT_WORKER_LEASE_SECONDS,
    Executor,
    Prepare,
    WorkerAssignment,
    WorkerReceipt,
    check_worker_lease_seconds,
)
from src.harnesses.live_openai import DEFAULT_MODEL, LiveOpenAIModel
from src.harnesses.live_shop import TENANT
from src.verification.gate import Gate
from src.verification.models import CreditBasis
from src.verification.service import ReportStore, VerificationService
from src.verification.verifier import VerdictSigner, Verifier

# A model job's own deadline. The trial deadline still bounds the whole worker.
JOB_SECONDS = 120

# How each path says a call was refused for want of budget: the harness's own check of
# its job cap, or the ledger's check of the job's cap. The ledger names the run's cap apart.
_REFUSED = frozenset({"cost_budget_exhausted", "insufficient_budget"})
_RUN_REFUSED = "run_budget_insufficient"


@dataclass
class SpendCapWatch:
    """Set once the run's own cap refuses a model call. The runner reads it after each trial."""

    hit: bool = False


# (origin, artifacts, ledger, job cap, run cap) -> a worker for one journey's job.
type WorkerFactory = Callable[[str, Path, str, int, int], Worker]


@dataclass(frozen=True)
class FindingReceipt:
    """One finding of one journey, for the trusted side only.

    `verdict` is "reproduced" for a published finding, the gate's reason for an unresolved one
    (a verifier verdict such as "inconclusive", or a gate refusal), or "invalid" for one the
    service refused before verification. `reason` is the verifier's own reason, or why the
    service refused it. `decoy` and `oracle` are decided here, never shown to the detector.
    """

    finding_id: str
    property: str | None
    decoy: bool
    verdict: str
    reason: str | None
    oracle: str | None
    claim: str


@dataclass(frozen=True)
class JourneyRecord:
    """One journey of one worker, for the trusted side only."""

    trial_id: str
    slot: int
    journey: Journey
    state: str
    outcome: str | None
    failure: str | None
    candidates: int
    verified: tuple[str, ...]
    claims: tuple[str, ...]
    settled_microusd: int
    uncertain_microusd: int
    requests: int
    findings: tuple[FindingReceipt, ...] = ()


@dataclass(frozen=True)
class Isolated:
    """A factory for the isolated path. Its worker is bound to the worker's own job store,
    which its broker checks before and after every call and action:
    (store, origin, artifacts, ledger, job cap, run cap) -> a worker for one journey's job.
    `credit_basis` is the basis its broker offers properties for; `model_shop` checks it
    against the basis it verifies on."""

    build: Callable[[Store, str, Path, str, int, int], Worker]
    credit_basis: CreditBasis = "journey_oracle"


def isolated_worker(
    model: LiveOpenAIModel, credit_basis: CreditBasis = "journey_oracle"
) -> Isolated:
    """The isolated worker: the detector runs under bubblewrap with no key, no key path and
    no environment. Only `model`, built in this supervisor process, holds the key, and the
    broker reserves each of its calls in the run's ledger before sending it. Linux only.
    On `replay_assertion` the broker offers each journey's public properties."""

    def build(
        store: Store, origin: str, artifacts: Path, ledger: str, job_cap: int, run_cap: int
    ) -> Worker:
        return IsolatedEvaluationWorker(
            store=store,
            ledger=BudgetLedger(ledger),
            origin=origin,
            artifacts=artifacts,
            model=model,
            job_cap=job_cap,
            run_cap=run_cap,
            credit_basis=credit_basis,
        )

    return Isolated(build, credit_basis)


def process_worker(
    key_file: Path, credit_basis: CreditBasis = "journey_oracle", model: str = DEFAULT_MODEL
) -> WorkerFactory:
    """The paid worker: a child process that reads the key file itself. On
    `replay_assertion` its harness is offered each journey's public properties."""
    extra = {"credit_basis": str(credit_basis)} if credit_basis != "journey_oracle" else {}
    if model != DEFAULT_MODEL:
        extra["model"] = model

    def build(origin: str, artifacts: Path, ledger: str, job_cap: int, run_cap: int) -> Worker:
        return ProcessWorker(
            "ai-model",
            factory="src.harnesses.live_shop:live_factory",
            config={
                "origin": origin,
                "artifacts": str(artifacts),
                "key_file": str(key_file),
                "ledger": ledger,
                "job_cap_microusd": str(job_cap),
                "run_cap_microusd": str(run_cap),
                **extra,
            },
            artifacts=artifacts,
        )

    return build


def model_shop(
    scratch: Path,
    *,
    ledger: Path,
    run_cap_microusd: int,
    worker: WorkerFactory | Isolated,
    log: list[JourneyRecord],
    credit_basis: CreditBasis = "journey_oracle",
    watch: SpendCapWatch | None = None,
    worker_lease_seconds: float = DEFAULT_WORKER_LEASE_SECONDS,
) -> Prepare:
    """`credit_basis` "replay_assertion" verifies each finding's own public assertion
    (`benchmark.shop.assertions`) instead of every oracle of its journey."""
    if run_cap_microusd <= 0:
        raise ValueError("invalid_run_cap")
    check_worker_lease_seconds(worker_lease_seconds)
    # An isolated broker offering no properties could earn nothing on replay_assertion, and
    # one offering them would be scored on the other basis. Either way, refuse.
    if isinstance(worker, Isolated) and worker.credit_basis != credit_basis:
        raise ValueError("credit_basis_mismatch")
    scratch.mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def prepare(scenario: Scenario) -> AsyncIterator[Executor]:
        async def execute(task: WorkerAssignment) -> WorkerReceipt:
            if task.fixed_claim is not None:
                raise ValueError("model_does_not_emit_fixed_claim")
            with TemporaryDirectory(prefix="worker-", dir=scratch) as directory:
                return await _run(
                    task,
                    scenario,
                    Path(directory),
                    ledger,
                    run_cap_microusd,
                    worker,
                    log,
                    credit_basis,
                    watch if watch is not None else SpendCapWatch(),
                    worker_lease_seconds=worker_lease_seconds,
                )

        yield execute

    return prepare


async def _run(
    task: WorkerAssignment,
    scenario: Scenario,
    root: Path,
    ledger_path: Path,
    run_cap: int,
    worker: WorkerFactory | Isolated,
    log: list[JourneyRecord],
    credit_basis: CreditBasis,
    watch: SpendCapWatch,
    *,
    worker_lease_seconds: float,
) -> WorkerReceipt:
    ledger = BudgetLedger(str(ledger_path))
    shop = create_shop(frozenset(scenario.defects))
    with serve_loopback(shop.app) as target, serve_loopback(shop.admin) as admin:
        artifacts = root / "detector"
        database = str(root / "queue.sqlite3")
        store = Store(database)
        reports = ReportStore(database)

        async def reset() -> None:
            async with httpx.AsyncClient(
                trust_env=False, follow_redirects=False, timeout=5
            ) as client:
                (await client.post(f"{admin}/reset")).raise_for_status()

        signer = VerdictSigner.generate()
        service = VerificationService(
            reports=reports,
            gate=Gate(signer, credit_basis=credit_basis),
            verifier=Verifier(
                scope=Scope(origin=target),
                detector_artifacts=artifacts,
                verifier_artifacts=root / "verifier",
                secrets=SECRETS,
                oracles=SHOP_ORACLES,
                reset=reset,
                signer=signer,
                credit_basis=credit_basis,
                assertions=SHOP_ASSERTIONS if credit_basis == "replay_assertion" else None,
            ),
            artifacts=artifacts,
        )
        jobs: list[Job] = []
        spent = 0
        settled = uncertain = input_tokens = output_tokens = actions = 0
        for journey in task.journeys:
            left = task.budget.cost_microusd - spent
            # With nothing left, a cap of one micro-USD lets the ledger refuse the first call.
            cap = max(1, min(left, run_cap))
            job = await _journey(
                store,
                worker,
                journey,
                target,
                artifacts,
                str(ledger_path),
                cap,
                run_cap,
                reset,
                worker_lease_seconds=worker_lease_seconds,
            )
            account = Account(TENANT, job.id, f"live-{run_cap}")
            usage = ledger.job_usage(account)
            spent += usage.settled_microusd + usage.uncertain_microusd
            settled += usage.settled_microusd
            uncertain += usage.uncertain_microusd
            input_tokens += usage.input_tokens
            output_tokens += usage.output_tokens
            actions += _actions(artifacts, job)
            jobs.append(job)
            failure = _failure(artifacts, job)
            # The ledger named the run's cap, or this job's cap was the run's cap itself:
            # either way the run is spent. Decided from the refusal, not from totals read
            # later, which a sibling worker's settlement could have changed.
            if failure == _RUN_REFUSED or (failure in _REFUSED and cap == run_cap):
                watch.hit = True
                break
        await service.run_once()

    completed: list[tuple[Job, dict[str, object]]] = []
    for job, journey in zip(jobs, task.journeys[: len(jobs)], strict=True):
        report = reports.get(job.id, job.attempt) if job.state == State.COMPLETED else None
        if job.state == State.COMPLETED and report is None:
            raise RuntimeError("model_report_missing")
        verified = report["verified"] if report is not None else []
        unresolved = report["unresolved"] if report is not None else []
        assert isinstance(verified, list) and isinstance(unresolved, list)
        usage = ledger.job_usage(Account(TENANT, job.id, f"live-{run_cap}"))
        log.append(
            JourneyRecord(
                trial_id=task.trial_id,
                slot=task.slot,
                journey=journey,
                state=job.state.value,
                outcome=job.result.outcome if job.result is not None else None,
                failure=_failure(artifacts, job),
                candidates=len(verified) + len(unresolved),
                verified=tuple(str(item["oracle_id"]) for item in verified),
                claims=tuple(str(item["claim"]) for item in [*verified, *unresolved]),
                settled_microusd=usage.settled_microusd,
                uncertain_microusd=usage.uncertain_microusd,
                requests=usage.requests,
                findings=_receipts(report) if report is not None else (),
            )
        )
        if report is not None:
            completed.append((job, report))

    receipt = WorkerReceipt(
        "completed",
        objectives=tuple(job.request.journey for job, _ in completed),
        reports=tuple(report for _, report in completed),
        actions=actions,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_microusd=settled,
        uncertain_microusd=uncertain,
    )
    if any(job.error_code == "lease_expired" for job in jobs):
        return replace(receipt, outcome="infrastructure_failure")
    if completed:
        return receipt
    timed_out = any(job.state == State.TIMED_OUT for job in jobs)
    return replace(receipt, outcome="timeout" if timed_out else "behavioral_failure")


async def _journey(
    store: Store,
    worker: WorkerFactory | Isolated,
    journey: Journey,
    target: str,
    artifacts: Path,
    ledger: str,
    cap: int,
    run_cap: int,
    reset: Callable[[], Awaitable[None]],
    *,
    worker_lease_seconds: float,
) -> Job:
    await reset()
    job = store.create(
        JobRequest(target_url=target, authorized=True, journey=journey, timeout_seconds=JOB_SECONDS)
    )
    plane = ControlPlane(store, lease_seconds=worker_lease_seconds)
    plane.register(
        worker.build(store, target, artifacts, ledger, cap, run_cap)
        if isinstance(worker, Isolated)
        else worker(target, artifacts, ledger, cap, run_cap)
    )
    finished = await plane.process_one()
    if finished is None or finished.id != job.id:
        raise RuntimeError("model_job_lost")
    return finished


def _decoy(prop: object) -> bool:
    return (
        isinstance(prop, str)
        and prop in SHOP_ASSERTIONS.properties()
        and SHOP_ASSERTIONS.oracle_for(prop) in DECOY_ORACLES
    )


def _receipt(
    item: dict[str, object], verdict: str, reason: object, oracle: object
) -> FindingReceipt:
    prop = item.get("property")
    return FindingReceipt(
        finding_id=str(item["finding_id"]),
        property=prop if isinstance(prop, str) else None,
        decoy=_decoy(prop),
        verdict=verdict,
        reason=reason if isinstance(reason, str) else None,
        oracle=oracle if isinstance(oracle, str) and oracle else None,
        claim=str(item.get("claim", "")),
    )


def _receipts(report: dict[str, object]) -> tuple[FindingReceipt, ...]:
    """Every finding of a stored report: published, unresolved, then refused as invalid."""
    verified, unresolved = report.get("verified", []), report.get("unresolved", [])
    invalid = report.get("invalid_findings", [])
    assert isinstance(verified, list) and isinstance(unresolved, list)
    assert isinstance(invalid, list)
    return (
        *(_receipt(i, "reproduced", None, i.get("oracle_id")) for i in verified),
        *(_receipt(i, str(i["reason"]), i.get("verifier_reason"), None) for i in unresolved),
        *(_receipt(i, "invalid", i.get("reason"), None) for i in invalid),
    )


def _failure(artifacts: Path, job: Job) -> str | None:
    """The harness's own reason for a failed journey, else the job's error code."""
    if job.state == State.COMPLETED:
        return None
    trace = artifacts / job.id / str(job.attempt) / "agent.jsonl"
    try:
        lines = trace.read_text(encoding="utf-8").splitlines()
        last = json.loads(lines[-1]) if lines else {}
    except (OSError, ValueError):
        last = {}
    code = last.get("code") if last.get("event") == "failed" else None
    return code if isinstance(code, str) and len(code) <= 64 else job.error_code


def _actions(artifacts: Path, job: Job) -> int:
    try:
        return len(read_attempt_actions(artifacts, job.id, job.attempt))
    except (OSError, ValueError):
        return 0  # a refused journey never opened a browser
