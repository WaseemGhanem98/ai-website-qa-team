"""Live runs against a real Django Oscar 4.2.1 shop on loopback. Real Chromium, real Oscar.

Skipped unless `uv run python -m scripts.setup_oscar` has installed the shop into var/oscar.
Each test module runs a fresh copy of the seeded database, so runs never share a cart.
"""

import json
import shutil
import socket
import subprocess
import time
import urllib.request

import pytest

from benchmark.oscar import serve
from benchmark.oscar.controls import oscar_scope
from benchmark.oscar.detector import OSCAR, SCRIPTS
from benchmark.oscar.oracles import OSCAR_ORACLES
from benchmark.shop.detector import BaselineDetector
from src.browser.gateway import Gateway
from src.control_plane.models import Job, JobRequest, State

pytestmark = pytest.mark.skipif(not serve.installed(), reason="Oscar shop not installed")


def _port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture(scope="module")
def oscar(tmp_path_factory):
    data = tmp_path_factory.mktemp("oscar")
    shutil.copy(serve.STATE / "db.sqlite3", data / "db.sqlite3")
    port = _port()
    process = subprocess.Popen(
        serve.command(port),
        cwd=serve.ROOT,
        env=serve.environment(data),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    origin = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                with urllib.request.urlopen(f"{origin}/basket/", timeout=2) as reply:
                    if reply.status == 200:
                        break
            except OSError:
                pass
            if process.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("oscar_failed_to_start")
            time.sleep(0.2)
        yield origin
    finally:
        process.terminate()
        process.wait(timeout=10)


def _job(origin: str, journey: str = "cart") -> Job:
    return Job(
        id="e" * 32,
        request=JobRequest(target_url=origin, authorized=True, journey=journey),
        state=State.RUNNING,
        attempt=1,
        worker="baseline",
        error_code=None,
        result=None,
        trace=[],
    )


@pytest.mark.parametrize("journey", ["search", "cart"])
async def test_the_detector_runs_every_control_and_reports_nothing(oscar, tmp_path, journey):
    result = await BaselineDetector(oscar, tmp_path, site=OSCAR).start(_job(oscar, journey))
    actions = [
        json.loads(line)
        for line in (tmp_path / ("e" * 32) / "1" / "actions.jsonl").read_text().splitlines()
    ]
    assert {action["outcome"] for action in actions} == {"ok"}, "a control was blocked or failed"
    shots = [a for a in actions if a["kind"] == "screenshot"]
    assert len(shots) == len(SCRIPTS[journey])
    assert result.outcome == "passed" and result.findings == []


@pytest.mark.parametrize(
    "oracle", OSCAR_ORACLES.for_journey("search") + OSCAR_ORACLES.for_journey("cart")
)
async def test_every_oracle_passes_on_the_real_shop(oscar, tmp_path, oracle):
    async with Gateway(
        oscar_scope(oscar), job_id="f" * 32, attempt=1, artifacts=tmp_path
    ) as gateway:
        verdict = await OSCAR_ORACLES.run(oracle, gateway)
    assert verdict.status == "pass", verdict
