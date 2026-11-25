"""Run the scripted reference over an evaluation manifest, at no cost and offline.

    uv run python -m scripts.run_baseline ~/qa-private/manifest.json ~/qa-private/reference \\
        --repetitions 10

The reference is the deterministic shop detector (`benchmark.shop.detector`). Its control
names mirror the defect catalog (`search_mug_capitals`, `set_mug_quantity_negative`,
`apply_discount`), and credit is journey-level. Report it beside the agent conditions,
never as a lower bound on what an agent should find.

Only aggregate counts and hashes are printed. Scenario identities and labels stay in
this process's memory. The trial receipts the runner writes under the output directory
are label-bearing and private: keep them outside the repository and never commit them.
Any failure prints only an error code. To diagnose one, rerun on a public manifest made
with `scripts.make_manifest --seed`.
"""

import argparse
import asyncio
import json
import math
import sys
import tempfile
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from benchmark.shop.controls import SHOP_CONTROLS
from benchmark.shop.detector import SCRIPTS
from benchmark.shop.manifest import REPOSITORY, ManifestError, Scenario, load_manifest
from benchmark.shop.scoring import score_scenario
from src.control_plane.models import Journey
from src.evaluation.runner import (
    Arms,
    Budget,
    Executor,
    Experiment,
    Prepare,
    WorkerAssignment,
    WorkerReceipt,
    run_experiment,
)
from src.evaluation.shop_session import baseline_shop

LABEL = "scripted reference (benchmark-aware, journey-level credit)"
CONDITION = "scripted_reference"
JOURNEYS: tuple[Journey, ...] = ("login", "search", "cart")
TRIAL_SECONDS = 300.0


@dataclass
class _Trial:
    """One prepare() call, in the runner's sequential trial order."""

    scenario: Scenario
    detected: frozenset[str] | None = None
    false_positive: bool | None = None
    key: str | None = None  # every score field except the scenario id

    def unscored(self) -> None:
        self.detected = self.false_positive = self.key = None


def _outside_repository(path: Path, error: str) -> Path:
    resolved = path.expanduser().resolve()
    if resolved.is_relative_to(REPOSITORY):
        raise SystemExit(error)
    return resolved


def _actions() -> int:
    # The same per-journey bound `baseline_shop` checks before it starts a worker.
    return sum(
        len(SHOP_CONTROLS[journey][control]) + 2
        for journey in JOURNEYS
        for control in SCRIPTS[journey]
    )


def flake_upper_95(failures: int, trials: int) -> float | None:
    """Exact one-sided 95% Clopper-Pearson upper bound on the failure rate."""
    if trials <= 0:
        return None
    if failures >= trials:
        return 1.0

    def cdf(p: float) -> float:
        return sum(
            math.exp(
                math.lgamma(trials + 1)
                - math.lgamma(i + 1)
                - math.lgamma(trials - i + 1)
                + (i * math.log(p) if i else 0.0)
                + (trials - i) * math.log1p(-p)
            )
            for i in range(failures + 1)
        )

    low, high = 0.0, 1.0
    for _ in range(200):
        middle = (low + high) / 2
        if cdf(middle) > 0.05:
            low = middle
        else:
            high = middle
    return round(high, 4)


def _observing(prepare: Prepare, trials: list[_Trial]) -> Prepare:
    """Record each trial's journey-level score in memory. Never raises into the runner."""

    @asynccontextmanager
    async def observed(scenario: Scenario) -> AsyncIterator[Executor]:
        trial = _Trial(scenario)
        trials.append(trial)
        async with prepare(scenario) as execute:

            async def run(task: WorkerAssignment) -> WorkerReceipt:
                try:
                    receipt = await execute(task)
                    try:
                        if receipt.outcome == "completed":
                            score = score_scenario(scenario, receipt.objectives, receipt.reports)
                            trial.detected = frozenset(score.detected)
                            trial.false_positive = score.clean_false_positive
                            trial.key = score.model_dump_json(exclude={"scenario_id"})
                    except Exception:
                        trial.unscored()
                    return receipt
                finally:
                    print(f"trials finished: {len(trials)}", file=sys.stderr, flush=True)

            yield run

    return observed


