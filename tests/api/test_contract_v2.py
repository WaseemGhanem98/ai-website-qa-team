"""Minimal Contract v2: journeys, findings and usage, compatible with stored v1 results."""

import time
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from benchmark.shop.app import create_shop
from src.api.app import create_app
from src.control_plane.models import Finding, JobRequest, Result
from tests.conftest import benchmark_server

V1 = {
    "journey": "login",
    "outcome": "passed",
    "expected": "Welcome qa-user",
    "observed": "Welcome qa-user",
    "reproduction_steps": ["Open benchmark"],
    "severity": "none",
    "verification": "not_independently_verified",
    "artifacts": ["x.png"],
    "cost_microusd": 0,
}


def test_journeys_widen_and_stay_closed():
    for journey in ("login", "search", "cart"):
        assert JobRequest(target_url="http://127.0.0.1:9", authorized=True, journey=journey)
    with pytest.raises(ValidationError):
        JobRequest(target_url="http://127.0.0.1:9", authorized=True, journey="checkout")


def test_stored_v1_results_still_load():
    result = Result.model_validate(V1)
    assert result.findings == [] and result.input_tokens == 0


def test_findings_and_usage_are_validated():
    finding = Finding(
        finding_id="f1",
        journey="cart",
        title="Cart total mismatch",
        claim="Subtotal differs from price times quantity.",
        evidence_ref="a" * 32 + "/1/007-x.png#actions=1-7",
    )
    result = Result.model_validate(
        {
            **V1,
            "journey": "cart",
            "outcome": "bug_candidate",
            "severity": "high",
            "findings": [finding.model_dump()],
            "cost_microusd": 1234,
            "input_tokens": 10,
        }
    )
    assert result.findings[0].finding_id == "f1" and result.cost_microusd == 1234
    for bad in (
        {"cost_microusd": -1},
        {"findings": [{**finding.model_dump(), "finding_id": "Bad id"}]},
    ):
        with pytest.raises(ValidationError):
            Result.model_validate({**V1, **bad})


@contextmanager
def shop_api(tmp_path, dispatch: bool):
    shop = create_shop()
    with benchmark_server(app=shop.app) as site:
        app = create_app(
            str(tmp_path / "api.sqlite3"),
            auto_dispatch=dispatch,
            benchmark_url=site,
            benchmark="shop",
            artifacts=tmp_path / "artifacts",
        )
        with TestClient(app) as client:
            yield client, site


def test_login_fixture_mode_only_accepts_login(tmp_path):
    with TestClient(create_app(str(tmp_path / "api.sqlite3"), auto_dispatch=False)) as client:
        body = {"target_url": "http://127.0.0.1:8001", "authorized": True, "journey": "cart"}
        assert client.post("/jobs", json=body).status_code == 422
        job = client.post("/jobs", json={**body, "journey": "login"}).json()["id"]
        assert client.get(f"/jobs/{job}/report").status_code == 501  # no verifier configured


def test_shop_mode_runs_a_cart_job_through_the_baseline_detector(tmp_path):
    with shop_api(tmp_path, dispatch=True) as (client, site):
        body = {"target_url": site, "authorized": True, "journey": "cart", "timeout_seconds": 60}
        job = client.post("/jobs", json=body).json()
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            state = client.get(f"/jobs/{job['id']}").json()
            if state["state"] not in {"PENDING", "RUNNING"}:
                break
            time.sleep(0.1)
        assert state["state"] == "COMPLETED", state
        result = client.get(f"/jobs/{job['id']}/result").json()
    assert result["journey"] == "cart"
    assert result["outcome"] == "passed" and result["findings"] == []
