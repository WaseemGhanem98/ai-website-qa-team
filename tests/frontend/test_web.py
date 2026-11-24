"""Web tier: authentication, tenant isolation, job workflow and artifact access."""

import hashlib
import re
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from frontend.web.app import create_web
from frontend.web.users import UserStore
from src.api.app import create_app
from tests.conftest import benchmark_server

ALICE = ("alice", "alice-test-password", "team-a")
BOB = ("bob", "bob-test-password", "team-b")


@contextmanager
def stack(tmp_path: Path, *, dispatch: bool = True):
    with benchmark_server() as fixture:
        api = create_app(
            str(tmp_path / "api.sqlite3"),
            auto_dispatch=dispatch,
            benchmark_url=fixture,
            artifacts=tmp_path / "artifacts",
        )
        with benchmark_server(app=api) as api_url:
            users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
            for name, password, tenant in (ALICE, BOB):
                users.add(name, password, tenant)
            web = create_web(
                users=users,
                api_url=api_url,
                target_url=fixture,
                artifacts=tmp_path / "artifacts",
            )
            yield web, fixture


def login(client: TestClient, user: tuple[str, str, str]) -> None:
    response = client.post(
        "/login", data={"username": user[0], "password": user[1]}, follow_redirects=False
    )
    assert response.status_code == 303, response.text


def csrf(client: TestClient, path: str = "/jobs/new") -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', client.get(path).text)
    assert match, "form has no CSRF token"
    return match.group(1)


