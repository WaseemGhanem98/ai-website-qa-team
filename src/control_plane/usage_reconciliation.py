"""Compare what the ledgers recorded with OpenAI's own usage and cost exports (E5).

Both sides are summed per UTC day, which is how the dashboard's exports are bucketed.
Requests and tokens must agree exactly. Money is checked one way only: the ledger prices every
token at its rate card, so it must be at least what OpenAI billed. The report carries counts,
dates and model names, and none of the account ids an export holds.
"""

import csv
import json
import sqlite3
from collections import defaultdict
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

Verdict = Literal["match", "mismatch", "missing_from_export", "unrecorded", "outside_export"]


@dataclass(frozen=True)
class Recorded:
    """What our side recorded for one UTC day and model."""

    day: str
    model: str
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    microusd: int = 0
    uncertain_holds: int = 0
    uncertain_microusd: int = 0

    def plus(self, other: "Recorded") -> "Recorded":
        return replace(
            self,
            requests=self.requests + other.requests,
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            microusd=self.microusd + other.microusd,
            uncertain_holds=self.uncertain_holds + other.uncertain_holds,
            uncertain_microusd=self.uncertain_microusd + other.uncertain_microusd,
        )


@dataclass(frozen=True)
class Billed:
    """What OpenAI's usage export says for one UTC day and model."""

    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0


@dataclass(frozen=True)
class Export:
    """A usage export: the days it covers, and the days and models that had usage."""

    days: frozenset[str]
    usage: dict[tuple[str, str], Billed]


@dataclass(frozen=True)
class DayLine:
    day: str
    model: str
    verdict: Verdict
    ours: Recorded
    theirs: Billed
    # The cost export has no model column, so these two are for the whole day.
    billed_usd: Decimal | None
    ledger_covers_bill: bool | None


@dataclass(frozen=True)
class Report:
    days: list[DayLine] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        """Every day the export covers matched, and no bill was above the ledger."""
        return all(
            line.verdict in ("match", "outside_export") and line.ledger_covers_bill is not False
            for line in self.days
        )

    def as_json(self) -> str:
        days = [
            {
                **asdict(line),
                "billed_usd": None if line.billed_usd is None else str(line.billed_usd),
            }
            for line in self.days
        ]
        return json.dumps({"clean": self.clean, "days": days}, indent=2) + "\n"


def _day(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, UTC).date().isoformat()


def ledger_usage(path: Path) -> list[Recorded]:
    """Settled requests and uncertain holds in one ledger file, opened read-only."""
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = db.execute(
            """SELECT created, model, state, held, actual, input_tokens, output_tokens
               FROM budget_reservations WHERE state IN ('settled', 'uncertain')"""
        ).fetchall()
    finally:
        db.close()
    out = []
    for created, model, state, held, actual, input_tokens, output_tokens in rows:
        if state == "settled":
            out.append(
                Recorded(
                    _day(created), model, 1, input_tokens or 0, output_tokens or 0, actual or 0
                )
            )
        else:
            out.append(Recorded(_day(created), model, uncertain_holds=1, uncertain_microusd=held))
    return out


def record_usage(path: Path) -> list[Recorded]:
    """Runs from a committed record such as docs/results/2026-12-04-codex-cli-live.json."""
    out = []
    for run in json.loads(path.read_text())["runs"]:
        started = datetime.strptime(run["started"], "%Y-%m-%dT%H:%M:%S%z")
        out.append(
            Recorded(
                _day(started.timestamp()),
                run["model"],
                run["provider_requests"],
                run["input_tokens"],
                run["output_tokens"],
                run["settled_microusd"],
                uncertain_microusd=run["uncertain_microusd"],
            )
        )
    return out


def _count(cell: str) -> int:
    number = Decimal(cell or "0")
    if number != number.to_integral_value():
        raise ValueError(f"expected a whole number, got {cell!r}")
    return int(number)


def _rows(path: Path) -> list[tuple[str, dict[str, str]]]:
    with path.open(newline="") as handle:
        return [(_day(float(row["start_time"])), row) for row in csv.DictReader(handle)]


def openai_usage(path: Path) -> Export:
    """The dashboard's completions usage export. A day with no usage is a row of blanks."""
    usage: dict[tuple[str, str], Billed] = {}
    days = set()
    for day, row in _rows(path):
        days.add(day)
        if not row["model"]:
            continue
        key = (day, row["model"])
        seen = usage.get(key, Billed())
        usage[key] = Billed(
            seen.requests + _count(row["num_model_requests"]),
            seen.input_tokens + _count(row["input_tokens"]),
            seen.output_tokens + _count(row["output_tokens"]),
            seen.cached_input_tokens + _count(row["input_cached_tokens"]),
        )
    return Export(frozenset(days), usage)


def openai_cost(path: Path) -> dict[str, Decimal]:
    """The dashboard's cost export, in USD per UTC day."""
    cost: dict[str, Decimal] = defaultdict(Decimal)
    for day, row in _rows(path):
        if not row["amount_value"]:
            continue
        if row["amount_currency"].lower() != "usd":
            raise ValueError(f"expected usd, got {row['amount_currency']!r}")
        cost[day] += Decimal(row["amount_value"])
    return dict(cost)


def reconcile(recorded: list[Recorded], export: Export, cost: dict[str, Decimal]) -> Report:
    ours: dict[tuple[str, str], Recorded] = {}
    for row in recorded:
        key = (row.day, row.model)
        ours[key] = ours[key].plus(row) if key in ours else row
    ledger_by_day: dict[str, int] = defaultdict(int)
    for (day, _), row in ours.items():
        ledger_by_day[day] += row.microusd

    lines = []
    for day, model in sorted(set(ours) | set(export.usage)):
        mine = ours.get((day, model), Recorded(day, model))
        theirs = export.usage.get((day, model))
        verdict: Verdict
        if day not in export.days:
            verdict = "outside_export"
        elif theirs is None:
            # A day with only an uncertain hold claims no request, so nothing is missing.
            verdict = "missing_from_export" if mine.requests else "match"
        elif not mine.requests:
            verdict = "unrecorded"
        elif (mine.requests, mine.input_tokens, mine.output_tokens) == (
            theirs.requests,
            theirs.input_tokens,
            theirs.output_tokens,
        ):
            verdict = "match"
        else:
            verdict = "mismatch"
        billed = cost.get(day)
        covers = None if billed is None else ledger_by_day[day] >= billed * 1_000_000
        lines.append(DayLine(day, model, verdict, mine, theirs or Billed(), billed, covers))
    return Report(lines)
