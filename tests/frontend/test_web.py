"""Web tier: authentication, tenant isolation, job workflow and artifact access."""

import hashlib
import re
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from frontend.web.app import create_web
from frontend.web.users import UserStore
from scripts.run_web import build_web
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
        if state not in {"PENDING", "RUNNING", "VERIFYING"}:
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
                assert (
                    '<input type="radio" name="journey" value="cart"'
                    in client.get("/jobs/new").text
                )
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
                # The finding's own evidence: the detector step that showed the bug and the
                # verifier's oracle failure, served by report index rather than by path.
                shots = re.findall(
                    rf'<img alt="(Detector|Verifier) screenshot ([^"]+)" '
                    rf'src="(/jobs/{job}/findings/\d+/evidence/\d+)"',
                    page,
                )
                assert "<figcaption>Detector screenshot</figcaption>" in page
                assert "<figcaption>Verifier screenshot</figcaption>" in page
                served = {name: client.get(url) for _, name, url in shots}
                assert all(
                    r.status_code == 200 and r.content.startswith(b"\x89PNG")
                    for r in served.values()
                )
                for missing in (
                    f"/jobs/{job}/findings/0/evidence/99",
                    f"/jobs/{job}/findings/9/evidence/0",
                ):
                    assert client.get(missing).status_code == 404
                # A screenshot changed after verification no longer matches its signed hash.
                verifier_url = next(url for who, _, url in shots if who == "Verifier")
                index = int(verifier_url.rsplit("/", 1)[1])
                report_json = httpx.get(f"{api_url}/jobs/{job}/report").json()
                detector_count = len(report_json["verified"][0]["detector_evidence"])
                ref = report_json["verified"][0]["verifier_evidence"][index - detector_count]
                tampered = tmp_path / "artifacts" / "verification" / ref["path"]
                tampered.write_bytes(tampered.read_bytes() + b"tampered")
                assert client.get(verifier_url).status_code == 404
            with TestClient(web) as bob_client:
                users.add(*BOB)
                login(bob_client, BOB)
                assert bob_client.get(shots[0][2]).status_code == 404
    assert "Verified findings (1)" in page
    assert "cart.total_reflects_quantity" in page
    assert "Expected: Total: $24.00" in page and "Observed: Total: $12.00" in page
    # The reproduced finding leads; the detector's raw output follows, without a warning
    # that would read as the tool doubting a finding its verifier reproduced.
    assert page.index("Verified findings") < page.index("Detector's raw output")
    assert "Not independently verified" not in page
    assert {who for who, _, _ in shots} == {"Detector", "Verifier"}
    assert any("set_mug_quantity_two" in name for name in served)
    assert any("oracle-failure" in name for name in served)
    assert bad.status_code == 422


@pytest.mark.parametrize(
    ("argv", "environ", "offered"),
    [
        ([], {}, {"login"}),
        ([], {"QA_BENCHMARK_KIND": "shop"}, {"login", "search", "cart"}),
        (["--journeys", "cart,search"], {"QA_BENCHMARK_KIND": "shop"}, {"search", "cart"}),
    ],
)
def test_runner_offers_the_journeys_of_the_benchmark(tmp_path, argv, environ, offered):
    # The documented runner must expose what the API runs, or users can only start Login jobs.
    db = str(tmp_path / "web.sqlite3")
    UserStore(db, iterations=1000).add(*ALICE)
    web = build_web(["--db", db, "--artifacts", str(tmp_path), *argv], environ)
    with TestClient(web) as client:
        login(client, ALICE)
        page = client.get("/jobs/new").text
    assert set(re.findall(r'<input type="radio" name="journey" value="([a-z]+)"', page)) == offered


def test_runner_rejects_unknown_journeys(tmp_path):
    with pytest.raises(SystemExit):
        build_web(["--db", str(tmp_path / "web.sqlite3"), "--journeys", "login,checkout"], {})


def test_evidence_reader_serves_only_hashed_screenshots_inside_its_root(tmp_path):
    from frontend.web.app import _read_evidence

    base = tmp_path / "artifacts"
    (base / ("a" * 32) / "1").mkdir(parents=True)
    shot = base / ("a" * 32) / "1" / "010-step.png"
    shot.write_bytes(b"\x89PNG fake")
    outside = tmp_path / "secret.png"
    outside.write_bytes(b"\x89PNG outside")

    def ref(path: str, data: bytes, **extra: object) -> dict[str, object]:
        digest = hashlib.sha256(data).hexdigest()
        fields = {"kind": "screenshot", "path": path, "sha256": digest, "job_id": "a" * 32}
        return fields | {"sensitive": False} | extra

    good = ref(f"{'a' * 32}/1/010-step.png", shot.read_bytes())
    assert _read_evidence(good, base.resolve(), "a" * 32, "Detector") == shot.read_bytes()
    rejected = [
        (ref("../secret.png", outside.read_bytes()), "Verifier"),  # escapes the root
        (good | {"sensitive": True}, "Verifier"),
        (good | {"kind": "trace"}, "Verifier"),
        (good | {"sha256": "0" * 64}, "Verifier"),
        (good | {"job_id": "b" * 32}, "Detector"),  # another job's detector evidence
    ]
    for candidate, who in rejected:
        assert _read_evidence(candidate, base.resolve(), "a" * 32, who) is None, candidate


