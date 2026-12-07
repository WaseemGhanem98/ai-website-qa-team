"""The web tier's Swarm button: one form, three specialist jobs, one page, one cancel."""

import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from frontend.web.app import _swarm_card, create_web
from frontend.web.client import ControlPlaneClient
from frontend.web.users import User, UserStore
from src.api.app import create_app
from tests.conftest import benchmark_server
from tests.frontend.test_web import ALICE, BOB, _timed_job, csrf, login

SHOP = "http://127.0.0.1:8011"
ALL = ("login", "search", "cart")


@contextmanager
def shop_stack(tmp_path: Path, journeys: tuple[str, ...] = ALL):
    """The shop-mode API without dispatch, so jobs stay queued for the page and cancel."""
    db = str(tmp_path / "api.sqlite3")
    api = create_app(db, auto_dispatch=False, benchmark_url=SHOP, benchmark="shop")
    with benchmark_server(app=api) as api_url:
        users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
        for name, password, tenant in (ALICE, BOB):
            users.add(name, password, tenant)
        web = create_web(
            users=users,
            api_url=api_url,
            target_url=SHOP,
            artifacts=tmp_path / "artifacts",
            journeys=journeys,
        )
        web.state.api_url = api_url  # for tests that reach behind the web tier
        web.state.users = users
        yield web, db


def api_jobs(db: str) -> dict[str, str]:
    with sqlite3.connect(db) as connection:
        return dict(connection.execute("SELECT id, state FROM jobs").fetchall())


def start_swarm(client: TestClient) -> str:
    response = client.post(
        "/swarm", data={"csrf": csrf(client), "authorized": "yes"}, follow_redirects=False
    )
    assert response.status_code == 303, response.text
    location = response.headers["location"]
    assert re.fullmatch(r"/swarm/[0-9a-f]{32}", location)
    return location.rsplit("/", 1)[1]


def test_the_new_job_form_offers_the_swarm_with_the_same_token_and_consent(tmp_path):
    with shop_stack(tmp_path) as (web, _), TestClient(web) as client:
        login(client, ALICE)
        page = client.get("/jobs/new").text
        form = re.search(r'<form method="post" action="/jobs".*?</form>', page, re.S)
        assert form, page
        assert 'formaction="/swarm"' in form.group(0)
        assert "Run all three (Swarm)" in form.group(0)
        assert "Authentication Agent" in form.group(0)
        assert "Search Agent" in form.group(0)
        assert "Commerce Agent" in form.group(0)
        assert form.group(0).count('name="csrf"') == 1
        assert form.group(0).count('name="authorized"') == 1


def test_the_swarm_is_not_offered_without_all_three_journeys(tmp_path):
    with shop_stack(tmp_path, journeys=("login",)) as (web, db), TestClient(web) as client:
        login(client, ALICE)
        assert "/swarm" not in client.get("/jobs/new").text
        refused = client.post("/swarm", data={"csrf": csrf(client), "authorized": "yes"})
        assert refused.status_code == 422
        assert api_jobs(db) == {}


def test_a_swarm_starts_three_owned_jobs_and_shows_one_card_each(tmp_path):
    with shop_stack(tmp_path) as (web, db), TestClient(web) as client:
        login(client, ALICE)
        batch = start_swarm(client)
        page = client.get(f"/swarm/{batch}")
        assert page.status_code == 200
        html = page.text
        assert '<meta http-equiv="refresh" content="2">' in html
        cards = re.findall(
            r'<article class="card swarm-card">.*?<h2>([^<]+)</h2>.*?'
            r'href="/jobs/([0-9a-f]{32})"',
            html,
            re.S,
        )
        assert [name for name, _ in cards] == [
            "Authentication Agent",
            "Search Agent",
            "Commerce Agent",
        ]
        assert "Login" in html and "Search" in html and "Cart" in html
        jobs = {job for _, job in cards}
        assert jobs == set(api_jobs(db))
        listed = client.get("/jobs").text
        for job in jobs:
            assert client.get(f"/jobs/{job}").status_code == 200
            assert f'href="/jobs/{job}"' in listed
        assert html.count("PENDING") >= 3


def test_a_swarm_needs_a_valid_csrf_token(tmp_path):
    with shop_stack(tmp_path) as (web, db), TestClient(web) as client:
        login(client, ALICE)
        response = client.post("/swarm", data={"csrf": "forged", "authorized": "yes"})
        assert response.status_code == 403
        assert api_jobs(db) == {}


def test_a_swarm_needs_the_authorization_attestation(tmp_path):
    with shop_stack(tmp_path) as (web, db), TestClient(web) as client:
        login(client, ALICE)
        response = client.post("/swarm", data={"csrf": csrf(client)})
        assert response.status_code == 422
        assert "Confirm" in response.text
        assert api_jobs(db) == {}


