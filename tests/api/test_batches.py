"""`POST /batches` and `GET /batches/{id}`: one Swarm of specialists under one batch id."""

import sqlite3
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from src.api.app import create_app

ORIGIN = "http://127.0.0.1:8011"
ALL = ["login", "search", "cart"]


@contextmanager
def api(tmp_path, benchmark="shop"):
    db = str(tmp_path / "api.sqlite3")
    app = create_app(db, auto_dispatch=False, benchmark_url=ORIGIN, benchmark=benchmark)
    with TestClient(app) as client:
        yield client, db


def body(**changes):
    return {"target_url": ORIGIN, "journeys": ALL, "authorized": True, **changes}


def job_count(db: str) -> int:
    with sqlite3.connect(db) as connection:
        return connection.execute("SELECT count(*) FROM jobs").fetchone()[0]


def test_a_batch_enqueues_one_job_per_journey_and_reads_back(tmp_path):
    with api(tmp_path) as (client, db):
        created = client.post("/batches", json=body())
        assert created.status_code == 201, created.text
        batch = created.json()
        assert len(batch["id"]) == 32
        assert [job["journey"] for job in batch["jobs"]] == ALL
        assert {job["state"] for job in batch["jobs"]} == {"PENDING"}
        assert len({job["id"] for job in batch["jobs"]}) == 3
        read = client.get(f"/batches/{batch['id']}")
        assert read.status_code == 200
        assert read.json() == batch
        for job in batch["jobs"]:
            single = client.get(f"/jobs/{job['id']}").json()
            assert single["request"]["journey"] == job["journey"]
            assert single["request"]["target_url"] == ORIGIN
        assert job_count(db) == 3


def test_a_batch_keeps_the_timeout_it_was_given(tmp_path):
    with api(tmp_path) as (client, _):
        batch = client.post("/batches", json=body(journeys=["cart"], timeout_seconds=42)).json()
        job = client.get(f"/jobs/{batch['jobs'][0]['id']}").json()
        assert job["request"]["timeout_seconds"] == 42


@pytest.mark.parametrize(
    ("changes", "detail"),
    [
        ({"target_url": "http://127.0.0.1:8012"}, "Target differs from configured benchmark"),
        ({"journeys": ["login", "login"]}, "Swarm journeys must be 1 to 3 distinct journeys"),
        ({"journeys": ALL + ["cart"]}, "Swarm journeys must be 1 to 3 distinct journeys"),
        ({"journeys": []}, "Swarm journeys must be 1 to 3 distinct journeys"),
        ({"journeys": ["login", "checkout"]}, None),
        ({"authorized": False}, None),
        ({"target_url": "http://example.com:8011"}, None),
    ],
)
def test_a_bad_batch_is_refused_and_enqueues_nothing(tmp_path, changes, detail):
    with api(tmp_path) as (client, db):
        response = client.post("/batches", json=body(**changes))
        assert response.status_code == 422, response.text
        if detail is not None:
            assert response.json()["detail"] == detail
        assert job_count(db) == 0


@pytest.mark.parametrize("site", ["login-fixture", "oscar"])
def test_only_the_benchmark_shop_runs_a_swarm(tmp_path, site):
    with api(tmp_path, site) as (client, db):
        journeys = ["search", "cart"] if site == "oscar" else ["login"]
        response = client.post("/batches", json=body(journeys=journeys))
        assert response.status_code == 422
        assert response.json()["detail"] == "Swarm runs on the benchmark shop only"
        assert job_count(db) == 0


def test_an_unknown_batch_is_not_found(tmp_path):
    with api(tmp_path) as (client, _):
        assert client.get("/batches/" + "0" * 32).status_code == 404
        assert client.get("/batches/not-a-batch").status_code == 404


def test_single_jobs_are_unchanged(tmp_path):
    with api(tmp_path) as (client, _):
        response = client.post(
            "/jobs", json={"target_url": ORIGIN, "authorized": True, "journey": "cart"}
        )
        assert response.status_code == 201
        assert response.json()["request"]["journey"] == "cart"
