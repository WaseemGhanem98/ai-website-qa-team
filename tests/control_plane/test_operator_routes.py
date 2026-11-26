import pytest
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.api.operator import OperatorIdentity
from src.control_plane.engine import ControlPlane
from src.control_plane.escalation import ApprovalError, ApprovalScope, Escalations
from src.control_plane.models import JobRequest
from src.control_plane.store import Store


def running(tmp_path):
    store = Store(str(tmp_path / "queue.db"))
    job = store.create(JobRequest(target_url="http://127.0.0.1:8001", authorized=True))
    _, attempt = store.claim_attempt("test-worker", lease_seconds=120)
    approvals = Escalations(store.path)
    scope = ApprovalScope(
        "tenant-a", job.id, attempt.worker, attempt.number, "fixture", "named-control", 0
    )
    return store, job, approvals, scope


async def test_cancel_atomically_revokes_unused_grants_including_legacy_mode(tmp_path):
    store, job, approvals, scope = running(tmp_path)
    waiting = approvals.request(scope, ttl_seconds=60)
    accepted = approvals.request(scope, ttl_seconds=60)
    approvals.decide(accepted, tenant=scope.tenant, actor="operator-a", decision="approved")
    await ControlPlane(store).cancel(job.id)
    reopened = Escalations(store.path)
    with pytest.raises(ApprovalError, match="approval_unavailable"):
        reopened.consume(accepted, scope)
    with pytest.raises(ApprovalError, match="attempt_cancelled"):
        reopened.request(scope, ttl_seconds=60)
    for key in (waiting, accepted):
        assert reopened.history(key, tenant=scope.tenant)[-1].event == "cancelled"


def test_operator_api_binds_tenant_actor_and_expiry_to_server_identity(tmp_path, monkeypatch):
    store, _, approvals, scope = running(tmp_path)
    first = approvals.request(scope, ttl_seconds=60)
    second = approvals.request(scope, ttl_seconds=60)
    short = approvals.request(scope, ttl_seconds=1)
    worker_token = "w" * 32
    admin_token = "a" * 32
    other_token = "b" * 32
    app = create_app(
        store.path,
        auto_dispatch=False,
        operator_tokens={
            admin_token: OperatorIdentity("tenant-a", "operator-a"),
            other_token: OperatorIdentity("tenant-b", "operator-b"),
            worker_token: OperatorIdentity("tenant-a", "test-worker"),
        },
    )

    def headers(token):
        return {"Authorization": f"Bearer {token}"}

    path = "/operator/approvals"
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        assert client.get(path).status_code == 401
        assert client.get(path, headers=headers(other_token)).json() == []
        assert (
            client.get(f"{path}/{first}/history", headers=headers(other_token)).status_code == 404
        )
        assert (
            client.post(
                f"{path}/{first}/decision",
                headers=headers(other_token),
                json={"decision": "approved"},
            ).status_code
            == 404
        )
        assert {item["id"] for item in client.get(path, headers=headers(admin_token)).json()} == {
            first,
            second,
            short,
        }
        assert (
            client.post(
                f"{path}/{first}/decision",
                headers=headers(worker_token),
                json={"decision": "approved"},
            ).status_code
            == 403
        )
        result = client.post(
            f"{path}/{first}/decision",
            headers=headers(admin_token),
            json={"decision": "approved", "actor": "forged"},
        )
        assert result.status_code == 422
        result = client.post(
            f"{path}/{first}/decision", headers=headers(admin_token), json={"decision": "approved"}
        )
        assert result.json()["state"] == "approved"
        assert (
            client.post(
                f"{path}/{second}/decision",
                headers=headers(admin_token),
                json={"decision": "denied"},
            ).json()["state"]
            == "denied"
        )
        repeat = client.post(
            f"{path}/{first}/decision", headers=headers(admin_token), json={"decision": "denied"}
        )
        assert (repeat.status_code, repeat.json()["detail"]) == (409, "already_decided")
        history = client.get(f"{path}/{first}/history", headers=headers(admin_token)).json()
        assert [entry["event"] for entry in history] == ["requested", "approved"]
        assert history[-1]["actor"] == "operator-a"
        monkeypatch.setattr(
            "src.control_plane.escalation.time", lambda: history[-1]["utc_epoch"] + 2
        )
        expired = client.post(
            f"{path}/{short}/decision", headers=headers(admin_token), json={"decision": "approved"}
        )
        assert (expired.status_code, expired.json()["detail"]) == (409, "expired")
        approvals.consume(first, scope)
        with pytest.raises(ApprovalError):
            approvals.consume(second, scope)


async def test_scripted_offline_escalation_shows_approve_deny_and_expiry(tmp_path):
    from scripts.demo_escalation import run_demo

    outcomes = await run_demo(tmp_path)
    assert outcomes == {
        "approve": {"action": True, "approval": "consumed", "job": "COMPLETED"},
        "deny": {"action": False, "approval": "denied", "job": "FAILED"},
        "expire": {"action": False, "approval": "expired", "job": "FAILED"},
    }