def test_another_tenant_and_a_logged_out_client_cannot_see_or_cancel_a_swarm(tmp_path):
    with shop_stack(tmp_path) as (web, db):
        with TestClient(web) as alice:
            login(alice, ALICE)
            batch = start_swarm(alice)
        with TestClient(web) as bob:
            login(bob, BOB)
            assert bob.get(f"/swarm/{batch}").status_code == 404
            token = csrf(bob)
            cancel = bob.post(f"/swarm/{batch}/cancel", data={"csrf": token})
            assert cancel.status_code == 404
            assert bob.get("/swarm/not-a-batch").status_code == 404
        with TestClient(web) as anonymous:
            for response in (
                anonymous.get(f"/swarm/{batch}", follow_redirects=False),
                anonymous.post(f"/swarm/{batch}/cancel", follow_redirects=False),
                anonymous.post("/swarm", follow_redirects=False),
            ):
                assert response.status_code == 303
                assert response.headers["location"] == "/login"
        assert set(api_jobs(db).values()) == {"PENDING"}


def test_cancel_all_cancels_every_active_job_and_needs_csrf(tmp_path):
    with shop_stack(tmp_path) as (web, db), TestClient(web) as client:
        login(client, ALICE)
        batch = start_swarm(client)
        forged = client.post(f"/swarm/{batch}/cancel", data={"csrf": "forged"})
        assert forged.status_code == 403
        assert set(api_jobs(db).values()) == {"PENDING"}
        page = client.get(f"/swarm/{batch}").text
        assert f'action="/swarm/{batch}/cancel"' in page
        token = csrf(client, f"/swarm/{batch}")
        done = client.post(f"/swarm/{batch}/cancel", data={"csrf": token}, follow_redirects=False)
        assert done.status_code == 303
        assert done.headers["location"] == f"/swarm/{batch}"
        assert set(api_jobs(db).values()) == {"CANCELLED"}
        after = client.get(f"/swarm/{batch}").text
        assert 'http-equiv="refresh"' not in after
        assert f'action="/swarm/{batch}/cancel"' not in after
        # A second click finds nothing active and changes nothing.
        again = client.post(f"/swarm/{batch}/cancel", data={"csrf": token}, follow_redirects=False)
        assert again.status_code == 303


def test_an_old_web_database_loads_and_records_batches(tmp_path):
    path = tmp_path / "old.sqlite3"
    with sqlite3.connect(path) as db:
        db.executescript(
            """CREATE TABLE users (
                   username TEXT PRIMARY KEY, tenant TEXT NOT NULL,
                   salt BLOB NOT NULL, hash BLOB NOT NULL, iterations INTEGER NOT NULL);
               CREATE TABLE sessions (
                   token_hash TEXT PRIMARY KEY, username TEXT NOT NULL REFERENCES users,
                   csrf TEXT NOT NULL, expires REAL NOT NULL);
               CREATE TABLE jobs (
                   job_id TEXT PRIMARY KEY, tenant TEXT NOT NULL,
                   username TEXT NOT NULL, created REAL NOT NULL);
               CREATE TABLE login_failures (
                   key TEXT PRIMARY KEY, count INTEGER NOT NULL,
                   window_start REAL NOT NULL);
               INSERT INTO jobs VALUES ('a' || hex(zeroblob(15)) || '0', 'team-a', 'alice', 1);"""
        )
    store = UserStore(str(path), iterations=1000)
    alice, bob = User("alice", "team-a"), User("bob", "team-b")
    old_job = store.jobs_for(alice)[0]
    assert store.owns(alice, old_job)
    jobs = ["1" * 32, "2" * 32, "3" * 32]
    store.record_batch("b" * 32, jobs, alice)
    assert store.owns_batch(alice, "b" * 32)
    assert not store.owns_batch(bob, "b" * 32)
    assert not store.owns_batch(alice, "c" * 32)
    assert all(store.owns(alice, job) for job in jobs)
    assert not any(store.owns(bob, job) for job in jobs)
    # Opening it again is harmless.
    assert UserStore(str(path), iterations=1000).owns_batch(alice, "b" * 32)


def test_cancel_all_leaves_the_users_other_jobs_alone(tmp_path):
    with shop_stack(tmp_path) as (web, db), TestClient(web) as client:
        login(client, ALICE)
        single = (
            client.post(
                "/jobs",
                data={"csrf": csrf(client), "authorized": "yes", "journey": "cart"},
                follow_redirects=False,
            )
            .headers["location"]
            .rsplit("/", 1)[1]
        )
        batch = start_swarm(client)
        token = csrf(client, f"/swarm/{batch}")
        assert client.post(f"/swarm/{batch}/cancel", data={"csrf": token}).status_code == 200
        states = api_jobs(db)
        assert states.pop(single) == "PENDING"
        assert set(states.values()) == {"CANCELLED"}


