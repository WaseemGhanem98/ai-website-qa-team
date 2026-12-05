"""E5: what the ledgers recorded against OpenAI's own usage and cost exports.

Every file here is synthetic. The export's column names are the real ones (2026-12-05), and the
ids are made up: a real export names the organization, project, user and key.
"""

import json
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from src.control_plane.budget import BudgetLedger
from src.control_plane.usage_reconciliation import (
    ledger_usage,
    openai_cost,
    openai_usage,
    reconcile,
    record_usage,
)

MODEL = "gpt-5.4-mini-2026-03-17"
ORG, PROJECT, USER, KEY = "org-FAKE0001", "proj_FAKE0002", "user-FAKE0003", "key_FAKE0004"

USAGE_HEADER = (
    "start_time,end_time,start_time_iso,end_time_iso,project_id,num_model_requests,user_id,"
    "api_key_id,model,batch,service_tier,input_tokens,output_tokens,input_cached_tokens,"
    "input_cache_write_tokens,input_cache_write_30m_tokens,input_cache_write_12h_tokens,"
    "input_uncached_tokens,input_text_tokens,output_text_tokens,input_cached_text_tokens,"
    "input_audio_tokens,input_cached_audio_tokens,output_audio_tokens,input_image_tokens,"
    "input_cached_image_tokens,output_image_tokens,api_source"
)
COST_HEADER = (
    "start_time,end_time,start_time_iso,end_time_iso,amount_value,amount_currency,quantity,"
    "quantity_unit,line_item,user_id,api_key_id,project_id,organization_id,project_name,"
    "organization_name,user_email,api_source"
)


def stamp(day: str, hour: int = 12) -> float:
    return datetime.fromisoformat(f"{day}T{hour:02d}:00:00").replace(tzinfo=UTC).timestamp()


def usage_csv(path: Path, rows: dict[str, tuple[int, int, int, int] | None]) -> Path:
    """One row per day: (requests, input, output, cached input), or None for a day with none."""
    lines = [USAGE_HEADER]
    for day, row in rows.items():
        start = int(stamp(day, 0))
        head = f"{start},{start + 86400},{day}T00:00:00+00:00,{day}T23:59:59+00:00"
        if row is None:
            lines.append(head + "," * 24)
            continue
        requests, inp, out, cached = row
        fresh = inp - cached
        lines.append(
            f"{head},{PROJECT},{requests}.0,{USER},{KEY},{MODEL},False,default,{inp}.0,{out}.0,"
            f"{cached}.0,0.0,0.0,0.0,{fresh}.0,{fresh}.0,{out}.0,{cached}.0,"
            "0.0,0.0,0.0,0.0,0.0,0.0,"
        )
    path.write_text("\n".join(lines) + "\n")
    return path


def cost_csv(path: Path, rows: dict[str, str | None]) -> Path:
    lines = [COST_HEADER]
    for day, amount in rows.items():
        start = int(stamp(day, 0))
        head = f"{start},{start + 86400},{day}T00:00:00+00:00,{day}T23:59:59+00:00"
        if amount is None:
            lines.append(head + "," * 13)
        else:
            lines.append(f"{head},{amount},usd,,,,,,,{ORG},,Personal,,")
    path.write_text("\n".join(lines) + "\n")
    return path


def ledger(path: Path, rows: list[tuple[str, str, int | None, int | None]]) -> Path:
    """A real ledger file with (day, state, input tokens, output tokens) rows at rates 1 and 5."""
    BudgetLedger(str(path))
    with sqlite3.connect(path) as db:
        for number, (day, state, inp, out) in enumerate(rows):
            actual = None if inp is None or out is None else inp + 5 * out
            db.execute(
                """INSERT INTO budget_reservations
                   (id, tenant, job, run, provider, model, version, input_rate, output_rate,
                    held, actual, input_tokens, output_tokens, state, created, updated)
                   VALUES (?, 't', 'j', 'r', 'openai', ?, 'card', 1, 5, 42240, ?, ?, ?, ?, ?, ?)""",
                (f"r{number}", MODEL, actual, inp, out, state, stamp(day), stamp(day)),
            )
    return path