class FakeClock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


def limited_web(tmp_path: Path, clock: FakeClock):
    users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
    for name, password, tenant in (ALICE, BOB):
        if users.authenticate(name, password) is None:
            users.add(name, password, tenant)
    return create_web(
        users=users,
        api_url="http://127.0.0.1:9",  # never called by the login form
        target_url="http://127.0.0.1:8001",
        artifacts=tmp_path / "artifacts",
        clock=clock,
    )


def attempt(client: TestClient, username: str, password: str) -> int:
    return client.post(
        "/login", data={"username": username, "password": password}, follow_redirects=False
    ).status_code


def test_repeated_failures_lock_the_username_even_for_the_right_password(tmp_path):
    clock = FakeClock()
    with TestClient(limited_web(tmp_path, clock)) as client:
        assert [attempt(client, "alice", "wrong-password!") for _ in range(5)] == [401] * 5
        locked = client.post("/login", data={"username": "alice", "password": ALICE[1]})
        assert locked.status_code == 429 and "Too many attempts" in locked.text
        assert "sid" not in client.cookies and "qa_session" not in str(client.cookies)
        assert attempt(client, "bob", BOB[1]) == 303  # another account is unaffected
        # Unknown names lock the same way, so the limit does not reveal which accounts exist.
        assert [attempt(client, "nobody", "wrong-password!") for _ in range(6)] == [401] * 5 + [429]
        clock.now += 15 * 60 + 1
        assert attempt(client, "alice", ALICE[1]) == 303


def test_success_resets_the_username_count(tmp_path):
    clock = FakeClock()
    with TestClient(limited_web(tmp_path, clock)) as client:
        for _ in range(2):
            assert [attempt(client, "alice", "wrong-password!") for _ in range(4)] == [401] * 4
            assert attempt(client, "alice", ALICE[1]) == 303


def test_one_client_spraying_many_usernames_is_limited_and_it_persists(tmp_path):
    clock = FakeClock()
    with TestClient(limited_web(tmp_path, clock)) as client:
        codes = [attempt(client, f"user{n:02d}", "wrong-password!") for n in range(20)]
        assert codes == [401] * 20
        # A successful login of the attacker's own account must not reset the client count.
        assert attempt(client, "bob", BOB[1]) == 429
    # A restart keeps the counts: they live in the web tier's database.
    with TestClient(limited_web(tmp_path, clock)) as client:
        assert attempt(client, "alice", ALICE[1]) == 429
        clock.now += 15 * 60 + 1
        assert attempt(client, "alice", ALICE[1]) == 303


def test_failure_rows_are_bounded_and_expired_rows_are_purged(tmp_path):
    import sqlite3

    from frontend.web.users import LoginLimits

    db = tmp_path / "web.sqlite3"
    store = UserStore(str(db), iterations=1000)
    limits = LoginLimits()
    store.record_login_failure("x" * 10_000, "y" * 10_000, 0.0, limits)
    with sqlite3.connect(db) as conn:
        keys = [row[0] for row in conn.execute("SELECT key FROM login_failures")]
    assert len(keys) == 2 and max(len(key) for key in keys) <= 80
    # Any later write purges rows whose window has expired.
    store.record_login_failure("alice", "127.0.0.1", limits.window_seconds + 1, limits)
    with sqlite3.connect(db) as conn:
        keys = sorted(row[0] for row in conn.execute("SELECT key FROM login_failures"))
    assert keys == ["client:127.0.0.1", "user:alice"]


def test_logging_in_to_your_own_account_does_not_reset_the_client_count(tmp_path):
    clock = FakeClock()
    with TestClient(limited_web(tmp_path, clock)) as client:
        assert [attempt(client, f"user{n:02d}", "wrong-password!") for n in range(19)] == [401] * 19
        assert attempt(client, "bob", BOB[1]) == 303  # the sprayer's own account, under the limit
        assert attempt(client, "user19", "wrong-password!") == 401  # the 20th failure
        assert attempt(client, "alice", ALICE[1]) == 429


def _unresolved(title: str, reason: str, claim: str = "Total looks wrong") -> dict[str, str]:
    return {
        "finding_id": title.lower().replace(" ", "-"),
        "journey": "cart",
        "title": title,
        "claim": "[untrusted detector claim] " + claim,
        "reason": reason,
    }


def test_rejected_claims_are_shown_apart_from_findings_and_undecided_claims():
    from frontend.web.app import _report_body

    job = {"id": "a" * 32, "state": "COMPLETED"}
    report = {
        "verified": [],
        "unresolved": [
            _unresolved("Phantom discount", "not_reproduced", "<script>alert(1)</script>"),
            _unresolved("Edited screenshot", "rejected_evidence"),
            _unresolved("Verifier crashed", "infra_error"),
            _unresolved("Strange code", "some_new_reason"),
        ],
    }
    page = _report_body(job, report)
    verified, rejected, undecided = (
        page.index("Verified findings (0)"),
        page.index("Rejected by the verifier (2)"),
        page.index("Not verified (2)"),
    )
    assert verified < rejected < undecided
    rejected_part, undecided_part = page[rejected:undecided], page[undecided:]
    # A rejected claim says why, in words, and shows the claim as untrusted text.
    assert "Phantom discount" in rejected_part and "Edited screenshot" in rejected_part
    assert "fresh browser" in rejected_part and "did not reproduce" in rejected_part
    assert "evidence" in rejected_part
    assert "&lt;script&gt;" in rejected_part and "<script>" not in page
    assert "Verifier crashed" in undecided_part and "Strange code" in undecided_part
    assert "some_new_reason" in undecided_part  # unknown reasons still show their code
    assert "not_reproduced" not in page and "Unresolved candidates" not in page


