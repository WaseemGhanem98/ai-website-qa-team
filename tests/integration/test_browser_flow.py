import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api.app import create_app
from tests.conftest import benchmark_server


@pytest.mark.parametrize("broken,expected", [(False, "passed"), (True, "bug_candidate")])
def test_api_queue_real_browser_persistence(tmp_path, broken, expected):
    with benchmark_server(broken) as origin:
        app = create_app(
            str(tmp_path / "qa.sqlite3"), benchmark_url=origin, artifacts=tmp_path / "artifacts"
        )
        with TestClient(app) as client:
            response = client.post("/jobs", json={"target_url": origin, "authorized": True})
            assert response.status_code == 201
            identifier = response.json()["id"]
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                job = client.get(f"/jobs/{identifier}").json()
                if job["state"] not in {"PENDING", "RUNNING"}:
                    break
                time.sleep(0.05)
            assert job["state"] == "COMPLETED", job
            result = client.get(f"/jobs/{identifier}/result").json()
            assert result["outcome"] == expected
            assert result["observed"] == ("Login rejected" if broken else "Welcome qa-user")
            assert result["verification"] == "not_independently_verified"
            for artifact in result["artifacts"]:
                assert Path(artifact).stat().st_size > 100
            assert job["attempt"] == 1


def test_benchmark_redirect_never_contacts_other_origin(tmp_path):
    from threading import Event

    from fastapi import FastAPI
    from fastapi.responses import RedirectResponse

    target_hit = Event()
    redirect_served = Event()
    destination = FastAPI()

    @destination.get("/outside-scope")
    def outside_scope():
        target_hit.set()
        return {"unexpected": True}

    with benchmark_server(app=destination) as target_origin:
        redirecting_fixture = FastAPI()

        @redirecting_fixture.get("/")
        def redirect():
            redirect_served.set()
            return RedirectResponse(target_origin + "/outside-scope")

        with benchmark_server(app=redirecting_fixture) as origin:
            app = create_app(
                str(tmp_path / "qa.sqlite3"), benchmark_url=origin, artifacts=tmp_path / "artifacts"
            )
            with TestClient(app) as client:
                response = client.post("/jobs", json={"target_url": origin, "authorized": True})
                assert response.status_code == 201
                identifier = response.json()["id"]
                deadline = time.monotonic() + 25
                while time.monotonic() < deadline:
                    job = client.get(f"/jobs/{identifier}").json()
                    if job["state"] not in {"PENDING", "RUNNING"}:
                        break
                    time.sleep(0.05)
                assert redirect_served.is_set()
                assert not target_hit.is_set()
                assert job["state"] == "FAILED", job
                assert job["result"] is None
