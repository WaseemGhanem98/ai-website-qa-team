"""Compare finished `run_model_eval` runs of different models on matched trials.

    uv run --offline --no-sync python -m scripts.compare_models <baseline run> <run> [<run> ...]

Each argument is one run's directory. Runs must share the manifest, seed, plans, credit basis
and repetitions, so match group N in one arm is the same scenario and repetition in every
run. Only counts, public defect names and hashes are printed; scenario identities are never
read. The design is docs/MODEL_COMPARISON.md.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from scripts.run_model_eval import mcnemar_exact

# USD per million input and output tokens, OpenAI's price list on 2026-12-27. Cache
# discounts and cache-write charges are not in the receipts, so they are left out.
LIST_PRICES = {
    "gpt-5.4-mini-2026-03-17": (0.75, 4.50),
    "gpt-5.4-nano-2026-03-17": (0.20, 1.25),
    "gpt-6-luna": (0.10, 0.50),
}
_MATCHED = ("mode", "seed", "repetitions", "manifest_sha256", "credit_basis")
_PINNED = ("plans_sha256", "controls_sha256", "oracles_sha256")

type Trials = dict[tuple[str, int], dict[str, Any]]


def list_price_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    input_price, output_price = LIST_PRICES[model]
    return (input_tokens * input_price + output_tokens * output_price) / 1_000_000


def holm(values: Sequence[float]) -> list[float]:
    """Holm's step-down adjusted p-values, in the order given."""
    adjusted = [0.0] * len(values)
    highest = 0.0
    for rank, index in enumerate(sorted(range(len(values)), key=lambda i: values[i])):
        highest = max(highest, min(1.0, (len(values) - rank) * values[index]))
        adjusted[index] = highest
    return adjusted


def _load(run: Path) -> tuple[dict[str, Any], Trials]:
    analysis = json.loads((run / "analysis.json").read_text())
    trials = [json.loads(path.read_text()) for path in sorted(run.glob("trial-*.json"))]
    return analysis, {(trial["arm"], trial["match_group"]): trial for trial in trials}


def _identity(analysis: dict[str, Any]) -> tuple[object, ...]:
    pins = analysis["pins"]
    return (*(analysis[key] for key in _MATCHED), *(pins.get(key) for key in _PINNED))


def _found(trial: dict[str, Any]) -> bool:
    recall = trial["assigned_recall"]
    return bool(recall["detected"] == recall["eligible"])


def _model(analysis: dict[str, Any], trials: Trials) -> dict[str, Any]:
    arms: dict[str, Any] = {}
    for name, arm in analysis["arms"].items():
        workers = [w for (a, _), trial in trials.items() if a == name for w in trial["workers"]]
        tokens = (sum(w["input_tokens"] for w in workers), sum(w["output_tokens"] for w in workers))
        arms[name] = {
            **arm,
            "input_tokens": tokens[0],
            "output_tokens": tokens[1],
            "list_price_usd": round(list_price_usd(analysis["model"], *tokens), 4),
            "found_in_every_repetition": sorted(
                defect
                for defect, count in arm["per_defect"].items()
                if count["detected"] == count["trials"]
            ),
        }
    return {
        "arms": arms,
        **{
            key: analysis.get(key)
            for key in (
                "run_id",
                "halted",
                "pins",
                "configuration_sha256",
                "started_utc",
                "finished_utc",
                "paired_seeded",
                "paired_mcnemar_exact_p",
                "ledger",
            )
        },
    }


def compare(baseline: Path, others: Sequence[Path]) -> dict[str, Any]:
    base, base_trials = _load(baseline)
    models = {base["model"]: _model(base, base_trials)}
    rows: list[dict[str, Any]] = []
    for run in others:
        analysis, trials = _load(run)
        if _identity(analysis) != _identity(base) or analysis["mode"] != "live_model":
            raise ValueError("runs_do_not_match")
        if analysis["model"] in models:
            raise ValueError("model_given_twice")
        models[analysis["model"]] = _model(analysis, trials)
        pairs = [
            (_found(trials[key]), _found(base_trials[key]))
            for key in sorted(trials.keys() & base_trials.keys())
            if base_trials[key]["assigned_recall"]["eligible"]
        ]
        only_model = sum(a and not b for a, b in pairs)
        only_baseline = sum(b and not a for a, b in pairs)
        rows.append(
            {
                "model": analysis["model"],
                "baseline": base["model"],
                "both": sum(a and b for a, b in pairs),
                "only_model": only_model,
                "only_baseline": only_baseline,
                "neither": sum(not a and not b for a, b in pairs),
                "mcnemar_exact_p": mcnemar_exact(only_model, only_baseline),
            }
        )
    for row, value in zip(rows, holm([row["mcnemar_exact_p"] for row in rows]), strict=True):
        row["holm_p"] = value
    return {
        "label": "AI model comparison, matched seeded trials, journey-level credit",
        **{key: base[key] for key in _MATCHED},
        "models": models,
        "comparisons": rows,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare finished model evaluation runs.")
    parser.add_argument("baseline", type=Path)
    parser.add_argument("runs", type=Path, nargs="+")
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.baseline, args.runs), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