def test_report_without_unresolved_claims_shows_neither_section():
    from frontend.web.app import _report_body

    page = _report_body({"id": "a" * 32, "state": "COMPLETED"}, {"verified": [], "unresolved": []})
    assert "Rejected by the verifier" not in page and "Not verified" not in page


def test_documented_runner_ignores_forged_forwarded_addresses(tmp_path):
    # Every local client connects from 127.0.0.1, which uvicorn trusts for X-Forwarded-For
    # by default. If the runner honoured it, each request could pick its own client key.
    import socket
    import threading

    import uvicorn

    from scripts.run_web import build_web, server_config

    web = build_web(["--db", str(tmp_path / "web.sqlite3"), "--artifacts", str(tmp_path)], {})
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(server_config(web, port))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "web runner did not start"
        time.sleep(0.05)
    try:
        codes = [
            httpx.post(
                f"http://127.0.0.1:{port}/login",
                data={"username": f"user{n}", "password": "wrong-password!"},
                headers={"X-Forwarded-For": f"203.0.113.{n}"},
            ).status_code
            for n in range(21)
        ]
    finally:
        server.should_exit = True
        thread.join(timeout=10)
    assert codes[:20] == [401] * 20
    assert codes[20] == 429  # the 21st failure from this one client, whatever it claims


def test_documented_web_runner_disables_proxy_header_rewriting(monkeypatch):
    from scripts import run_web

    app = object()
    calls = []
    monkeypatch.setattr(run_web, "_create", lambda _: app)
    monkeypatch.setattr(run_web, "_parse", lambda *_: SimpleNamespace(port=8003))
    monkeypatch.setattr(
        run_web.uvicorn, "Server", lambda config: SimpleNamespace(run=lambda: calls.append(config))
    )
    run_web.main()
    (config,) = calls
    assert config.app is app
    assert (config.host, config.port, config.proxy_headers) == ("127.0.0.1", 8003, False)


def test_evidence_rejection_does_not_claim_the_site_was_clear():
    from frontend.web.app import _report_body

    job = {"id": "a" * 32, "state": "COMPLETED"}
    page = _report_body(job, {"unresolved": [_unresolved("Edited", "rejected_evidence")]})
    assert "Rejected by the verifier (1)" in page
    assert "evidence was missing" in page
    assert "found no bug" not in page


def _detected(outcome: str) -> dict[str, Any]:
    return {
        "id": "c" * 32,
        "state": "COMPLETED",
        "trace": [],
        "result": {
            "outcome": outcome,
            "severity": "high",
            "expected": "No generic QA check fails",
            "observed": "Subtotal does not match line items",
            "reproduction_steps": ["open_cart"],
            "artifacts": [],
        },
    }


def test_detector_output_is_not_flagged_as_unsure_once_the_verifier_has_reported():
    # A rehearsal of the outside-user session: under a reproduced finding, the detector's
    # section still said "Not independently verified", which reads as the tool being unsure.
    from frontend.web.app import _detector_body

    for outcome in ("bug_candidate", "passed"):
        reported = _detector_body(_detected(outcome), {"verified": [], "unresolved": []})
        assert "Not independently verified" not in reported
        assert f"Detector's raw output: {outcome}" in reported
        assert "Only the verified findings above were independently checked." in reported


def test_detector_output_keeps_its_warning_until_there_is_a_report():
    from frontend.web.app import _detector_body

    for report in (None, {"configured": False}):
        page = _detector_body(_detected("bug_candidate"), report)
        assert "Not independently verified" in page
        assert "Detector result: bug_candidate" in page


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


def test_web_completion_waits_for_the_independent_report(tmp_path):
    from fastapi import FastAPI, HTTPException

    api = FastAPI()
    job_id = "a" * 32
    report_status = 409

    @api.get("/jobs/{identifier}")
    def job(identifier: str):
        return {
            "id": identifier,
            "state": "COMPLETED",
            "attempt": 1,
            "trace": [],
            "request": {"target_url": "http://127.0.0.1:8001", "journey": "cart"},
        }

    @api.get("/jobs/{identifier}/report")
    def report(identifier: str):
        if report_status != 200:
            raise HTTPException(report_status)
        return {"verified": [], "unresolved": []}

    users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
    users.record_job(job_id, users.add(*ALICE))
    with benchmark_server(app=api) as api_url:
        web = create_web(users=users, api_url=api_url, target_url=api_url, artifacts=tmp_path)
        with TestClient(web) as client:
            login(client, ALICE)
            assert client.get(f"/jobs/{job_id}/status.json").json()["state"] == "VERIFYING"
            waiting = client.get(f"/jobs/{job_id}").text
            assert 'State: <span class="badge st-verifying">VERIFYING</span>' in waiting
            assert "Independent verification is running" in waiting
            assert "Offline benchmark · scripted detector (no model calls)." in waiting
            assert "COMPLETED" not in client.get("/jobs").text
            report_status = 404
            assert client.get(f"/jobs/{job_id}/status.json").status_code == 404
            assert "COMPLETED" not in client.get("/jobs").text
            report_status = 200
            assert client.get(f"/jobs/{job_id}/status.json").json()["state"] == "COMPLETED"
            assert "Verified findings (0)" in client.get(f"/jobs/{job_id}").text