def test_cancel_all_skips_a_job_that_finished_before_the_click(tmp_path, monkeypatch):
    with shop_stack(tmp_path) as (web, db), TestClient(web) as client:
        login(client, ALICE)
        batch = start_swarm(client)
        token = csrf(client, f"/swarm/{batch}")
        original = ControlPlaneClient.cancel
        finished: list[str] = []

        async def finish_first(self, job_id):
            if not finished:  # the job completes between the listing and its cancel
                finished.append(job_id)
                with sqlite3.connect(db) as connection:
                    connection.execute("UPDATE jobs SET state='COMPLETED' WHERE id=?", (job_id,))
            return await original(self, job_id)

        monkeypatch.setattr(ControlPlaneClient, "cancel", finish_first)
        done = client.post(f"/swarm/{batch}/cancel", data={"csrf": token}, follow_redirects=False)
        assert done.status_code == 303
        assert done.headers["location"] == f"/swarm/{batch}"
        states = api_jobs(db)
        assert states.pop(finished[0]) == "COMPLETED"
        assert list(states.values()) == ["CANCELLED", "CANCELLED"]


def test_a_batch_job_the_user_does_not_own_is_neither_shown_nor_cancelled(tmp_path):
    with shop_stack(tmp_path) as (web, db), TestClient(web) as client:
        batch = httpx.post(
            f"{web.state.api_url}/batches",
            json={"target_url": SHOP, "journeys": list(ALL), "authorized": True},
        ).json()
        jobs = [job["id"] for job in batch["jobs"]]
        users = web.state.users
        users.record_batch(batch["id"], jobs[:2], User(ALICE[0], ALICE[2]))
        users.record_job(jobs[2], User(BOB[0], BOB[2]))
        login(client, ALICE)
        page = client.get(f"/swarm/{batch['id']}").text
        assert page.count('class="card swarm-card"') == 2
        assert jobs[2] not in page
        token = csrf(client, f"/swarm/{batch['id']}")
        client.post(f"/swarm/{batch['id']}/cancel", data={"csrf": token})
        states = api_jobs(db)
        assert [states[job] for job in jobs] == ["CANCELLED", "CANCELLED", "PENDING"]


@pytest.mark.parametrize("bad", ["job", "batch"])
def test_odd_ids_from_the_api_still_leave_the_real_jobs_visible(tmp_path, monkeypatch, bad):
    original = ControlPlaneClient.create_batch
    created: dict = {}

    async def odd(self, *args):
        batch = await original(self, *args)
        created.update(batch)
        changed = {**batch, "jobs": [dict(job) for job in batch["jobs"]]}
        if bad == "job":
            changed["jobs"][1]["id"] = "<b>not-an-id</b>"
        else:
            changed["id"] = "<b>not-a-batch</b>"
        return changed

    monkeypatch.setattr(ControlPlaneClient, "create_batch", odd)
    with shop_stack(tmp_path) as (web, _), TestClient(web) as client:
        login(client, ALICE)
        response = client.post(
            "/swarm", data={"csrf": csrf(client), "authorized": "yes"}, follow_redirects=False
        )
        real = [job["id"] for job in created["jobs"]]
        kept = [real[0], real[2]] if bad == "job" else real
        listed = client.get("/jobs").text
        for job in kept:
            assert f'href="/jobs/{job}"' in listed
            assert client.get(f"/jobs/{job}").status_code == 200
        if bad == "job":
            assert response.status_code == 303
            assert response.headers["location"] == f"/swarm/{created['id']}"
            page = client.get(f"/swarm/{created['id']}").text
            assert page.count('class="card swarm-card"') == 2
            assert "<b>not-an-id</b>" not in page
        else:
            assert response.status_code == 502
            assert "&lt;b&gt;not-a-batch&lt;/b&gt;" in response.text
            assert "<b>not-a-batch</b>" not in response.text
            assert "Jobs page" in response.text


@pytest.mark.parametrize(
    ("result", "shows_usage"),
    [
        ({"cost_microusd": 12_500, "input_tokens": 4200, "output_tokens": 150}, True),
        ({"outcome": "passed"}, False),
    ],
)
def test_swarm_card_shows_usage_only_when_the_result_records_it(result, shows_usage):
    job = _timed_job("a" * 32, "COMPLETED") | {"result": result}
    card = _swarm_card(job, {"verified": []}, "COMPLETED", 2.0).html
    assert ('class="swarm-usage"' in card) is shows_usage
    if shows_usage:
        assert "<dt>Settled cost</dt><dd>$0.0125</dd>" in card
        assert "<dt>Tokens in / out</dt><dd>4,200 / 150</dd>" in card
    else:
        assert "Settled cost" not in card and "Tokens in / out" not in card
