from fastapi.testclient import TestClient

from src.api.app import create_app


def test_api_contract(tmp_path):
    with TestClient(create_app(str(tmp_path / "api.sqlite3"), auto_dispatch=False)) as client:
        assert client.get("/health").json()["status"] == "ok"
        assert client.get("/jobs/missing").status_code == 404
        response = client.post(
            "/jobs", json={"target_url": "http://127.0.0.1:8001", "authorized": True}
        )
        assert response.status_code == 201
        identifier = response.json()["id"]
        assert client.get(f"/jobs/{identifier}").json()["state"] == "PENDING"
        assert client.get(f"/jobs/{identifier}/result").status_code == 409
        assert client.post(f"/jobs/{identifier}/cancel").json()["state"] == "CANCELLED"
        assert client.post(f"/jobs/{identifier}/resume").json()["state"] == "PENDING"
        assert client.post(f"/jobs/{identifier}/resume").status_code == 409
        for payload in [
            {"target_url": "http://127.0.0.1:8001", "authorized": False},
            {"target_url": "http://127.0.0.1:8002", "authorized": True},
            {"target_url": "https://example.com", "authorized": True},
        ]:
            assert client.post("/jobs", json=payload).status_code == 422