def test_web_control_plane_outage_is_a_controlled_response(tmp_path):
    import socket

    users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
    users.record_job("a" * 32, users.add(*ALICE))
    with socket.socket() as offline:
        offline.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{offline.getsockname()[1]}"
        web = create_web(users=users, api_url=url, target_url=url, artifacts=tmp_path)
        with TestClient(web, raise_server_exceptions=False) as client:
            login(client, ALICE)
            assert "UNAVAILABLE" in client.get("/jobs").text
            assert client.get(f"/jobs/{'a' * 32}").status_code == 502
            assert client.get(f"/jobs/{'a' * 32}/status.json").status_code == 502


# Outside-user rehearsal on main (2026-11-27): each fix below has a test written first.


def _verified(claim: str = "[untrusted detector claim] Line items add up to 24.00") -> dict:
    shot = {"kind": "screenshot", "sensitive": False, "sha256": "0" * 64}
    return {
        "severity": "high",
        "title": "Subtotal does not match line items",
        "oracle_id": "cart.total_reflects_quantity",
        "expected": "Total: $24.00",
        "observed": "Total: $12.00",
        "steps": ["Navigate to /search?q=Ceramic"],
        "claim": claim,
        "detector_evidence": [{**shot, "path": "j/1/010-set_mug_quantity_two.png"}],
        "verifier_evidence": [{**shot, "path": "v/1/005-replay.png"}],
    }


def test_each_screenshot_caption_comes_before_its_image_and_links_to_full_size():
    # A caption printed under its image sat directly above the next one, so "Detector
    # screenshot" read as the heading of the first verifier screenshot.
    from frontend.web.app import _report_body

    job = {"id": "a" * 32, "state": "COMPLETED"}
    page = _report_body(job, {"verified": [_verified()], "unresolved": []})
    figures = re.findall(r"<figure[^>]*>(.*?)</figure>", page)
    assert len(figures) == 2
    for figure, who in zip(figures, ("Verifier", "Detector"), strict=True):
        assert figure.index(f"<figcaption>{who} screenshot</figcaption>") < figure.index("<img")
        src = re.search(r'<img [^>]*src="([^"]+)"', figure).group(1)
        assert f'<a href="{src}"' in figure, "screenshot does not open at full size"


def test_the_oracle_screenshot_leads_when_the_replay_differs_from_the_oracle_scenario():
    # Live AI run, 2026-12-03: the model added a notebook too, so the replay screenshot
    # showed Total $18.50 beside "Expected $24.00, Observed $12.00", which come from the
    # oracle's own mug-only check. The oracle's screenshot matches those numbers, so it leads.
    from frontend.web.app import _report_body

    finding = _verified()
    shot = finding["verifier_evidence"][0]
    finding["verifier_evidence"] = [shot, {**shot, "path": "v/6/006-oracle-failure.png"}]
    job = {"id": "a" * 32, "state": "COMPLETED"}
    page = _report_body(job, {"verified": [finding], "unresolved": []})
    figures = re.findall(r'<figure class="(\w+)">(.*?)</figure>', page)
    assert [
        (kind, re.search(r"<figcaption>(.*?)</figcaption>", body).group(1))
        for kind, body in figures
    ] == [
        ("lead", "Verifier screenshot"),
        ("thumb", "Verifier replay of the detector&#x27;s steps"),
        ("thumb", "Detector screenshot"),
    ]
    assert "006-oracle-failure.png" in figures[0][1] and "005-replay.png" in figures[1][1]


def test_the_detector_claim_is_labeled_in_plain_words():
    from frontend.web.app import _report_body

    job = {"id": "a" * 32, "state": "COMPLETED"}
    hostile = "[untrusted detector claim] <b>Total</b> is wrong"
    page = _report_body(
        job,
        {
            "verified": [_verified(hostile)],
            "unresolved": [_unresolved("Phantom discount", "not_reproduced", "<b>x</b>")],
        },
    )
    assert "[untrusted detector claim]" not in page
    assert page.count("Detector's note (not independently checked):") == 2
    assert "&lt;b&gt;Total&lt;/b&gt; is wrong" in page and "<b>" not in page


def test_detector_output_folds_away_once_the_verifier_has_reported():
    from frontend.web.app import _detector_body

    reported = _detector_body(_detected("bug_candidate"), {"verified": [], "unresolved": []})
    assert "<details><summary>Detector's raw output: bug_candidate</summary>" in reported
    assert reported.index("<details>") < reported.index("open_cart")
    # Before there is a report, the detector's result is all there is, so it stays open.
    waiting = _detector_body(_detected("bug_candidate"), None)
    assert "open_cart" in waiting and "<details><summary>Detector result" not in waiting


