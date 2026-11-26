"""Web tier: operator approval views in front of the API's bearer-authenticated routes (#7).

These run the real API on a loopback server with `operator_tokens`, so the web tier reaches it
exactly as in production: over HTTP, with one server-side bearer token per operator identity.
"""

import json
import os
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
WORKER = "wally"  # the requester; also a web operator, to test self-approval
# username -> (tenant, API identity the username's token maps to)
USERS = {
    "alice": ("team-a", OperatorIdentity("team-a", "alice")),
    "bob": ("team-b", None),  # an ordinary user: no operator token
    "carol": ("team-b", OperatorIdentity("team-b", "carol")),
    "erin": ("team-a", OperatorIdentity("team-b", "erin")),  # misconfigured: wrong tenant
    "mallory": ("team-a", OperatorIdentity("team-a", "alice")),  # misconfigured: wrong actor
    "olive": ("team-a", None),  # has a web token the API does not know
    "wally": ("team-a", OperatorIdentity("team-a", WORKER)),  # same actor as the requester
}
API_TOKENS = {
    f"{name}-operator-token-".ljust(40, "x"): identity
    for name, (_, identity) in USERS.items()
    if identity
}
TOKENS = {name: f"{name}-operator-token-".ljust(40, "x") for name in USERS if name != "bob"}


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
        operator_tokens=API_TOKENS,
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
        # The web tier checks the token's identity before it asks the API to decide.
        assert decide(client, key, "approved", csrf(client, "/jobs/new")).status_code == 502
        assert state(approvals, key, "team-b") == "pending"


def test_wrong_tenant_token_cannot_read_history_when_its_queue_is_empty(tmp_path):
    # An empty queue gives no tenant to compare, so the check must use the token's identity.
    with stack(tmp_path) as (web, approvals, request), TestClient(web) as client:
        key = request("team-b", action="other-tenant-action")
        login(client, "carol")
        assert decide(client, key, "approved").status_code == 303
        client.cookies.clear()
        login(client, "erin")
        assert "No approvals are waiting" not in client.get("/approvals").text
        history = client.get(f"/approvals/{key}")
        assert history.status_code == 502
        assert "carol" not in history.text and "requested" not in history.text


def test_token_mapped_to_another_actor_cannot_decide(tmp_path):
    # mallory's token is alice's identity: deciding with it would put alice in the audit.
    with stack(tmp_path) as (web, approvals, request), TestClient(web) as client:
        key = request()
        login(client, "mallory")
        page = client.get("/approvals")
        assert page.status_code == 502 and key not in page.text
        assert client.get(f"/approvals/{key}").status_code == 502
        assert decide(client, key, "approved", csrf(client, "/jobs/new")).status_code == 502
        assert state(approvals, key) == "pending"
        assert [event.actor for event in approvals.history(key, tenant="team-a")] == [WORKER]


def test_unknown_token_fails_closed(tmp_path):
    with stack(tmp_path) as (web, approvals, request), TestClient(web) as client:
        key = request()
        login(client, "olive")
        assert client.get("/approvals").status_code == 502
        assert client.get(f"/approvals/{key}").status_code == 502
        assert decide(client, key, "approved", csrf(client, "/jobs/new")).status_code == 502
        assert state(approvals, key) == "pending"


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


def operator_file(tmp_path: Path, content: str, name: str = "operators.json") -> Path:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    path.chmod(0o600)
    return path


def run_web_with(tmp_path: Path, operators: Path | str, api: str = "http://127.0.0.1:8000"):
    argv = ["--db", str(tmp_path / "web.sqlite3"), "--api", api, "--operators", str(operators)]
    return build_web(argv, {})


def test_run_web_loads_operator_tokens_from_a_private_file(tmp_path):
    good = operator_file(tmp_path, json.dumps({"alice": "a" * 40}))
    app = run_web_with(tmp_path, good)
    assert any(getattr(route, "path", "") == "/approvals" for route in app.routes)


SECRET = "s3cret-operator-token-".ljust(40, "z")


@pytest.mark.parametrize(
    "case",
    [
        "short",
        "not-an-object",
        "duplicate",
        "group-readable",
        "symlink",
        "directory",
        "relative",
        "inside-repository",
        "missing",
        "too-large",
    ],
)
def test_run_web_refuses_unsafe_operator_files_without_echoing_them(tmp_path, case):
    content = json.dumps({"alice": SECRET})
    target: Path | str
    if case == "short":
        target = operator_file(tmp_path, json.dumps({"alice": "short"}))
    elif case == "not-an-object":
        target = operator_file(tmp_path, json.dumps([SECRET]))
    elif case == "duplicate":
        target = operator_file(tmp_path, f'{{"alice": "{SECRET}", "alice": "{SECRET}x"}}')
    elif case == "group-readable":
        target = operator_file(tmp_path, content)
        target.chmod(0o640)
    elif case == "symlink":
        real = operator_file(tmp_path, content, "real.json")
        target = tmp_path / "link.json"
        target.symlink_to(real)
    elif case == "directory":
        target = tmp_path / "dir.json"
        target.mkdir(mode=0o700)
    elif case == "relative":
        target = os.path.relpath(operator_file(tmp_path, content))
    elif case == "inside-repository":
        target = Path(__file__).resolve()  # any file inside the checkout
    elif case == "missing":
        target = tmp_path / "absent.json"
    else:
        target = operator_file(tmp_path, json.dumps({"alice": SECRET, "pad": "x" * 70_000}))
    with pytest.raises(ValueError) as raised:
        run_web_with(tmp_path, target)
    assert str(raised.value) == "invalid_operator_configuration"
    assert raised.value.__cause__ is None and raised.value.__suppress_context__
    assert SECRET not in repr(raised.value) and str(tmp_path) not in str(raised.value)


@pytest.mark.parametrize(
    "api",
    [
        "http://localhost:8000",
        "http://10.0.0.5:8000",
        "https://127.0.0.1:8000",
        "http://127.0.0.1",
        "http://127.0.0.1:8000/prefix",
        "http://user@127.0.0.1:8000",
    ],
)
def test_operator_tokens_need_a_fixed_loopback_api_origin(tmp_path, api):
    good = operator_file(tmp_path, json.dumps({"alice": "a" * 40}))
    with pytest.raises(ValueError, match="operator_api_not_loopback"):
        run_web_with(tmp_path, good, api)
    run_web_with(tmp_path, good, "http://[::1]:8000")  # IPv6 loopback is fine


def test_without_operator_tokens_there_are_no_approval_routes(tmp_path):
    app = build_web(["--db", str(tmp_path / "web.sqlite3")], {})
    assert not any("/approvals" in getattr(route, "path", "") for route in app.routes)