def lines_by_day(tmp_path: Path, ledger_rows, usage_rows, cost_rows, records=()):
    ours = ledger_usage(ledger(tmp_path / "ledger.sqlite3", ledger_rows))
    for record in records:
        ours += record_usage(record)
    report = reconcile(
        ours,
        openai_usage(usage_csv(tmp_path / "usage.csv", usage_rows)),
        openai_cost(cost_csv(tmp_path / "cost.csv", cost_rows)),
    )
    return report, {line.day: line for line in report.days}


def test_a_day_whose_requests_and_tokens_agree_matches(tmp_path):
    report, days = lines_by_day(
        tmp_path,
        [("2026-12-04", "settled", 100, 10), ("2026-12-04", "settled", 200, 20)],
        {"2026-12-04": (2, 300, 30, 120)},
        {"2026-12-04": "0.000252"},
    )
    day = days["2026-12-04"]
    assert day.verdict == "match"
    assert (day.ours.requests, day.ours.input_tokens, day.ours.output_tokens) == (2, 300, 30)
    assert day.billed_usd == Decimal("0.000252")
    assert report.clean


def test_the_ledgers_price_is_an_upper_bound_on_the_bill(tmp_path):
    # The rate card charges every input token in full; OpenAI discounts cached input.
    _, days = lines_by_day(
        tmp_path,
        [("2026-12-04", "settled", 300, 30)],
        {"2026-12-04": (1, 300, 30, 120)},
        {"2026-12-04": "0.000252"},
    )
    day = days["2026-12-04"]
    assert day.ours.microusd == 450
    assert day.ledger_covers_bill is True


def test_a_bill_above_the_ledger_is_flagged(tmp_path):
    report, days = lines_by_day(
        tmp_path,
        [("2026-12-04", "settled", 300, 30)],
        {"2026-12-04": (1, 300, 30, 0)},
        {"2026-12-04": "0.000451"},
    )
    assert days["2026-12-04"].verdict == "match"
    assert days["2026-12-04"].ledger_covers_bill is False
    assert not report.clean


@pytest.mark.parametrize(
    "billed", [(2, 300, 30, 0), (1, 301, 30, 0), (1, 300, 31, 0)], ids=["requests", "in", "out"]
)
def test_a_difference_in_requests_or_tokens_alone_is_a_mismatch(tmp_path, billed):
    report, days = lines_by_day(
        tmp_path,
        [("2026-12-04", "settled", 300, 30)],
        {"2026-12-04": billed},
        {"2026-12-04": "0.0004"},
    )
    assert days["2026-12-04"].verdict == "mismatch"
    assert not report.clean


def test_a_recorded_day_the_export_knows_nothing_about_is_named(tmp_path):
    # Spend on another key or organization never shows in this export. It is not a match.
    report, days = lines_by_day(
        tmp_path,
        [("2026-12-03", "settled", 300, 30), ("2026-12-04", "settled", 100, 10)],
        {"2026-12-03": None, "2026-12-04": (1, 100, 10, 0)},
        {"2026-12-03": None, "2026-12-04": "0.0001"},
    )
    assert days["2026-12-03"].verdict == "missing_from_export"
    assert days["2026-12-03"].billed_usd is None
    assert days["2026-12-04"].verdict == "match"
    assert not report.clean


def test_usage_nobody_recorded_is_named(tmp_path):
    report, days = lines_by_day(
        tmp_path,
        [("2026-12-04", "settled", 100, 10)],
        {"2026-12-04": (1, 100, 10, 0), "2026-12-05": (3, 900, 90, 0)},
        {"2026-12-04": "0.0001", "2026-12-05": "0.001"},
    )
    assert days["2026-12-05"].verdict == "unrecorded"
    assert days["2026-12-05"].ours.requests == 0
    assert not report.clean


def test_a_day_outside_the_export_is_not_judged(tmp_path):
    # The export covers only its own dates. A ledger row from before them proves nothing.
    report, days = lines_by_day(
        tmp_path,
        [("2026-11-20", "settled", 300, 30), ("2026-12-04", "settled", 100, 10)],
        {"2026-12-04": (1, 100, 10, 0)},
        {"2026-12-04": "0.0001"},
    )
    assert days["2026-11-20"].verdict == "outside_export"
    assert report.clean