def _fake_jobs_api(jobs: dict[str, dict], reports: dict[str, dict]):
    from fastapi import FastAPI, HTTPException

    api = FastAPI()

    @api.get("/jobs/{identifier}")
    def job(identifier: str):
        return jobs[identifier]

    @api.get("/jobs/{identifier}/report")
    def report(identifier: str):
        if identifier not in reports:
            raise HTTPException(409)
        return reports[identifier]

    @api.post("/jobs/{identifier}/cancel")
    def cancel(identifier: str):
        raise HTTPException(409, "Job already finished")

    return api


def _job(job_id: str, state: str, journey: str) -> dict:
    return {
        "id": job_id,
        "state": state,
        "attempt": 1,
        "trace": [{"utc": "2026-11-27T15:48:03.983786+00:00", "event": "queued"}],
        "request": {"target_url": "http://127.0.0.1:8001", "journey": journey},
    }


def test_job_list_shows_the_journey_start_time_and_verified_findings(tmp_path):
    done, running = "a" * 32, "b" * 32
    jobs = {done: _job(done, "COMPLETED", "cart"), running: _job(running, "RUNNING", "search")}
    reports = {done: {"verified": [_verified()], "unresolved": []}}
    users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
    alice = users.add(*ALICE)
    for job_id in jobs:
        users.record_job(job_id, alice)
    with benchmark_server(app=_fake_jobs_api(jobs, reports)) as api_url:
        web = create_web(users=users, api_url=api_url, target_url=api_url, artifacts=tmp_path)
        with TestClient(web) as client:
            login(client, ALICE)
            page = client.get("/jobs").text
    header, *rows = re.findall(r"<tr>(.*?)</tr>", page)
    assert all(name in header for name in ("Journey", "Started", "Verified findings"))
    cart = next(row for row in rows if done[:12] in row)
    search = next(row for row in rows if running[:12] in row)
    assert "Cart" in cart and "15:48:03 UTC" in cart and "<td>1</td>" in cart
    assert "Search" in search and "<td>—</td>" in search


def test_cancelling_a_finished_job_says_it_had_already_finished(tmp_path):
    # The Cancel button shows for about a second; a click that lands after the job ends
    # used to reload the page with no word about what happened.
    job_id = "a" * 32
    users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
    users.record_job(job_id, users.add(*ALICE))
    jobs = {job_id: _job(job_id, "COMPLETED", "search")}
    reports = {job_id: {"verified": [], "unresolved": []}}
    with benchmark_server(app=_fake_jobs_api(jobs, reports)) as api_url:
        web = create_web(users=users, api_url=api_url, target_url=api_url, artifacts=tmp_path)
        with TestClient(web) as client:
            login(client, ALICE)
            token = csrf(client, f"/jobs/{job_id}")
            page = client.post(f"/jobs/{job_id}/cancel", data={"csrf": token})
            plain = client.get(f"/jobs/{job_id}?notice=bogus").text
    assert page.status_code == 200
    assert "This job had already finished, so there was nothing to cancel." in page.text
    assert "already finished" not in plain


def test_screenshot_routes_survive_a_control_plane_outage(tmp_path):
    import socket

    users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
    users.record_job("a" * 32, users.add(*ALICE))
    with socket.socket() as offline:
        offline.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{offline.getsockname()[1]}"
        web = create_web(users=users, api_url=url, target_url=url, artifacts=tmp_path)
        with TestClient(web, raise_server_exceptions=False) as client:
            login(client, ALICE)
            assert client.get(f"/jobs/{'a' * 32}/artifacts/shot.png").status_code == 502
            assert client.get(f"/jobs/{'a' * 32}/findings/0/evidence/0").status_code == 502


def test_a_dropped_api_connection_is_a_controlled_error():
    import asyncio
    import socket
    import threading

    from frontend.web.client import ApiError, ControlPlaneClient

    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()

    def hang_up() -> None:
        connection, _ = server.accept()
        connection.recv(65536)
        connection.close()  # closes without sending a status line

    threading.Thread(target=hang_up, daemon=True).start()
    client = ControlPlaneClient(f"http://127.0.0.1:{server.getsockname()[1]}", timeout=5)
    try:
        with pytest.raises(ApiError) as raised:
            asyncio.run(client.get("a" * 32))
    finally:
        server.close()
    assert raised.value.status == 502


# UI redesign (2026-11-27): each change below has a test written first.


def _reported(*verified: dict, unresolved: tuple[dict, ...] = ()) -> dict:
    return {"verified": list(verified), "unresolved": list(unresolved)}


def _timed_job(job_id: str, state: str, journey: str = "cart") -> dict:
    job = _job(job_id, state, journey)
    job["trace"] = [
        {"utc": "2026-11-27T15:48:03.983786+00:00", "event": "queued"},
        {"utc": "2026-11-27T15:48:04.001000+00:00", "event": "dispatched"},
        {"utc": "2026-11-27T15:48:05.983786+00:00", "event": "completed"},
    ]
    return job


def _verdict_text(job: dict, report: dict | None, state: str) -> str:
    from frontend.web.app import _verdict

    found = re.search(r'<p class="verdict">(.*?)</p>', _verdict(job, report, state))
    assert found, "no verdict"
    return found.group(1)


