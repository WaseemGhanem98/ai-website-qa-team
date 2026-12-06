"""`scripts/start_local.py --concurrency`: the API's worker lanes for a Swarm."""

from pathlib import Path

import pytest

from scripts import start_local


def test_concurrency_defaults_to_one_and_reaches_the_api(tmp_path):
    ports = {"api": 8000, "shop": 8001, "admin": 8002, "web": 8003}
    assert start_local._args([]).concurrency == 1
    default = start_local._service_env(start_local._args([]), tmp_path, ports)
    assert default["QA_CONCURRENCY"] == "1"
    swarm = start_local._service_env(start_local._args(["--concurrency", "3"]), tmp_path, ports)
    assert swarm["QA_CONCURRENCY"] == "3"
    assert swarm["QA_BENCHMARK_URL"] == "http://127.0.0.1:8001"
    assert swarm["QA_DB"] == str(tmp_path / "qa.sqlite3")


@pytest.mark.parametrize("value", ["0", "4", "-1", "three"])
def test_concurrency_outside_one_to_three_is_refused(value, capsys):
    with pytest.raises(SystemExit):
        start_local._args(["--concurrency", value])
    assert "--concurrency" in capsys.readouterr().err


def test_the_mode_line_warns_that_an_ai_swarm_makes_three_paid_checks():
    key = Path("var/not-read-by-this-test")
    args = start_local._args(
        ["--ai-model", "--ai-key-file", str(key), "--concurrency", "3", "--ai-job-cap-usd", "0.10"]
    )
    mode = start_local._mode(args)
    assert "a Swarm run makes three paid checks" in mode
    assert "each under the $0.10 per-check cap" in mode
    single = start_local._args(["--ai-model", "--ai-key-file", str(key)])
    assert "Swarm" not in start_local._mode(single)
    scripted = start_local._mode(start_local._args(["--concurrency", "3"]))
    assert "paid" not in scripted
    assert "3 checks at a time" in scripted