def test_an_uncertain_hold_is_reported_but_is_not_a_request(tmp_path):
    report, days = lines_by_day(
        tmp_path,
        [("2026-12-04", "settled", 100, 10), ("2026-12-04", "uncertain", None, None)],
        {"2026-12-04": (1, 100, 10, 0)},
        {"2026-12-04": "0.0001"},
    )
    day = days["2026-12-04"]
    assert day.verdict == "match"
    assert (day.ours.requests, day.ours.uncertain_holds, day.ours.uncertain_microusd) == (
        1,
        1,
        42240,
    )
    assert report.clean


def test_released_and_reserved_holds_count_for_nothing(tmp_path):
    _, days = lines_by_day(
        tmp_path,
        [
            ("2026-12-04", "settled", 100, 10),
            ("2026-12-04", "released", None, None),
            ("2026-12-04", "reserved", None, None),
        ],
        {"2026-12-04": (1, 100, 10, 0)},
        {"2026-12-04": "0.0001"},
    )
    day = days["2026-12-04"]
    assert (day.ours.requests, day.ours.uncertain_holds) == (1, 0)


def run_record(path: Path) -> Path:
    path.write_text(
        json.dumps(
            {
                "runs": [
                    {
                        "model": MODEL,
                        "started": "2026-12-04T20:11:18+0000",
                        "provider_requests": 4,
                        "input_tokens": 400,
                        "output_tokens": 40,
                        "settled_microusd": 600,
                        "uncertain_microusd": 0,
                    },
                    {
                        "model": MODEL,
                        "started": "2026-12-04T23:59:59+0000",
                        "provider_requests": 1,
                        "input_tokens": 100,
                        "output_tokens": 10,
                        "settled_microusd": 150,
                        "uncertain_microusd": 0,
                    },
                ]
            }
        )
    )
    return path


def test_a_committed_run_record_adds_to_the_ledgers(tmp_path):
    # The Codex runs kept their ledger in the container's scratch space; the committed record
    # of each run is what is left of it.
    report, days = lines_by_day(
        tmp_path,
        [("2026-12-04", "settled", 100, 10)],
        {"2026-12-04": (6, 600, 60, 0)},
        {"2026-12-04": "0.0005"},
        records=[run_record(tmp_path / "runs.json")],
    )
    day = days["2026-12-04"]
    assert day.verdict == "match"
    assert (day.ours.requests, day.ours.microusd) == (6, 900)
    assert report.clean


def test_the_report_names_no_account_and_the_command_fails_on_a_gap(tmp_path):
    usage = usage_csv(tmp_path / "usage.csv", {"2026-12-03": None, "2026-12-04": (1, 100, 10, 0)})
    cost = cost_csv(tmp_path / "cost.csv", {"2026-12-03": None, "2026-12-04": "0.0001"})
    book = ledger(
        tmp_path / "ledger.sqlite3",
        [("2026-12-03", "settled", 300, 30), ("2026-12-04", "settled", 100, 10)],
    )
    out = tmp_path / "report.json"
    command = [sys.executable, "-m", "scripts.reconcile_openai_usage"]
    command += ["--usage", str(usage), "--cost", str(cost), "--ledger", str(book)]
    result = subprocess.run([*command, "--out", str(out)], capture_output=True, text=True)

    assert result.returncode == 1, result.stderr
    assert "missing_from_export" in result.stdout
    written = out.read_text()
    for private in (ORG, PROJECT, USER, KEY, "Personal"):
        assert private not in written + result.stdout
    report = json.loads(written)
    assert [day["verdict"] for day in report["days"]] == ["missing_from_export", "match"]
    assert report["clean"] is False

    book.unlink()
    ledger(book, [("2026-12-04", "settled", 100, 10)])
    clean = subprocess.run(command, capture_output=True, text=True)
    assert clean.returncode == 0, clean.stdout + clean.stderr