def test_the_verdict_answers_in_plain_words_whatever_the_outcome():
    # Outside-user task 4 asks "did it find a problem?". The page should answer in one
    # sentence before any detail, and never claim a site is clear.
    job = _timed_job("a" * 32, "COMPLETED")
    low = {**_verified(), "severity": "low", "title": "Tiny glitch"}
    assert (
        _verdict_text(job, _reported(_verified()), "COMPLETED")
        == "1 confirmed problem: Subtotal does not match line items."
    )
    assert (
        _verdict_text(job, _reported(low, _verified()), "COMPLETED")
        == "2 confirmed problems. The most severe: Subtotal does not match line items."
    )
    assert (
        _verdict_text(job, _reported(), "COMPLETED")
        == "No confirmed problems. The detector reported nothing to check."
    )
    rejected = _verdict_text(
        job,
        _reported(
            unresolved=(
                _unresolved("Edited", "rejected_evidence"),
                _unresolved("Crashed", "infra_error"),
            )
        ),
        "COMPLETED",
    )
    assert rejected == (
        "No confirmed problems. The verifier rejected 1 of the detector's claims, "
        "and 1 could not be checked."
    )
    assert "clear" not in rejected and "no bug" not in rejected
    assert "independent" in _verdict_text(job, None, "VERIFYING")
    assert "Cart" in _verdict_text(_timed_job("a" * 32, "RUNNING"), None, "RUNNING")
    assert "not configured" in _verdict_text(job, {"configured": False}, "COMPLETED")
    assert "FAILED" in _verdict_text(_timed_job("a" * 32, "FAILED"), None, "FAILED")
    hostile = {**_verified(), "title": "<b>bold</b>"}
    assert "&lt;b&gt;" in _verdict_text(job, _reported(hostile), "COMPLETED")


def test_summary_tiles_count_findings_claims_severity_and_detector_time():
    from frontend.web.app import _verdict

    job = _timed_job("a" * 32, "COMPLETED")
    report = _reported(_verified(), unresolved=(_unresolved("Phantom discount", "not_reproduced"),))
    html = _verdict(job, report, "COMPLETED")
    tiles = dict(
        (caption, value)
        for value, caption in re.findall(r'<div class="tile"><b>(.*?)</b><span>(.*?)</span>', html)
    )
    assert tiles == {
        "verified finding": "1",
        "worst severity": "HIGH",
        "detector claims": "2",
        "detector run time": "2.0 s",
    }
    # No tiles while nothing is confirmed either way, and no made-up run time.
    assert '<div class="tile">' not in _verdict(job, None, "VERIFYING")
    untimed = {**job, "trace": job["trace"][:1]}
    assert "detector run time" not in _verdict(untimed, report, "COMPLETED")


@pytest.mark.parametrize(
    ("state", "current", "done"),
    [
        ("PENDING", "Queued", 0),
        ("RUNNING", "Detector exploring", 1),
        ("VERIFYING", "Independent check", 2),
        ("COMPLETED", "Done", 3),
    ],
)
def test_progress_strip_marks_the_current_stage(state, current, done):
    # Outside-user task 3: "tell me what it's doing while you wait".
    from frontend.web.app import _progress

    html = _progress(state)
    steps = re.findall(r"<li([^>]*)>(.*?)</li>", html)
    assert [label for _, label in steps] == [
        "Queued",
        "Detector exploring",
        "Independent check",
        "Done",
    ]
    marked = [label for attrs, label in steps if 'aria-current="step"' in attrs]
    assert marked == [current]
    assert sum('class="done"' in attrs for attrs, _ in steps) == done


def test_jobs_that_ended_without_a_result_show_no_progress_strip():
    from frontend.web.app import _progress

    for state in ("FAILED", "TIMED_OUT", "CANCELLED", "UNAVAILABLE"):
        assert _progress(state) == ""


def test_the_verifier_screenshot_leads_and_keeps_its_report_index():
    # Outside-user task 5: "show me the picture that proves it". The verifier's replay
    # comes first and largest; the route still addresses evidence by report index.
    from frontend.web.app import _report_body

    job = {"id": "a" * 32, "state": "COMPLETED"}
    page = _report_body(job, _reported(_verified()))
    figures = re.findall(r'<figure class="([a-z]+)">(.*?)</figure>', page)
    assert [(kind, "Verifier" in body) for kind, body in figures] == [
        ("lead", True),
        ("thumb", False),
    ]
    assert f"/jobs/{'a' * 32}/findings/0/evidence/1" in figures[0][1]
    assert f"/jobs/{'a' * 32}/findings/0/evidence/0" in figures[1][1]


def test_severity_is_spelled_out_and_never_becomes_markup():
    from frontend.web.app import _report_body

    job = {"id": "a" * 32, "state": "COMPLETED"}
    page = _report_body(job, _reported(_verified()))
    assert '<span class="sev sev-high">HIGH</span>' in page
    odd = _report_body(job, _reported({**_verified(), "severity": 'x" onclick="y'}))
    assert '<span class="sev sev-other">X&quot; ONCLICK=&quot;Y</span>' in odd
    assert 'onclick="y' not in odd


