"""Reconcile the budget ledgers with OpenAI's usage and cost exports (E5).

    uv run python -m scripts.reconcile_openai_usage \\
        --usage var/openai-usage/completions_usage.csv --cost var/openai-usage/cost.csv \\
        --ledger var/ai-run/qa.sqlite3 --record docs/results/2026-12-04-codex-cli-live.json

Export both files from the OpenAI dashboard and keep them under var/, which git ignores: they
name the organization, project, user and key. This command needs no API key and makes no
network call. It prints one line per UTC day and model, and exits 1 unless every day the
export covers matched and no bill was above the ledger's price.
"""

import argparse
import sys
from pathlib import Path

from src.control_plane.usage_reconciliation import (
    Recorded,
    ledger_usage,
    openai_cost,
    openai_usage,
    reconcile,
    record_usage,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--usage", type=Path, required=True, help="completions usage export")
    parser.add_argument("--cost", type=Path, required=True, help="cost export")
    parser.add_argument("--ledger", type=Path, action="append", default=[], help="ledger file")
    parser.add_argument("--record", type=Path, action="append", default=[], help="run record")
    parser.add_argument("--out", type=Path, help="write the report as JSON")
    args = parser.parse_args()

    recorded: list[Recorded] = []
    for path in args.ledger:
        recorded += ledger_usage(path)
    for path in args.record:
        recorded += record_usage(path)
    report = reconcile(recorded, openai_usage(args.usage), openai_cost(args.cost))

    for line in report.days:
        ours, theirs = line.ours, line.theirs
        print(f"{line.day} {line.model}: {line.verdict}")
        print(
            f"  recorded {ours.requests} requests, {ours.input_tokens} input and "
            f"{ours.output_tokens} output tokens, ${ours.microusd / 1_000_000:.6f} at the rate card"
        )
        print(
            f"  OpenAI   {theirs.requests} requests, {theirs.input_tokens} input "
            f"({theirs.cached_input_tokens} cached) and {theirs.output_tokens} output tokens"
        )
        if line.billed_usd is not None:
            bound = "covers" if line.ledger_covers_bill else "IS BELOW"
            print(f"  billed   ${line.billed_usd:.6f} for the day; the ledger {bound} it")
        if ours.uncertain_holds:
            print(
                f"  {ours.uncertain_holds} uncertain hold(s), "
                f"${ours.uncertain_microusd / 1_000_000:.6f}, not counted as requests"
            )
    print("clean" if report.clean else "NOT CLEAN")
    if args.out:
        args.out.write_text(report.as_json())
    return 0 if report.clean else 1


if __name__ == "__main__":
    sys.exit(main())
