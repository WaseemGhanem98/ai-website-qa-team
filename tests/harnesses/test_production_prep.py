import asyncio
from contextlib import asynccontextmanager

import pytest

from src.control_plane.models import JobRequest
from src.control_plane.store import Store
from src.harnesses.contracts import HarnessError
from src.harnesses.production import Evidence, ProductionWorker

ORIGIN = "http://127.0.0.1:8001"


class FakeBackend:
    def __init__(self, outcome="bug_candidate", evidence="e1", cost=0, pause=False):
        self.outcome = outcome
        self.evidence = evidence
        self.cost = cost
        self.pause = pause
        self.started = asyncio.Event()
        self.requests = []
        self.closed = 0

    @asynccontextmanager
    async def open(self, request):
        self.requests.append(request)
        try:
            yield self
        finally:
            self.closed += 1

    async def wait(self):
        self.started.set()
        if self.pause:
            await asyncio.Future()
        return {
            "session_id": "mock-session",
            "outcome": self.outcome,
            "evidence_id": self.evidence,
            "input_tokens": 10,
            "output_tokens": 3,
            "cost_microusd": self.cost,
        }


def evidence(request, identifier):
    if identifier == "e1":
        return Evidence(
            "login grants access",
            "login rejected",
            ("login",),
            f"{request.job_id.hex}/{request.attempt}/evidence.png",
        )
    return None


def setup(tmp_path, backend, *, timeout=1, origin=ORIGIN):
    store = Store(str(tmp_path / "queue.sqlite3"))
    store.create(JobRequest(target_url=origin, authorized=True, timeout_seconds=timeout))
    worker = ProductionWorker(origin=ORIGIN, backend=backend.open, resolve_evidence=evidence)
    return worker, store.claim(worker.name)


async def test_normalizes_mock_only_completion_with_bound_evidence(tmp_path):
    backend = FakeBackend()
    worker, job = setup(tmp_path, backend)
    result = await worker.start(job)
    assert result.outcome == "bug_candidate"
    assert result.verification == "not_independently_verified"
    assert (result.input_tokens, result.output_tokens, result.cost_microusd) == (10, 3, 0)
    assert result.artifacts == [f"{job.id}/1/evidence.png"]
    assert await worker.status(job.id) == "completed"
    assert worker.receipt(job.id).session_id == "mock-session"
    assert worker.receipt(job.id).input_tokens == 10
    assert not hasattr(backend.requests[0], "target_url")
    assert backend.closed == 1


@pytest.mark.parametrize(
    ("backend_args", "code"),
    [
        ({"outcome": "verified"}, "invalid_production_completion"),
        ({"evidence": "../../secret"}, "invalid_production_completion"),
        ({"evidence": "unknown"}, "production_evidence_unavailable"),
        ({"cost": 3}, "v1_result_requires_zero_cost"),
    ],
)
async def test_rejects_invalid_or_unsupported_output(tmp_path, backend_args, code):
    backend = FakeBackend(**backend_args)
    worker, job = setup(tmp_path, backend)
    with pytest.raises(HarnessError, match=code):
        await worker.start(job)
    assert await worker.status(job.id) == "failed"
    assert worker.receipt(job.id) is None
    assert backend.closed == 1


async def test_timeout_and_cancel_close_backend(tmp_path):
    backend = FakeBackend(pause=True)
    worker, job = setup(tmp_path, backend, timeout=0.025)
    with pytest.raises(TimeoutError):
        await worker.start(job)
    assert await worker.status(job.id) == "timed_out"
    retry = job.model_copy(update={"attempt": 2})
    await worker.resume(retry.id)
    assert await worker.status(job.id) == "ready_to_restart"
    backend.started.clear()
    task = asyncio.create_task(worker.start(retry))
    await asyncio.wait_for(backend.started.wait(), 1)
    await worker.cancel(retry.id)
    with pytest.raises(asyncio.CancelledError):
        await task
    assert backend.closed == 2
    assert await worker.status(job.id) == "cancelled"


async def test_scope_checked_before_mock_session(tmp_path):
    backend = FakeBackend()
    worker, job = setup(tmp_path, backend, origin="http://127.0.0.1:8002")
    with pytest.raises(HarnessError, match="target_out_of_scope"):
        await worker.start(job)
    assert backend.requests == []


async def test_cart_stays_unregistered_at_the_preparatory_backend_boundary(tmp_path):
    backend = FakeBackend()
    worker, job = setup(tmp_path, backend)
    cart = job.model_copy(update={"request": job.request.model_copy(update={"journey": "cart"})})
    with pytest.raises(HarnessError, match="production_journey_unsupported"):
        await worker.start(cart)
    assert backend.requests == []
    assert worker.receipt(job.id) is None


@pytest.mark.parametrize("stop", ["cancel", "deadline"])
async def test_backend_that_swallows_stop_cannot_publish_receipt(tmp_path, stop):
    class StopSwallowingBackend(FakeBackend):
        async def wait(self):
            self.started.set()
            try:
                await asyncio.Future()
            except asyncio.CancelledError:
                return await super().wait()

    backend = StopSwallowingBackend()
    worker, job = setup(tmp_path, backend, timeout=0.1 if stop == "deadline" else 3)
    task = asyncio.create_task(worker.start(job))
    await asyncio.wait_for(backend.started.wait(), timeout=2)
    if stop == "cancel":
        await worker.cancel(job.id)
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await worker.status(job.id) == "cancelled"
    else:
        with pytest.raises(TimeoutError):
            await task
        assert await worker.status(job.id) == "timed_out"
    assert worker.receipt(job.id) is None and backend.closed == 1