def test_expected_and_observed_sit_side_by_side_as_plain_text():
    from frontend.web.app import _report_body

    page = _report_body({"id": "a" * 32, "state": "COMPLETED"}, _reported(_verified()))
    assert (
        '<div class="compare"><p class="expected">Expected: Total: $24.00</p>'
        '<p class="observed">Observed: Total: $12.00</p></div>'
    ) in page


def _web_with(tmp_path: Path, jobs: dict, reports: dict, journeys=("login", "search", "cart")):
    users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
    alice = users.add(*ALICE)
    for job_id in jobs:
        users.record_job(job_id, alice)
    return users, lambda api_url: create_web(
        users=users,
        api_url=api_url,
        target_url=api_url,
        artifacts=tmp_path,
        journeys=journeys,
    )


def test_new_job_form_offers_each_journey_as_a_described_choice(tmp_path):
    _, build = _web_with(tmp_path, {}, {})
    with benchmark_server(app=_fake_jobs_api({}, {})) as api_url:
        with TestClient(build(api_url)) as client:
            login(client, ALICE)
            page = client.get("/jobs/new").text
    choices = re.findall(
        r'<label class="choice"><input type="radio" name="journey" value="([a-z]+)"( checked)? '
        r"required><span><strong>(.*?)</strong><small>(.*?)</small></span></label>",
        page,
    )
    assert [(value, name) for value, _, name, _ in choices] == [
        ("login", "Login"),
        ("search", "Search"),
        ("cart", "Cart"),
    ]
    assert all(description for *_, description in choices)
    assert not any(checked for _, checked, _, _ in choices)  # the user picks
    assert "<legend>Journey</legend>" in page
    assert "I own this target or am authorized to test it." in page


def test_a_single_journey_is_chosen_already(tmp_path):
    _, build = _web_with(tmp_path, {}, {}, journeys=("login",))
    with benchmark_server(app=_fake_jobs_api({}, {})) as api_url:
        with TestClient(build(api_url)) as client:
            login(client, ALICE)
            page = client.get("/jobs/new").text
    assert '<input type="radio" name="journey" value="login" checked required>' in page


def test_job_list_badges_states_and_invites_a_first_check(tmp_path):
    done, running = "a" * 32, "b" * 32
    jobs = {done: _job(done, "COMPLETED", "cart"), running: _job(running, "RUNNING", "search")}
    users, build = _web_with(tmp_path, jobs, {})
    reports = {done: _reported(_verified())}
    with benchmark_server(app=_fake_jobs_api(jobs, reports)) as api_url:
        with TestClient(build(api_url)) as client:
            login(client, ALICE)
            listed = client.get("/jobs").text
    assert '<span class="badge st-completed">COMPLETED</span>' in listed
    assert '<span class="badge st-running">RUNNING</span>' in listed
    with benchmark_server(app=_fake_jobs_api({}, {})) as api_url:
        users.add("carol", "carol-test-password", "team-c")
        with TestClient(build(api_url)) as client:
            login(client, ("carol", "carol-test-password", "team-c"))
            empty = client.get("/jobs").text
    assert '<a class="button" href="/jobs/new">Start your first check</a>' in empty


def test_job_page_reads_top_down_from_answer_to_evidence(tmp_path):
    job_id = "a" * 32
    jobs = {job_id: _timed_job(job_id, "COMPLETED")}
    _, build = _web_with(tmp_path, jobs, {})
    reports = {job_id: _reported(_verified())}
    with benchmark_server(app=_fake_jobs_api(jobs, reports)) as api_url:
        with TestClient(build(api_url)) as client:
            login(client, ALICE)
            page = client.get(f"/jobs/{job_id}").text
    order = [
        "<h1>Cart check</h1>",
        'class="progress"',
        'class="verdict"',
        'class="tiles"',
        "Verified findings (1)",
        "Detector timeline",
    ]
    positions = [page.index(marker) for marker in order]
    assert positions == sorted(positions)
    assert f"Job {job_id[:12]}" in page
    assert "Offline benchmark · scripted detector (no model calls)." in page


@pytest.mark.parametrize("path", ["/login", "/jobs", "/jobs/new"])
def test_pages_have_one_heading_and_label_every_control(tmp_path, path):
    _, build = _web_with(tmp_path, {}, {})
    with benchmark_server(app=_fake_jobs_api({}, {})) as api_url:
        with TestClient(build(api_url)) as client:
            if path != "/login":
                login(client, ALICE)
            page = client.get(path).text
    assert page.count("<h1") == 1
    assert '<a class="skip" href="#main">Skip to content</a>' in page
    assert '<main id="main"' in page
    # Every visible input or select sits inside a label.
    controls = re.findall(r"<(input|select)(?![^>]*type=\"hidden\")[^>]*>", page)
    labelled = re.findall(r"<label[^>]*>(?:(?!</label>).)*?<(?:input|select)", page, re.S)
    assert len(controls) == len(labelled)


def test_a_queued_job_is_not_described_as_running():
    # Rehearsal on 3e8e723: the strip said "Queued" while the summary said the detector
    # was already exploring.
    queued = _verdict_text(_timed_job("a" * 32, "PENDING", "search"), None, "PENDING")
    running = _verdict_text(_timed_job("a" * 32, "RUNNING", "search"), None, "RUNNING")
    assert "queued" in queued and "exploring" not in queued and "Search" in queued
    assert "exploring the Search journey" in running


