from fastapi.testclient import TestClient

from src.api.app import create_app
from src.api.operator import OperatorIdentity


def test_scripted_worker_and_operator_routes_can_coexist(tmp_path):
    token = "x" * 32
    app = create_app(
        str(tmp_path / "queue.db"),
        auto_dispatch=False,
        benchmark="shop",
        shop_detector="scripted-team",
        artifacts=tmp_path / "artifacts",
        operator_tokens={token: OperatorIdentity("t", "alice")},
    )
    assert set(app.state.plane.workers) == {"scripted-team-1"}
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        assert client.get(
            "/operator/identity", headers={"Authorization": "Bearer " + token}
        ).json() == {"tenant": "t", "actor": "alice"}
