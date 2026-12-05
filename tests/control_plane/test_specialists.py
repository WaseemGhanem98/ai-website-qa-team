import asyncio

from fastapi.testclient import TestClient

from benchmark.shop.app import create_shop
from src.control_plane.attempts import Outcome
from src.control_plane.engine import ControlPlane
from src.control_plane.models import JobRequest, State
from src.control_plane.process_worker import ProcessWorker
from src.control_plane.store import Store
from tests.conftest import benchmark_server


class ShopFailureWorker:
    name = "shop-test-worker"

    def __init__(self, origin, artifacts):
        from benchmark.shop.detector import baseline_factory

        self.detector = baseline_factory(origin, artifacts)

    async def start(self, job):
        import os

        result = await self.detector.start(job)
        if job.request.journey == "search":
            os._exit(2)
        if job.request.journey == "login":
            await asyncio.sleep(60)
        return result


def shop_failure_factory(origin, artifacts):
    return ShopFailureWorker(origin, artifacts)


async def test_specialist_batch_keeps_cart_result_when_search_crashes_and_login_hangs(tmp_path):
    site = create_shop(frozenset({"cart.total_ignores_quantity"}))
    with benchmark_server(app=site.app) as url:
        artifacts = tmp_path / "evidence"
        store = Store(str(tmp_path / "jobs.db"))
        plane = ControlPlane(store, concurrency=3)
        for i in range(3):
            plane.register(
                ProcessWorker(
                    f"shop-{i}",
                    factory="tests.control_plane.test_specialists:shop_failure_factory",
                    config={"origin": url, "artifacts": str(artifacts)},
                    artifacts=artifacts,
                )
            )
        batch = plane.submit_specialists(
            JobRequest(authorized=True, target_url=url, timeout_seconds=8),
            ("login", "search", "cart"),
        )
        assert len({task.job.id for task in batch.tasks}) == 3
        await asyncio.gather(*(plane.process_one() for _ in range(3)))
        completed = Store(store.path).collect(batch.id)
    assert completed.done
    assert [task.outcome for task in completed.tasks] == [
        Outcome.INCONCLUSIVE,
        Outcome.FAILED,
        Outcome.SUCCEEDED,
    ]
    login, _, cart = completed.tasks
    assert login.attempts[0].stopped_at is not None
    assert (artifacts / login.job.id / "1" / "actions.jsonl").is_file()
    assert cart.job.result.findings and cart.attempts[0].result == cart.job.result
    assert store.finish(login.attempts[0], State.COMPLETED, result=cart.job.result) is None


def test_public_resume_is_capped_at_two_total_attempts(tmp_path):
    # The worker subprocess imports this module on a read-only checkout.
    from src.api.app import create_app

    db = str(tmp_path / "jobs.db")
    with TestClient(create_app(db, auto_dispatch=False)) as client:
        job = client.post(
            "/jobs", json={"target_url": "http://127.0.0.1:8001", "authorized": True}
        ).json()
        store = Store(db)
        for number in (1, 2):
            claimed, attempt = store.claim_attempt("fixture", lease_seconds=30)
            assert claimed.id == job["id"] and attempt.number == number
            store.finish(attempt, State.FAILED, error="fixture")
            response = client.post(f"/jobs/{claimed.id}/resume")
            if number == 1:
                assert response.status_code == 200
            else:
                assert response.status_code == 409
                assert response.json()["detail"] == "attempt_limit_reached"


def test_dispatch_quarantines_already_queued_legacy_attempt_at_cap(tmp_path):
    store = Store(str(tmp_path / "jobs.db"))
    request = JobRequest(authorized=True, target_url="http://127.0.0.1:8001")
    legacy = store.create(request)
    fresh = store.create(request)
    with store.connect() as db:
        db.execute("UPDATE jobs SET attempt=2 WHERE id=?", (legacy.id,))
    claimed, _ = store.claim_attempt("fixture", lease_seconds=30)
    assert claimed.id == fresh.id
    assert store.get(legacy.id).error_code == "attempt_limit_reached"


def test_specialists_copy_every_request_field(tmp_path, monkeypatch):
    class FutureRequest(JobRequest):
        provenance_hint: str

    store = Store(str(tmp_path / "jobs.db"))
    request = FutureRequest(
        target_url="http://127.0.0.1:8011",
        authorized=True,
        timeout_seconds=42,
        journey="login",
        provenance_hint="preserve me",
    )
    captured = []
    original = store.fan_out

    def capture(requests):
        captured.extend(requests)
        return original(
            [JobRequest(**r.model_dump(include=set(JobRequest.model_fields))) for r in requests]
        )

    monkeypatch.setattr(store, "fan_out", capture)
    batch = ControlPlane(store).submit_specialists(request, ("cart", "search"))
    assert [child.journey for child in captured] == ["cart", "search"]
    for child in captured:
        for field in type(request).model_fields.keys() - {"journey"}:
            assert getattr(child, field) == getattr(request, field)
    for task in batch.tasks:
        for field in JobRequest.model_fields.keys() - {"journey"}:
            assert getattr(task.job.request, field) == getattr(request, field)
