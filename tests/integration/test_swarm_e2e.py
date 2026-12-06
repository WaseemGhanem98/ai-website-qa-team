"""A Swarm from the web button to three verified reports, with the three detectors overlapping.

Real processes and real Chromium: the shop on loopback, the shop-mode API with the free
scripted team detector at concurrency 3, and the web tier in front of it. No model is called.
"""

import time

import httpx
from fastapi.testclient import TestClient

from benchmark.shop.app import create_shop
from frontend.web.app import create_web
from frontend.web.users import UserStore
from src.api.app import create_app
from src.control_plane.store import Store
from tests.conftest import benchmark_server
from tests.frontend.test_swarm_web import start_swarm
from tests.frontend.test_web import ALICE, login


def test_a_swarm_runs_three_specialists_at_once_and_each_gets_a_report(tmp_path):
    shop = create_shop(frozenset({"cart.total_ignores_quantity"}))
    db = str(tmp_path / "api.sqlite3")
    with benchmark_server(app=shop.app) as site:
        api = create_app(
            db,
            benchmark_url=site,
            benchmark="shop",
            artifacts=tmp_path / "artifacts",
            concurrency=3,
            shop_detector="scripted-team",
        )
        with benchmark_server(app=api) as api_url:
            users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
            users.add(*ALICE)
            web = create_web(
                users=users,
                api_url=api_url,
                target_url=site,
                artifacts=tmp_path / "artifacts",
                journeys=("login", "search", "cart"),
            )
            with TestClient(web) as client:
                login(client, ALICE)
                batch = start_swarm(client)
                deadline = time.monotonic() + 150
                reports: dict[str, dict] = {}
                jobs = httpx.get(f"{api_url}/batches/{batch}").json()["jobs"]
                while time.monotonic() < deadline and len(reports) < 3:
                    for job in jobs:
                        state = httpx.get(f"{api_url}/jobs/{job['id']}").json()["state"]
                        assert state in {"PENDING", "RUNNING", "COMPLETED"}, state
                        report = httpx.get(f"{api_url}/jobs/{job['id']}/report")
                        if report.status_code == 200:
                            reports[job["journey"]] = report.json()
                    time.sleep(0.2)
                assert set(reports) == {"login", "search", "cart"}
                page = client.get(f"/swarm/{batch}").text
                assert 'http-equiv="refresh"' not in page
                assert page.count('class="card swarm-card"') == 3
                cart = reports["cart"]
                assert [item["oracle_id"] for item in cart["verified"]] == [
                    "cart.total_reflects_quantity"
                ]
    collected = Store(db).collect(batch)
    assert collected.done
    intervals = []
    for task in collected.tasks:
        (attempt,) = task.attempts
        assert attempt.finished_at is not None
        assert attempt.worker.startswith("scripted-team-")
        intervals.append((attempt.started_at, attempt.finished_at))
    assert len({task.attempts[0].worker for task in collected.tasks}) == 3
    # All three detectors were running at one moment: the latest start precedes the earliest end.
    assert max(start for start, _ in intervals) < min(end for _, end in intervals), intervals