# Stuck verification (2026-11-27): written before the fix.


def test_verification_that_never_finishes_is_reported_not_awaited_forever(tmp_path):
    # If the verifier loop dies, the report never arrives and the API keeps answering
    # 409. The page used to say "Independent verification is running" and refresh every
    # two seconds forever. After the time limit it must say verification did not finish,
    # stop refreshing, and confirm nothing.
    from datetime import datetime

    from fastapi import FastAPI, HTTPException

    api = FastAPI()
    job_id = "a" * 32
    report_ready = False
    job = _timed_job(job_id, "COMPLETED")
    finished = datetime.fromisoformat(job["trace"][-1]["utc"]).timestamp()

    @api.get("/jobs/{identifier}")
    def get_job(identifier: str):
        return job

    @api.get("/jobs/{identifier}/report")
    def report(identifier: str):
        if not report_ready:
            raise HTTPException(409)
        return _reported(_verified())

    clock = FakeClock()
    clock.now = finished + 119
    users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
    users.record_job(job_id, users.add(*ALICE))
    with benchmark_server(app=api) as api_url:
        web = create_web(
            users=users,
            api_url=api_url,
            target_url=api_url,
            artifacts=tmp_path,
            journeys=("cart",),
            clock=clock,
            verification_timeout_seconds=120,
        )
        with TestClient(web) as client:
            login(client, ALICE)
            assert client.get(f"/jobs/{job_id}/status.json").json()["state"] == "VERIFYING"
            assert 'http-equiv="refresh"' in client.get(f"/jobs/{job_id}").text

            clock.now = finished + 121
            assert client.get(f"/jobs/{job_id}/status.json").json()["state"] == "UNVERIFIED"
            stuck = client.get(f"/jobs/{job_id}").text
            assert 'State: <span class="badge st-unverified">UNVERIFIED</span>' in stuck
            assert 'http-equiv="refresh"' not in stuck
            assert "Independent verification is running" not in stuck
            assert "did not finish within 2 minutes" in stuck
            assert "Nothing on this page is confirmed" in stuck
            assert '<ol class="progress"' not in stuck
            assert 'st-unverified">UNVERIFIED' in client.get("/jobs").text

            # A late report still wins: the page shows it on the next load.
            report_ready = True
            assert client.get(f"/jobs/{job_id}/status.json").json()["state"] == "COMPLETED"
            assert "1 confirmed problem" in client.get(f"/jobs/{job_id}").text


def test_a_job_with_no_completion_time_keeps_waiting(tmp_path):
    # Without a "completed" event there is nothing to measure from, so the web tier
    # does not guess that verification is stuck.
    from frontend.web.app import _display_state

    job = {**_timed_job("a" * 32, "COMPLETED"), "trace": []}
    assert _display_state(job, None, now=10**12, limit=120) == "VERIFYING"
    timed = _timed_job("a" * 32, "COMPLETED")
    assert _display_state(timed, _reported(), now=10**12, limit=120) == "COMPLETED"
    assert _display_state(_timed_job("a" * 32, "FAILED"), None, now=10**12, limit=120) == "FAILED"


# Readable detector steps (2026-11-27): written before the change.


def test_detector_steps_read_like_the_verifiers_not_like_control_names():
    # Rehearsals: inside "Detector's raw output", the steps were internal control names
    # such as set_mug_quantity_two. They should read like the verifier's replay steps.
    from frontend.web.app import _readable_steps

    assert _readable_steps("cart", ["find_ceramic_mug", "set_mug_quantity_two"]) == [
        "Navigate to /search?q=Ceramic",
        'Fill "Quantity for Ceramic Mug" with "2"',
        'Click button "Update Ceramic Mug"',
    ]
    # Model harnesses report "Activate <control>".
    assert _readable_steps("cart", ["Activate add_ceramic_mug"]) == [
        'Click button "Add Ceramic Mug"'
    ]
    # A secret is named, never shown, exactly as in the verifier's steps.
    assert _readable_steps("login", ["enter_password"]) == [
        'Fill "Password" with secret qa_password'
    ]


def test_steps_that_are_not_controls_of_the_journey_are_shown_as_written():
    from frontend.web.app import _readable_steps

    # The Login fixture worker already writes sentences, and a control from another
    # journey is not this job's step.
    assert _readable_steps("login", ["Navigate to /", "add_ceramic_mug"]) == [
        "Navigate to /",
        "add_ceramic_mug",
    ]
    assert _readable_steps("unknown", ["open_cart"]) == ["open_cart"]


def test_detector_raw_output_lists_readable_steps():
    from frontend.web.app import _detector_body

    job = {**_detected("bug_candidate"), "request": {"journey": "cart"}}
    html = _detector_body(job, _reported())
    assert "<li>Navigate to /cart</li>" in html
    assert "open_cart" not in html
    hostile = {**job, "result": {**job["result"], "reproduction_steps": ["<b>x</b>"]}}
    assert "<li>&lt;b&gt;x&lt;/b&gt;</li>" in _detector_body(hostile, _reported())