def _summary(result: dict[str, object], trials: list[_Trial], output: Path) -> dict[str, object]:
    run_id = str(result["run_id"])
    files = sorted((output / run_id).glob(f"trial-{run_id}-*.json"))
    if len(files) != len(trials):
        raise RuntimeError("trial_sequence_mismatch")
    # The runner's verdict wins: a trial it rejected (timeout, budget, scoring) counts as unscored.
    for trial, file in zip(trials, files, strict=True):
        if not json.loads(file.read_text(encoding="utf-8"))["reliable"]:
            trial.unscored()

    by_scenario: dict[str, list[_Trial]] = {}
    for trial in trials:
        by_scenario.setdefault(trial.scenario.id, []).append(trial)
    repetitions = result["repetitions"]
    seeded = [runs for runs in by_scenario.values() if runs[0].scenario.defects]
    clean = [runs for runs in by_scenario.values() if not runs[0].scenario.defects]

    def found(trial: _Trial) -> bool:
        # Every seeded defect detected (all three journeys run, so every one is eligible).
        return trial.detected is not None and trial.detected == set(trial.scenario.defects)

    arms = result["arms"]
    assert isinstance(arms, dict)
    arm = arms["agents-1"]
    attempted, reliable = arm["attempted_trials"], arm["reliable_trials"]
    return {
        "label": LABEL,
        "condition": CONDITION,
        "credit_basis": result["credit_basis"],
        "manifest_sha256": result["manifest_sha256"],
        "configuration_sha256": result["configuration_sha256"],
        "run_id": run_id,
        "seed": result["seed"],
        "repetitions": repetitions,
        "journeys": list(JOURNEYS),
        "trial_seconds": TRIAL_SECONDS,
        "actions_budget": _actions(),
        "scenarios": len(by_scenario),
        "seeded_scenarios": len(seeded),
        "seeded_detected_every_repetition": sum(
            len(runs) == repetitions and all(found(t) for t in runs) for runs in seeded
        ),
        "seeded_detected_any_repetition": sum(any(found(t) for t in runs) for runs in seeded),
        "clean_scenarios": len(clean),
        "clean_with_any_false_positive": sum(any(t.false_positive for t in runs) for runs in clean),
        "scenarios_fully_scored": sum(
            len(runs) == repetitions and all(t.key is not None for t in runs)
            for runs in by_scenario.values()
        ),
        "scenarios_identical": sum(
            len(runs) == repetitions
            and all(t.key is not None for t in runs)
            and len({t.key for t in runs}) == 1
            for runs in by_scenario.values()
        ),
        "unscored_trials": sum(t.key is None for t in trials),
        "attempted_trials": attempted,
        "reliable_trials": reliable,
        "flaky_trials": attempted - reliable,
        "flake_rate_upper_95": flake_upper_95(attempted - reliable, attempted),
        "flake_bound": "clopper_pearson_one_sided_95_over_attempted_trials",
        "p50_seconds": arm["p50_seconds"],
        "p95_seconds": arm["p95_seconds"],
        "cost_microusd": arm["cost_microusd"],
        "uncertain_microusd": arm["uncertain_microusd"],
    }


async def reference(
    manifest: Path,
    output: Path,
    *,
    repetitions: int = 1,
    seed: int = 0,
    prepare: Prepare | None = None,
) -> dict[str, object]:
    trials: list[_Trial] = []
    experiment = Experiment(
        manifest=manifest,
        journeys=JOURNEYS,
        repetitions=repetitions,
        seed=seed,
        budget=Budget(_actions(), 0, 0, 0, TRIAL_SECONDS),
        provider="offline",
        model="deterministic-shop-baseline",
        configuration={"arm": CONDITION},
        arms=Arms(widths=(1,)),
    )
    if prepare is not None:
        result = await run_experiment(experiment, _observing(prepare, trials), output)
        return _summary(result, trials, output)
    # Refuse before creating anything: TMPDIR may point inside the repository.
    _outside_repository(Path(tempfile.gettempdir()), "scratch_inside_repository")
    with tempfile.TemporaryDirectory(prefix="qa-reference-") as directory:
        scratch = _outside_repository(Path(directory), "scratch_inside_repository")
        observed = _observing(baseline_shop(scratch), trials)
        result = await run_experiment(experiment, observed, output)
    return _summary(result, trials, output)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the scripted reference offline.")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args(argv)
    output = _outside_repository(args.output, "output_inside_repository")
    try:
        manifest = args.manifest.expanduser().resolve()
        load_manifest(manifest)
        summary = asyncio.run(
            reference(manifest, output, repetitions=args.repetitions, seed=args.seed)
        )
    except ManifestError as error:
        # The chained validation error would print the offending scenario's labels.
        raise SystemExit(f"manifest_error: {error}") from None
    except Exception as error:
        # Any message could carry a scenario or defect id: print the exception type only.
        raise SystemExit(f"reference_run_failed: {type(error).__name__}") from None
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
