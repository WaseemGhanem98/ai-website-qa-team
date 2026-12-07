from fastapi.testclient import TestClient

from frontend.web.app import create_web
from frontend.web.client import ControlPlaneClient
from frontend.web.users import UserStore
from tests.frontend.test_web import ALICE, BOB, login


def test_deep_scan_compares_only_same_tenant_ai_solo_on_same_journey(tmp_path, monkeypatch):
    users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
    alice = users.add(*ALICE)
    bob = users.add(*BOB)
    ids = {
        kind: digit * 32
        for kind, digit in zip(
            ("solo", "scripted", "swarm", "cross_tenant", "search", "scan", "batch"),
            "abcdef0",
            strict=True,
        )
    }
    users.record_job(ids["solo"], alice, ai_model=True)
    users.record_job(ids["scripted"], alice)
    users.record_job(ids["search"], alice, ai_model=True)
    users.record_job(ids["cross_tenant"], bob, ai_model=True)
    users.record_batch(ids["batch"], [ids["swarm"]], alice)

    target = "http://127.0.0.1:8001"

    async def deep(*args, **kwargs):
        return {
            "id": ids["scan"],
            "journey": "cart",
            "target": target,
            "agents": [
                {
                    "name": name,
                    "responsibility": responsibility,
                    "state": "COMPLETED",
                    "started_at": 5.0,
                    "finished_at": 8.0,
                    "stopping": False,
                    "actions": [],
                    "error_code": None,
                    "usage": {
                        "input_tokens": 100,
                        "output_tokens": 20,
                        "settled_microusd": 0,
                        "uncertain_microusd": 0,
                    },
                }
                for name, responsibility in (
                    ("Explorer", "Functional Testing"),
                    ("Challenger", "Edge Case Testing"),
                    ("Inspector", "Consistency Testing"),
                )
            ],
            "pending": False,
            "model": "OpenAI gpt-5.4-mini",
            "scan_cap": 300_000,
            "usage": {"settled_microusd": 32_000, "uncertain_microusd": 0},
            "summary": {"verified": [], "duplicate_count": 0, "rejected": [], "unresolved": []},
        }

    async def get(_self, job_id):
        assert job_id in {ids["solo"], ids["search"]}
        return {
            "request": {
                "target_url": target,
                "journey": "search" if job_id == ids["search"] else "cart",
            },
            "state": "COMPLETED",
            "result": {"cost_microusd": 16_000},
            "trace": [
                {"event": "dispatched", "utc": "2026-12-06T13:00:00+00:00"},
                {"event": "completed", "utc": "2026-12-06T13:00:05+00:00"},
            ],
        }

    async def report(_self, job_id):
        assert job_id == ids["solo"]
        return {"verified": [{"finding_id": "f1"}]}

    monkeypatch.setattr(ControlPlaneClient, "deep_scan", deep)
    monkeypatch.setattr(ControlPlaneClient, "get", get)
    monkeypatch.setattr(ControlPlaneClient, "report", report)
    web = create_web(
        users=users,
        api_url="http://127.0.0.1:8000",
        target_url=target,
        artifacts=tmp_path,
        detector="ai-model",
        deep_scan_token="test-secret-" + "z" * 40,
        journeys=("login", "search", "cart"),
    )
    with TestClient(web) as client:
        login(client, ALICE)
        response = client.get(f"/deep-scans/{ids['scan']}?solo={ids['solo']}")
    assert response.status_code == 200
    assert "Informal comparison" in response.text
    assert "<td>$0.016</td><td>$0.032</td>" in response.text
    assert "<td>5.0 s</td><td>3.0 s</td>" in response.text
    assert all(
        job not in response.text for kind, job in ids.items() if kind not in {"solo", "scan"}
    )
