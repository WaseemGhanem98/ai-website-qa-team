"""Offline orchestration. The trusted evaluator alone sees the manifest and scorer."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import random
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from dataclasses import asdict, dataclass, replace
from pathlib import Path, PurePosixPath
from statistics import median
from typing import Literal
from uuid import uuid4

from benchmark.shop.manifest import Scenario, load_manifest, manifest_hash
from benchmark.shop.scoring import ScenarioScore, ScoringError, score_scenario, summarize
from src.control_plane.models import Journey

type Outcome = Literal["completed", "behavioral_failure", "infrastructure_failure", "timeout"]
type Mode = Literal["offline_fixture", "live_model"]

_FIXED_CLAIM = "Something looks wrong."


@dataclass(frozen=True)
class Budget:
    actions: int
    input_tokens: int
    output_tokens: int
    cost_microusd: int
    seconds: float

    def __post_init__(self) -> None:
        if (
            not math.isfinite(self.seconds)
            or self.seconds <= 0
            or any(
                type(value) is not int or value < 0
                for value in (
                    self.actions,
                    self.input_tokens,
                    self.output_tokens,
                    self.cost_microusd,
                )
            )
        ):
            raise ValueError("invalid_evaluation_budget")

    def share(self, slot: int, slots: int) -> Budget:
        def split(value: int) -> int:
            quotient, remainder = divmod(value, slots)
            return quotient + int(slot < remainder)

        return Budget(
            split(self.actions),
            split(self.input_tokens),
            split(self.output_tokens),
            split(self.cost_microusd),
            self.seconds,
        )


@dataclass(frozen=True)
class Arms:
    widths: tuple[int, ...] = (1, 3, 5, 7)
    vague_control: bool = False

    def __post_init__(self) -> None:
        if (
            (not self.widths and not self.vague_control)
            or len(set(self.widths)) != len(self.widths)
            or any(type(width) is not int or width not in (1, 3, 5, 7) for width in self.widths)
        ):
            raise ValueError("invalid_condition_widths")

    def conditions(self) -> list[tuple[str, int, str | None]]:
        result: list[tuple[str, int, str | None]] = [
            (f"agents-{width}", width, None) for width in self.widths
        ]
        if self.vague_control:
            result.append(("fixed-vague-claim", 1, _FIXED_CLAIM))
        return result


@dataclass(frozen=True)
class Experiment:
    manifest: Path
    journeys: tuple[Journey, ...]
    repetitions: int
    seed: int
    budget: Budget
    provider: str
    model: str
    configuration: Mapping[str, object]
    arms: Arms = Arms()
    specialize_three: bool = False
    # A live model's receipts say so: its spend is real and its usage comes from the ledger.
    mode: Mode = "offline_fixture"
    # Widths at least as wide as the journey list rotate specialists: worker i takes journey
    # i mod len(journeys), so width five is login, search, cart, login, search. A narrower
    # width keeps every journey per worker. Duplicate findings count once (the scorer
    # deduplicates by oracle).
    rotate_specialists: bool = False
    # The model's detector ran under bubblewrap, behind a supervisor-side broker that alone
    # held the key. Recorded, and part of the fingerprint, only when set.
    isolated: bool = False

    def journeys_for(self, slot: int, width: int) -> tuple[Journey, ...]:
        if self.specialize_three and width == 3:
            return (self.journeys[slot],)
        if self.rotate_specialists and width >= len(self.journeys):
            return (self.journeys[slot % len(self.journeys)],)
        return self.journeys

    def __post_init__(self) -> None:
        if (
            self.mode not in ("offline_fixture", "live_model")
            or not self.journeys
            or len(set(self.journeys)) != len(self.journeys)
            or any(journey not in {"login", "search", "cart"} for journey in self.journeys)
            or type(self.repetitions) is not int
            or not 1 <= self.repetitions <= 100
            or not self.provider
            or not self.model
        ):
            raise ValueError("invalid_experiment")
        if (self.specialize_three and self.rotate_specialists) or (
            self.specialize_three
            and (len(self.journeys) != 3 or not set(self.arms.widths) <= {1, 3})
        ):
            raise ValueError("unapproved_specialist_layout")


@dataclass(frozen=True)
class WorkerAssignment:
    trial_id: str
    slot: int
    seed: int
    journeys: tuple[Journey, ...]
    budget: Budget
    fixed_claim: str | None

    @property
    def worker_seed(self) -> int:
        return self.seed * 8 + self.slot


@dataclass(frozen=True)
class WorkerReceipt:
    """Trusted executor receipt. Reports come from the scoring-side gate adapter."""

    outcome: Outcome
    objectives: tuple[Journey, ...] = ()
    reports: tuple[Mapping[str, object], ...] = ()
    actions: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_microusd: int = 0
    uncertain_microusd: int = 0
    artifacts: tuple[str, ...] = ()
    detector_label: Literal["scripted, knows expected values"] | None = None


type Executor = Callable[[WorkerAssignment], Awaitable[WorkerReceipt]]
type Prepare = Callable[[Scenario], AbstractAsyncContextManager[Executor]]


@dataclass(frozen=True)
class MeasuredWorker:
    receipt: WorkerReceipt
    elapsed: float
    reason: str | None = None
    usage_observed: bool = True

    def public_receipt(self, task: WorkerAssignment) -> dict[str, object]:
        r = self.receipt
        return {
            "slot": task.slot,
            "worker_seed": task.worker_seed,
            "budget": asdict(task.budget),
            "outcome": r.outcome,
            "reason": self.reason,
            "usage_observed": self.usage_observed,
            "latency_seconds": self.elapsed,
            "objectives": r.objectives,
            "actions": r.actions,
            "input_tokens": r.input_tokens,
            "output_tokens": r.output_tokens,
            "cost_microusd": r.cost_microusd,
            "uncertain_microusd": r.uncertain_microusd,
            "artifacts": r.artifacts,
            "detector_label": r.detector_label,
        }


def _bounded_artifacts(artifacts: tuple[str, ...]) -> bool:
    return len(artifacts) <= 100 and all(
        isinstance(name, str)
        and 0 < len(name) <= 300
        and not PurePosixPath(name).is_absolute()
        and ".." not in PurePosixPath(name).parts
        and all(char.isalnum() or char in "/_.-" for char in name)
        for name in artifacts
    )


async def _execute(task: WorkerAssignment, executor: Executor, deadline: float) -> MeasuredWorker:
    clock = asyncio.get_running_loop()
    start = clock.time()
    supervisor = asyncio.current_task()
    assert supervisor is not None
    try:
        async with asyncio.timeout_at(deadline) as timer:
            raw = await asyncio.ensure_future(executor(task))
        if timer.expired() or clock.time() >= deadline:
            return MeasuredWorker(WorkerReceipt("timeout"), clock.time() - start, "deadline", False)
        values = (
            raw.actions,
            raw.input_tokens,
            raw.output_tokens,
            raw.cost_microusd,
            raw.uncertain_microusd,
        )
        if (
            raw.outcome
            not in {"completed", "behavioral_failure", "infrastructure_failure", "timeout"}
            or not set(raw.objectives) <= set(task.journeys)
            or len(set(raw.objectives)) != len(raw.objectives)
            or any(type(value) is not int or value < 0 for value in values)
            or raw.detector_label not in (None, "scripted, knows expected values")
            or not _bounded_artifacts(raw.artifacts)
            or (raw.outcome == "completed" and (not raw.objectives or not raw.reports))
        ):
            raise ValueError("invalid_executor_receipt")
        if (
            raw.actions > task.budget.actions
            or raw.input_tokens > task.budget.input_tokens
            or raw.output_tokens > task.budget.output_tokens
            or raw.cost_microusd + raw.uncertain_microusd > task.budget.cost_microusd
        ):
            rejected = replace(raw, outcome="infrastructure_failure", objectives=(), reports=())
            return MeasuredWorker(rejected, clock.time() - start, "budget_exceeded")
        return MeasuredWorker(raw, clock.time() - start)
    except TimeoutError:
        return MeasuredWorker(WorkerReceipt("timeout"), clock.time() - start, "deadline", False)
    except asyncio.CancelledError:
        if supervisor.cancelling():
            raise
        return MeasuredWorker(
            WorkerReceipt("infrastructure_failure"), clock.time() - start, "worker_cancelled", False
        )
    except Exception:
        return MeasuredWorker(
            WorkerReceipt("infrastructure_failure"), clock.time() - start, "executor_failed", False
        )


@dataclass(frozen=True)
class Trial:
    id: str
    arm: str
    repetition: int
    match_group: int
    seed: int
    width: int
    fixed_claim: str | None


@dataclass(frozen=True)
class TrialVerdict:
    """Trusted observer input. Scenario identities must remain outside public artifacts."""

    trial_id: str
    arm: str
    scenario_id: str
    reliable: bool
    score: ScenarioScore | None


@dataclass
class Totals:
    scores: list[ScenarioScore]
    counts: Counter[str]
    latencies: list[float]
    attempted: int = 0
    infrastructure: int = 0
    assigned_eligible: int = 0
    reliable: int = 0
    assigned_objectives: int = 0
    completed_objectives: int = 0
    cost: int = 0
    uncertain: int = 0
    missing_usage: int = 0

    def report(self) -> dict[str, object]:
        conditional = summarize(self.scores)
        metrics = conditional.model_dump(mode="json")
        metrics.update(
            eligible=self.assigned_eligible,
            recall=conditional.detected / self.assigned_eligible
            if self.assigned_eligible
            else None,
            recall_completed_only=conditional.recall,
            eligible_completed_only=conditional.eligible,
        )
        return {
            "attempted_trials": self.attempted,
            "p50_seconds": median(self.latencies) if self.latencies else None,
            "p95_seconds": (
                sorted(self.latencies)[math.ceil(0.95 * len(self.latencies)) - 1]
                if self.latencies
                else None
            ),
            "scored_trials": len(self.scores),
            "infrastructure_trials": self.infrastructure,
            "reliable_trials": self.reliable,
            "reliability": self.reliable / self.attempted if self.attempted else None,
            "worker_counts": dict(self.counts),
            "assigned_objectives": self.assigned_objectives,
            "completed_objectives": self.completed_objectives,
            "cost_microusd": self.cost,
            "uncertain_microusd": self.uncertain,
            "workers_without_usage": self.missing_usage,
            "metrics": metrics,
        }


async def _trial(
    *,
    scenario: Scenario,
    trial: Trial,
    experiment: Experiment,
    prepare: Prepare,
    totals: Totals,
    output: Path,
) -> TrialVerdict:
    clock = asyncio.get_running_loop()
    start = clock.time()
    deadline = start + experiment.budget.seconds
    assignments = [
        WorkerAssignment(
            trial.id,
            slot,
            trial.seed,
            experiment.journeys_for(slot, trial.width),
            experiment.budget.share(slot, trial.width),
            trial.fixed_claim,
        )
        for slot in range(trial.width)
    ]
    workers: list[MeasuredWorker] = []
    failure = None
    try:
        async with AsyncExitStack() as session:
            async with asyncio.timeout_at(deadline):
                executor = await session.enter_async_context(prepare(scenario))
            workers = list(
                await asyncio.gather(*(_execute(task, executor, deadline) for task in assignments))
            )
    except Exception:
        failure = "fixture_session_failed"

    completed = [worker.receipt for worker in workers if worker.receipt.outcome == "completed"]
    objectives = tuple(
        journey
        for journey in experiment.journeys
        if any(journey in receipt.objectives for receipt in completed)
    )
    score = None
    if objectives and failure is None:
        try:
            score = score_scenario(
                scenario,
                objectives,
                (report for receipt in completed for report in receipt.reports),
            )
        except ScoringError:
            failure = "scoring_rejected"
    infrastructure = failure is not None or any(
        worker.receipt.outcome in {"timeout", "infrastructure_failure"} for worker in workers
    )
    reliable = (
        score is not None
        and not infrastructure
        and len(completed) == trial.width
        and all(
            set(task.journeys) == set(worker.receipt.objectives)
            for task, worker in zip(assignments, workers, strict=True)
        )
    )
    assigned_eligible = len(score_scenario(scenario, experiment.journeys, ()).eligible)
    detected = len(score.detected) if score is not None else 0
    totals.assigned_eligible += assigned_eligible
    totals.attempted += 1
    totals.infrastructure += int(infrastructure)
    totals.reliable += int(reliable)
    totals.assigned_objectives += len(experiment.journeys)
    totals.completed_objectives += len(objectives)
    totals.counts.update(worker.receipt.outcome for worker in workers)
    totals.cost += sum(worker.receipt.cost_microusd for worker in workers)
    totals.uncertain += sum(worker.receipt.uncertain_microusd for worker in workers)
    totals.missing_usage += trial.width - sum(worker.usage_observed for worker in workers)
    if score is not None:
        # Scorer disallows duplicate scenario IDs. Each independent observation has a
        # different opaque trial identifier. Matching and all scoring counts stay intact.
        totals.scores.append(score.model_copy(update={"scenario_id": trial.id}))
    elapsed = clock.time() - start
    totals.latencies.append(elapsed)
    _write(
        output / f"trial-{trial.id}.json",
        {
            "arm": trial.arm,
            "repetition": trial.repetition,
            "match_group": trial.match_group,
            "seed": trial.seed,
            "trial_id": trial.id,
            "elapsed_seconds": elapsed,
            "failure": failure,
            "assigned_workers": trial.width,
            "scored": score is not None,
            "reliable": reliable,
            "infrastructure_failure": infrastructure,
            "completed_objectives": objectives,
            "metrics": summarize([score]).model_dump(mode="json") if score is not None else None,
            "assigned_recall": {
                "detected": detected,
                "eligible": assigned_eligible,
                "recall": detected / assigned_eligible if assigned_eligible else None,
            },
            "workers": [
                worker.public_receipt(task)
                for task, worker in zip(assignments, workers, strict=bool(workers))
            ],
        },
    )

    return TrialVerdict(trial.id, trial.arm, scenario.id, reliable, score)


def _write(path: Path, payload: dict[str, object]) -> None:
    with path.open("x", encoding="utf-8") as file:
        json.dump(payload, file, indent=2, sort_keys=True, allow_nan=False)
        file.write("\n")


async def run_experiment(
    experiment: Experiment,
    prepare: Prepare,
    output_root: Path,
    *,
    on_trial: Callable[[TrialVerdict], None] | None = None,
) -> dict[str, object]:
    """Run independent trials sequentially, with parallel workers inside each trial."""
    digest = manifest_hash(experiment.manifest)
    manifest = load_manifest(experiment.manifest)
    if digest != manifest_hash(experiment.manifest):
        raise ValueError("manifest_changed_while_loading")
    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "provider": experiment.provider,
                "model": experiment.model,
                "configuration": dict(experiment.configuration),
                **({"specialize_three": True} if experiment.specialize_three else {}),
                **({"rotate_specialists": True} if experiment.rotate_specialists else {}),
                **({"isolated": True} if experiment.isolated else {}),
            },
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    ).hexdigest()
    run_id = uuid4().hex
    output = output_root / run_id
    output.mkdir(parents=True)
    metadata: dict[str, object] = {
        "run_id": run_id,
        "mode": experiment.mode,
        "credit_basis": "journey_oracle",
        "recall_denominator": "assigned_journeys_per_attempt",
        "manifest_sha256": digest,
        "configuration_sha256": fingerprint,
        "seed": experiment.seed,
        "provider": experiment.provider,
        "model": experiment.model,
        "aggregate_trial_budget": asdict(experiment.budget),
        "repetitions": experiment.repetitions,
        "journeys": experiment.journeys,
        "conditions": [arm for arm, _, _ in experiment.arms.conditions()],
        **({"specialize_three": True} if experiment.specialize_three else {}),
        **({"rotate_specialists": True} if experiment.rotate_specialists else {}),
        **({"isolated": True} if experiment.isolated else {}),
    }
    _write(output / "run.json", metadata)
    randomizer = random.Random(experiment.seed)
    arms = experiment.arms.conditions()
    totals = {arm: Totals([], Counter(), []) for arm, _, _ in arms}
    number = 0
    match_group = 0
    for repetition in range(1, experiment.repetitions + 1):
        scenarios = list(manifest.scenarios)
        randomizer.shuffle(scenarios)
        for scenario in scenarios:
            match_group += 1
            matched_seed = randomizer.randrange(2**32)
            order = arms.copy()
            randomizer.shuffle(order)
            for arm, width, fixed_claim in order:
                number += 1
                trial = Trial(
                    f"{run_id}-{number:06d}",
                    arm,
                    repetition,
                    match_group,
                    matched_seed,
                    width,
                    fixed_claim,
                )
                verdict = await _trial(
                    scenario=scenario,
                    trial=trial,
                    experiment=experiment,
                    prepare=prepare,
                    totals=totals[arm],
                    output=output,
                )
                if on_trial is not None:
                    on_trial(verdict)
    result = {**metadata, "arms": {name: stats.report() for name, stats in totals.items()}}
    _write(output / "summary.json", result)
    return result