def test_operator_routes_are_absent_by_default_and_loopback_only_when_provisioned(tmp_path):
    store, _, _, _ = running(tmp_path)
    with TestClient(create_app(store.path, auto_dispatch=False)) as client:
        assert client.get("/operator/approvals").status_code == 404
    token = "c" * 32
    app = create_app(
        store.path,
        auto_dispatch=False,
        operator_tokens={
            token: OperatorIdentity("tenant-a", "operator-a"),
        },
    )
    with TestClient(app) as client:
        denied = client.get("/operator/approvals", headers={"Authorization": f"Bearer {token}"})
        assert denied.status_code == 403


@pytest.mark.parametrize(
    "outcome", ["COMPLETED", "FAILED", "TIMED_OUT", "CANCELLED", "lease_expired"]
)
def test_terminal_attempt_revokes_existing_and_new_legacy_grants(tmp_path, outcome, monkeypatch):
    from src.control_plane.models import Result, State

    store = Store(str(tmp_path / "queue.db"))
    job = store.create(JobRequest(target_url="http://127.0.0.1:8001", authorized=True))
    _, attempt = store.claim_attempt("worker", lease_seconds=60)
    scope = ApprovalScope("tenant", job.id, "worker", attempt.number, "fixture", "public", 0)
    approvals = Escalations(store.path)
    pending, approved, used = [approvals.request(scope, ttl_seconds=120) for _ in range(3)]
    for key in (approved, used):
        approvals.decide(key, tenant=scope.tenant, actor="operator", decision="approved")
    approvals.consume(used, scope)
    if outcome == "lease_expired":
        monkeypatch.setattr("src.control_plane.store.time.time", lambda: attempt.lease_until + 1)
        assert Store(store.path).recover_expired() == 1
    else:
        result = (
            Result(
                journey="login",
                outcome="passed",
                expected="fixture",
                observed="fixture",
                severity="none",
                reproduction_steps=["inspect"],
                artifacts=["fixture.png"],
            )
            if outcome == "COMPLETED"
            else None
        )
        assert store.finish(attempt, State(outcome), result=result) is not None

    with store.connect() as db:
        rows = dict(db.execute("SELECT id,state FROM approvals"))
    assert rows == {pending: "cancelled", approved: "cancelled", used: "consumed"}
    reopened = Escalations(store.path)
    with pytest.raises(ApprovalError, match="approval_unavailable"):
        reopened.consume(approved, scope)
    other_tenant = ApprovalScope("other", job.id, "worker", attempt.number, "fixture", "public", 0)
    for candidate in (scope, other_tenant):
        with pytest.raises(ApprovalError, match="attempt_(cancelled|inactive)"):
            reopened.request(candidate, ttl_seconds=60)
    assert reopened.history(approved, tenant=scope.tenant)[-1].event == "cancelled"


def test_operator_identity_is_bearer_bound(tmp_path):
    with TestClient(
        create_app(
            str(tmp_path / "queue"),
            auto_dispatch=False,
            operator_tokens={
                "a" * 32: OperatorIdentity("first", "alice"),
                "b" * 32: OperatorIdentity("second", "bob"),
            },
        ),
        client=("127.0.0.1", 50000),
    ) as client:
        for token, identity in [
            ("a", {"tenant": "first", "actor": "alice"}),
            ("b", {"tenant": "second", "actor": "bob"}),
        ]:
            response = client.get(
                "/operator/identity",
                headers={
                    "Authorization": "Bearer " + token * 32,
                    "X-Tenant": "spoofed",
                },
            )
            assert (response.status_code, response.json()) == (200, identity)
        assert (
            client.get(
                "/operator/identity", headers={"Authorization": "Bearer " + "x" * 32}
            ).status_code
            == 401
        )


@pytest.mark.parametrize(
    "config", ["valid", "malformed", "permissions", "duplicate", "symlink", "unset"]
)
def test_served_app_config_is_explicit_and_errors_hide_contents(tmp_path, monkeypatch, config):
    import json

    token = "synthetic-test-canary" * 3
    path = tmp_path / "private.json"
    data = json.dumps({token: {"tenant": "first", "actor": "alice"}})
    path.write_text(
        {
            "malformed": token,
            "duplicate": data[:-1] + "," + data[1:],
        }.get(config, data)
    )
    path.chmod(0o644 if config == "permissions" else 0o600)
    if config == "symlink":
        link = tmp_path / "private-link"
        link.symlink_to(path)
        path = link
    monkeypatch.delenv("QA_OPERATOR_TOKENS", raising=False)
    if config != "unset":
        monkeypatch.setenv("QA_OPERATOR_TOKENS", str(path))
    if config in {"malformed", "permissions", "duplicate", "symlink"}:
        with pytest.raises(ValueError, match="^invalid_operator_configuration$") as caught:
            create_app(str(tmp_path / "queue"), auto_dispatch=False)
        assert token not in str(caught.value) and caught.value.__suppress_context__
    else:
        app = create_app(str(tmp_path / "queue"), auto_dispatch=False)
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            response = client.get(
                "/operator/identity", headers={"Authorization": "Bearer " + token}
            )
            assert response.status_code == (200 if config == "valid" else 404)
