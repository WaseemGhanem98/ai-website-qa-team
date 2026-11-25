"""Web tier: operator approval views in front of the API's bearer-authenticated routes (#7).

These run the real API on a loopback server with `operator_tokens`, so the web tier reaches it
exactly as in production: over HTTP, with one server-side bearer token per operator identity.
"""

import json
import re
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from frontend.web.app import create_web
from frontend.web.users import UserStore
from scripts.run_web import build_web
from src.api.app import create_app
from src.api.operator import OperatorIdentity
from src.control_plane.escalation import ApprovalScope, Escalations
from src.control_plane.models import JobRequest
from src.control_plane.store import Store
from tests.conftest import benchmark_server

PASSWORD = "operator-test-password"
WORKER = "test-worker"
# username -> (tenant, API identity the username's token maps to)
USERS = {
    "alice": ("team-a", OperatorIdentity("team-a", "alice")),
    "bob": ("team-b", None),  # an ordinary user: no operator token
    "carol": ("team-b", OperatorIdentity("team-b", "carol")),
    "erin": ("team-a", OperatorIdentity("team-b", "erin")),  # misconfigured: wrong tenant
    "wally": ("team-a", OperatorIdentity("team-a", WORKER)),  # same actor as the requester
}
TOKENS = {name: f"{name}-operator-token-".ljust(40, "x") for name, (_, i) in USERS.items() if i}


@contextmanager
def stack(tmp_path: Path):
    database = str(tmp_path / "api.sqlite3")
    store = Store(database)
    job = store.create(JobRequest(target_url="http://127.0.0.1:8001", authorized=True))
    _, attempt = store.claim_attempt(WORKER, lease_seconds=300)
    api = create_app(
        database,
        auto_dispatch=False,
        artifacts=tmp_path / "artifacts",
        operator_tokens={TOKENS[name]: USERS[name][1] for name in TOKENS},
    )
    with benchmark_server(app=api) as api_url:
        users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
        for name, (tenant, _) in USERS.items():
            users.add(name, PASSWORD, tenant)
        web = create_web(
            users=users,
            api_url=api_url,
            target_url="http://127.0.0.1:8001",
            artifacts=tmp_path / "artifacts",
            operator_tokens=TOKENS,
        )
        approvals = Escalations(database, require_live_attempt=True)

        def request(tenant: str = "team-a", *, ttl: float = 120, action: str = "model-run") -> str:
            scope = ApprovalScope(tenant, job.id, WORKER, attempt.number, action, "cart", 1500)
            return approvals.request(scope, ttl_seconds=ttl)

        yield web, approvals, request


def login(client: TestClient, username: str) -> None:
    response = client.post(
        "/login", data={"username": username, "password": PASSWORD}, follow_redirects=False
    )
    assert response.status_code == 303, response.text


def csrf(client: TestClient, path: str = "/approvals") -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', client.get(path).text)
    assert match, "page has no CSRF token"
    return match.group(1)


def decide(client: TestClient, key: str, decision: str, token: str | None = None):
    data = {"decision": decision, "csrf": token if token is not None else csrf(client)}
    return client.post(f"/approvals/{key}/decision", data=data, follow_redirects=False)


def state(approvals: Escalations, key: str, tenant: str = "team-a") -> str:
    return approvals.get(key, tenant=tenant).state


def test_approval_pages_require_login(tmp_path):
    with stack(tmp_path) as (web, _, request), TestClient(web) as client:
        key = request()
        for response in (
            client.get("/approvals", follow_redirects=False),
            client.get(f"/approvals/{key}", follow_redirects=False),
            client.post(f"/approvals/{key}/decision", data={}, follow_redirects=False),
        ):
            assert response.status_code == 303
            assert response.headers["location"] == "/login"


def test_ordinary_users_cannot_see_or_decide_approvals(tmp_path):
    with stack(tmp_path) as (web, approvals, request), TestClient(web) as client:
        key = request("team-b")
        login(client, "bob")
        assert "/approvals" not in client.get("/jobs/new").text  # no nav link
        assert client.get("/approvals").status_code == 404
        assert client.get(f"/approvals/{key}").status_code == 404
        token = csrf(client, "/jobs/new")
        assert decide(client, key, "approved", token).status_code == 404
        assert state(approvals, key, "team-b") == "pending"


def test_operator_sees_only_their_tenants_pending_approvals_with_expiry(tmp_path):
    with stack(tmp_path) as (web, _, request), TestClient(web) as client:
        own = request("team-a", action="model-run")
        other = request("team-b", action="other-tenant-action")
        login(client, "alice")
        assert 'href="/approvals"' in client.get("/jobs/new").text
        page = client.get("/approvals")
        assert page.status_code == 200
        assert own in page.text and other not in page.text
        assert "model-run" in page.text and "other-tenant-action" not in page.text
        assert WORKER in page.text and "cart" in page.text
        assert "$0.001500" in page.text  # 1500 micro-USD
        assert re.search(r"expires in 1[01]\d s", page.text)
        assert page.text.count('name="decision" value="approved"') == 1
        assert page.text.count('name="decision" value="denied"') == 1