def create_job(client: TestClient) -> str:
    response = client.post(
        "/jobs",
        data={"csrf": csrf(client), "authorized": "yes", "journey": "login"},
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    return response.headers["location"].rsplit("/", 1)[1]


def wait_done(client: TestClient, job: str) -> str:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        state = client.get(f"/jobs/{job}/status.json").json()["state"]
        if state not in {"PENDING", "RUNNING"}:
            return state
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def test_pages_require_login(tmp_path):
    with stack(tmp_path, dispatch=False) as (web, _), TestClient(web) as client:
        for path in ("/", "/jobs", "/jobs/new", f"/jobs/{'a' * 32}"):
            response = client.get(path, follow_redirects=False)
            assert response.status_code == 303 and response.headers["location"] == "/login"
        assert client.get(f"/jobs/{'a' * 32}/status.json").status_code == 401


def test_login_logout_and_cookie_flags(tmp_path):
    with stack(tmp_path, dispatch=False) as (web, _), TestClient(web) as client:
        bad = client.post("/login", data={"username": "alice", "password": "nope"})
        assert bad.status_code == 401 and "Invalid username or password" in bad.text
        response = client.post(
            "/login", data={"username": ALICE[0], "password": ALICE[1]}, follow_redirects=False
        )
        cookie = response.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie
        assert client.get("/jobs").status_code == 200
        client.post("/logout", data={"csrf": csrf(client, "/jobs")})
        assert client.get("/jobs", follow_redirects=False).status_code == 303


def test_passwords_are_hashed(tmp_path):
    store = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
    store.add("carol", "carol-test-password", "team-c")
    raw = (tmp_path / "web.sqlite3").read_bytes()
    assert b"carol-test-password" not in raw
    assert store.authenticate("carol", "carol-test-password") is not None
    assert store.authenticate("carol", "wrong") is None
    with pytest.raises(ValueError):
        store.add("carol", "another-password", "team-c")


def test_job_creation_needs_attestation_and_csrf_and_ignores_target(tmp_path):
    with stack(tmp_path, dispatch=False) as (web, fixture), TestClient(web) as client:
        login(client, ALICE)
        page = client.get("/jobs/new").text
        assert fixture in page and 'name="target_url"' not in page
        no_csrf = client.post("/jobs", data={"authorized": "yes", "journey": "login"})
        assert no_csrf.status_code == 403
        no_consent = client.post("/jobs", data={"csrf": csrf(client), "journey": "login"})
        assert no_consent.status_code == 422
        hostile = client.post(
            "/jobs",
            data={
                "csrf": csrf(client),
                "authorized": "yes",
                "journey": "login",
                "target_url": "http://169.254.169.254/",
            },
            follow_redirects=False,
        )
        assert hostile.status_code == 303
        job = hostile.headers["location"].rsplit("/", 1)[1]
        assert fixture in client.get(f"/jobs/{job}").text


def test_tenants_cannot_see_or_touch_each_others_jobs(tmp_path):
    with stack(tmp_path, dispatch=False) as (web, _):
        with TestClient(web) as alice:
            login(alice, ALICE)
            job = create_job(alice)
            assert job in alice.get("/jobs").text
        with TestClient(web) as bob:
            login(bob, BOB)
            assert job not in bob.get("/jobs").text
            assert bob.get(f"/jobs/{job}").status_code == 404
            assert bob.get(f"/jobs/{job}/status.json").status_code == 404
            token = csrf(bob, "/jobs")
            assert bob.post(f"/jobs/{job}/cancel", data={"csrf": token}).status_code == 404
            assert bob.get(f"/jobs/{job}/artifacts/login.png").status_code == 404


def test_owner_can_cancel_a_pending_job(tmp_path):
    with stack(tmp_path, dispatch=False) as (web, _), TestClient(web) as client:
        login(client, ALICE)
        job = create_job(client)
        token = csrf(client, f"/jobs/{job}")
        response = client.post(f"/jobs/{job}/cancel", data={"csrf": token})
        assert response.status_code == 200
        assert client.get(f"/jobs/{job}/status.json").json()["state"] == "CANCELLED"


def test_end_to_end_job_progress_result_and_screenshot(tmp_path):
    with stack(tmp_path) as (web, _), TestClient(web) as client:
        login(client, ALICE)
        job = create_job(client)
        running = client.get(f"/jobs/{job}").text
        assert 'http-equiv="refresh"' in running or "COMPLETED" in running
        assert wait_done(client, job) == "COMPLETED"
        page = client.get(f"/jobs/{job}").text
        assert "passed" in page and "Not independently verified" in page
        assert 'http-equiv="refresh"' not in page
        # Screenshot names come from the worker; read the one the page links.
        name = re.search(rf'src="/jobs/{job}/artifacts/([^"]+)"', page)
        assert name, "result page shows no screenshot"
        shot = client.get(f"/jobs/{job}/artifacts/{name.group(1)}")
        assert shot.status_code == 200 and shot.headers["content-type"] == "image/png"
        assert shot.content.startswith(b"\x89PNG")
        for name in ("trace.zip", "..%2F..%2Fapi.sqlite3", "missing.png"):
            assert client.get(f"/jobs/{job}/artifacts/{name}").status_code == 404
        headers = client.get("/jobs").headers
        assert "default-src 'self'" in headers["content-security-policy"]
        assert headers["x-frame-options"] == "DENY"


def test_shop_journey_shows_the_verified_report(tmp_path):
    from benchmark.shop.app import create_shop

    shop = create_shop(frozenset({"cart.total_ignores_quantity"}))
    with benchmark_server(app=shop.app) as site:
        api = create_app(
            str(tmp_path / "api.sqlite3"),
            benchmark_url=site,
            benchmark="shop",
            artifacts=tmp_path / "artifacts",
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
                assert '<option value="cart">' in client.get("/jobs/new").text
                response = client.post(
                    "/jobs",
                    data={"csrf": csrf(client), "authorized": "yes", "journey": "cart"},
                    follow_redirects=False,
                )
                job = response.headers["location"].rsplit("/", 1)[1]
                deadline = time.monotonic() + 150
                page = ""
                while time.monotonic() < deadline:
                    page = client.get(f"/jobs/{job}").text
                    if "Verified findings" in page:
                        break
                    time.sleep(0.3)
                bad = client.post(
                    "/jobs",
                    data={"csrf": csrf(client), "authorized": "yes", "journey": "checkout"},
                )
    assert "Verified findings (1)" in page
    assert "cart.total_reflects_quantity" in page
    assert "Expected: Total: $24.00" in page and "Observed: Total: $12.00" in page
    assert bad.status_code == 422


def test_expired_sessions_are_refused_and_deleted(tmp_path):
    import sqlite3

    store = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
    user = store.add(*ALICE)
    live = store.start_session(user, 60)
    expired = store.start_session(user, -1)
    assert store.session(live) is not None
    assert store.session(expired) is None
    with sqlite3.connect(tmp_path / "web.sqlite3") as db:
        stored = {row[0] for row in db.execute("SELECT token_hash FROM sessions")}
    assert stored == {hashlib.sha256(live.encode()).hexdigest()}


@pytest.mark.parametrize(
    ("username", "password", "tenant"),
    [
        ("Alice", "alice-test-password", "team-a"),
        ("a", "alice-test-password", "team-a"),
        ("alice'--", "alice-test-password", "team-a"),
        ("alice", "short-pass1", "team-a"),
        ("alice", "alice-test-password", "Team A"),
    ],
)
def test_bad_usernames_tenants_and_short_passwords_are_refused(
    tmp_path, username, password, tenant
):
    store = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
    with pytest.raises(ValueError):
        store.add(username, password, tenant)
    assert store.authenticate(username, password) is None