def test_operator_approves_and_the_audit_names_them(tmp_path):
    with stack(tmp_path) as (web, approvals, request), TestClient(web) as client:
        key = request()
        login(client, "alice")
        response = decide(client, key, "approved")
        assert response.status_code == 303
        assert response.headers["location"] == f"/approvals/{key}"
        assert state(approvals, key) == "approved"
        history = client.get(f"/approvals/{key}")
        assert history.status_code == 200
        assert "requested" in history.text and "approved" in history.text
        assert "alice" in history.text  # the audit actor is the web operator, not a service
        assert approvals.history(key, tenant="team-a")[-1].actor == "alice"
        assert key not in client.get("/approvals").text  # no longer pending


def test_decision_requires_the_sessions_csrf_token(tmp_path):
    with stack(tmp_path) as (web, approvals, request), TestClient(web) as client:
        key = request()
        login(client, "alice")
        for token in ("", "forged"):
            assert decide(client, key, "approved", token).status_code == 403
        assert state(approvals, key) == "pending"


def test_deny_then_a_second_decision_is_refused(tmp_path):
    with stack(tmp_path) as (web, approvals, request), TestClient(web) as client:
        key = request()
        login(client, "alice")
        assert decide(client, key, "denied").status_code == 303
        assert state(approvals, key) == "denied"
        again = decide(client, key, "approved")
        assert again.status_code == 409
        assert "already decided" in again.text
        assert state(approvals, key) == "denied"


def test_expired_request_cannot_be_approved(tmp_path):
    with stack(tmp_path) as (web, approvals, request), TestClient(web) as client:
        key = request(ttl=1)
        login(client, "alice")
        token = csrf(client)
        time.sleep(1.2)
        response = decide(client, key, "approved", token)
        assert response.status_code == 409
        assert "expired" in response.text
        assert state(approvals, key) == "expired"


def test_requester_cannot_approve_its_own_request(tmp_path):
    with stack(tmp_path) as (web, approvals, request), TestClient(web) as client:
        key = request()
        login(client, "wally")
        response = decide(client, key, "approved")
        assert response.status_code == 403
        assert "requested this action" in response.text
        assert state(approvals, key) == "pending"


@pytest.mark.parametrize("decision", ["maybe", ""])
def test_unknown_decision_or_key_is_refused(tmp_path, decision):
    with stack(tmp_path) as (web, approvals, request), TestClient(web) as client:
        key = request()
        login(client, "alice")
        assert decide(client, key, decision).status_code == 422
        assert decide(client, "0" * 32, "approved").status_code == 404
        assert decide(client, "not-a-key", "approved").status_code == 404
        assert client.get("/approvals/not-a-key").status_code == 404
        assert state(approvals, key) == "pending"


def test_another_tenants_approval_is_not_found(tmp_path):
    with stack(tmp_path) as (web, approvals, request), TestClient(web) as client:
        key = request("team-b")
        login(client, "alice")
        assert client.get(f"/approvals/{key}").status_code == 404
        assert decide(client, key, "approved").status_code == 404
        assert state(approvals, key, "team-b") == "pending"


def test_token_mapped_to_another_tenant_fails_closed(tmp_path):
    # erin is a team-a web user, but her token's API identity is team-b.
    with stack(tmp_path) as (web, approvals, request), TestClient(web) as client:
        key = request("team-b", action="other-tenant-action")
        login(client, "erin")
        page = client.get("/approvals")
        assert page.status_code == 502
        assert key not in page.text and "other-tenant-action" not in page.text
        # The web tier checks the pending record's tenant before it asks the API to decide.
        assert decide(client, key, "approved", csrf(client, "/jobs/new")).status_code == 502
        assert state(approvals, key, "team-b") == "pending"


def test_operator_tokens_never_reach_the_browser(tmp_path):
    with stack(tmp_path) as (web, _, request), TestClient(web) as client:
        key = request()
        login(client, "alice")
        pages = [client.get(path).text for path in ("/jobs", "/jobs/new", "/approvals")]
        decide(client, key, "approved")
        pages.append(client.get(f"/approvals/{key}").text)
        for page in pages:
            for token in TOKENS.values():
                assert token not in page


def test_run_web_loads_operator_tokens_from_a_file(tmp_path):
    good = tmp_path / "operators.json"
    good.write_text(json.dumps({"alice": "a" * 40}), encoding="utf-8")
    app = build_web(["--db", str(tmp_path / "web.sqlite3"), "--operators", str(good)], {})
    assert any(getattr(route, "path", "") == "/approvals" for route in app.routes)
    bad = tmp_path / "short.json"
    bad.write_text(json.dumps({"alice": "short"}), encoding="utf-8")
    with pytest.raises(ValueError, match="invalid_operator_token"):
        build_web(["--db", str(tmp_path / "web.sqlite3"), "--operators", str(bad)], {})


def test_without_operator_tokens_there_are_no_approval_routes(tmp_path):
    app = build_web(["--db", str(tmp_path / "web.sqlite3")], {})
    assert not any("/approvals" in getattr(route, "path", "") for route in app.routes)
