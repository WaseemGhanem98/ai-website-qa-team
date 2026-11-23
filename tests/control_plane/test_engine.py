import asyncio

import pytest
from pydantic import ValidationError

from src.control_plane.engine import ControlPlane
from src.control_plane.models import JobRequest, Result, State
from src.control_plane.store import Store


class FakeWorker:
    name = "fixture"

    def __init__(self, behavior="pass"):
        self.behavior = behavior
        self.called = []

    async def start(self, task):
        self.called.append(task.id)
        if self.behavior == "fail":
            raise RuntimeError("sensitive-secret-must-not-persist")
        if self.behavior == "slow":
            await asyncio.sleep(10)
        if self.behavior == "invalid":
            return {"outcome": "passed"}
        return Result(
            outcome="passed",
            expected="welcome",
            observed="welcome",
            severity="none",
            reproduction_steps=["login"],
            artifacts=["fixture://evidence"],
        )

    async def status(self, job_id):
        return "fixture"

    async def cancel(self, job_id):
        self.called.append("cancel")

    async def resume(self, job_id):
        self.called.append("resume")


@pytest.fixture
def store(tmp_path):
    return Store(str(tmp_path / "queue.sqlite3"))


def request(**kwargs):
    return JobRequest(target_url="http://127.0.0.1:8001", authorized=True, **kwargs)


async def test_creation_dispatch_result_persistence(store):
    plane = ControlPlane(store)
    worker = FakeWorker()
    plane.register(worker)
    job = store.create(request())
    assert job.state == State.PENDING
    completed = await plane.process_one()
    assert completed.state == State.COMPLETED
    assert completed.worker == worker.name and completed.attempt == 1
    assert worker.called == [job.id]
    restored = Store(store.path).get(job.id)
    assert restored.result == completed.result
    assert [e.event for e in restored.trace] == ["queued", "dispatched", "completed"]
    assert await plane.process_one() is None


async def test_pending_survives_reopen_and_no_worker(store):
    job = store.create(request())
    assert await ControlPlane(store).process_one() is None
    assert Store(store.path).claim("fixture").id == job.id
    assert store.claim("other") is None


@pytest.mark.parametrize(
    "behavior,state,code",
    [
        ("fail", State.FAILED, "worker_failed"),
        ("invalid", State.FAILED, "worker_failed"),
        ("slow", State.TIMED_OUT, "worker_timeout"),
    ],
)
async def test_failures_timeout_and_resume(store, behavior, state, code):
    plane = ControlPlane(store)
    worker = FakeWorker(behavior)
    plane.register(worker)
    job = store.create(request(timeout_seconds=0.02), retry_safe=True)
    result = await plane.process_one()
    assert result.state == state and result.error_code == code
    assert "sensitive-secret" not in result.model_dump_json()
    worker.behavior = "pass"
    await plane.resume(job.id)
    completed = await plane.process_one()
    assert completed.state == State.COMPLETED and completed.attempt == 2
    assert "resume" in worker.called


async def test_cancel_pending_and_running(store):
    plane = ControlPlane(store)
    worker = FakeWorker("slow")
    plane.register(worker)
    queued = store.create(request(), retry_safe=True)
    assert (await plane.cancel(queued.id)).state == State.CANCELLED
    await plane.resume(queued.id)
    runner = asyncio.create_task(plane.process_one())
    for _ in range(100):
        if worker.called:
            break
        await asyncio.sleep(0.001)
    assert (await plane.cancel(queued.id)).state == State.CANCELLED
    with pytest.raises(ValueError, match="attempt_still_stopping"):
        await plane.resume(queued.id)
    assert (await runner).state == State.CANCELLED
    assert "cancel" in worker.called
    assert (await plane.resume(queued.id)).state == State.PENDING


async def test_invalid_transitions_and_duplicate_registration(store):
    plane = ControlPlane(store)
    plane.register(FakeWorker())
    with pytest.raises(ValueError, match="duplicate"):
        plane.register(FakeWorker())
    job = store.create(request())
    with pytest.raises(ValueError):
        store.transition(job.id, State.COMPLETED)
    with pytest.raises(ValueError):
        await plane.resume(job.id)
    await plane.process_one()
    with pytest.raises(ValueError):
        await plane.cancel(job.id)


def test_structured_result_validation():
    with pytest.raises(ValidationError):
        Result(
            outcome="verified_bug",
            expected="x",
            observed="y",
            severity="high",
            artifacts=[],
            reproduction_steps=[],
        )


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8001",
        "http://169.254.169.254",
        "https://example.com",
        "http://127.0.0.1:8001/?redirect=x",
        "file:///etc/passwd",
        "http://user:password@127.0.0.1:8001",
        "http://127.0.0.1:8001/#fragment",
    ],
)
def test_scope_rejected(url):
    with pytest.raises(ValueError):
        JobRequest(target_url=url, authorized=True)


def test_fifo_and_concurrent_claims_are_unique(store):
    from concurrent.futures import ThreadPoolExecutor

    jobs = [store.create(request()) for _ in range(4)]
    assert store.claim("first").id == jobs[0].id
    with ThreadPoolExecutor(max_workers=3) as executor:
        claims = list(executor.map(store.claim, ["a", "b", "c"]))
    assert {job.id for job in claims} == {job.id for job in jobs[1:]}
    assert store.claim("empty") is None


async def test_dispatcher_shutdown_cancels_attempt(store):
    plane = ControlPlane(store)
    worker = FakeWorker("slow")
    plane.register(worker)
    job = store.create(request())
    runner = asyncio.create_task(plane.run())
    for _ in range(100):
        if worker.called:
            break
        await asyncio.sleep(0.001)
    runner.cancel()
    with pytest.raises(asyncio.CancelledError):
        await runner
    assert store.get(job.id).state == State.CANCELLED
    assert not plane.active


@pytest.mark.parametrize("behavior", ["pass", "fail", "invalid"])
async def test_cancel_after_worker_finishes_keeps_dispatcher_running(store, behavior):
    plane = ControlPlane(store)
    first = store.create(request())
    second = store.create(request())
    first_cancelled = asyncio.Event()
    second_completed = asyncio.Event()

    class FinishingWorker(FakeWorker):
        async def start(self, job):
            if job.id == first.id:
                finished = asyncio.current_task()
                assert finished is not None

                async def cancel_finished():
                    assert finished.done()
                    await plane.cancel(job.id)
                    first_cancelled.set()

                asyncio.create_task(cancel_finished())
                return await super().start(job)
            self.behavior = "pass"
            second_completed.set()
            return await super().start(job)

    plane.register(FinishingWorker(behavior))
    runner = asyncio.create_task(plane.run())
    try:
        await asyncio.wait_for(first_cancelled.wait(), 1)
        await asyncio.wait_for(second_completed.wait(), 1)
        async with asyncio.timeout(1):
            while store.get(second.id).state != State.COMPLETED:
                await asyncio.sleep(0)
    finally:
        runner.cancel()
        with pytest.raises(asyncio.CancelledError):
            await runner
    assert store.get(first.id).state == State.CANCELLED
    assert store.get(first.id).result is None
    assert store.get(second.id).state == State.COMPLETED


async def test_shutdown_propagates_while_explicitly_cancelled_worker_cleans_up(store):
    plane = ControlPlane(store)
    started = asyncio.Event()
    cleaning = asyncio.Event()
    release = asyncio.Event()

    class CleaningWorker(FakeWorker):
        async def start(self, job):
            started.set()
            try:
                await asyncio.Future()
            finally:
                cleaning.set()
                await release.wait()

    plane.register(CleaningWorker())
    first = store.create(request())
    second = store.create(request())
    runner = asyncio.create_task(plane.run())
    try:
        await asyncio.wait_for(started.wait(), 1)
        await plane.cancel(first.id)
        await asyncio.wait_for(cleaning.wait(), 1)
        runner.cancel()
        done, _ = await asyncio.wait({runner}, timeout=0.3)
        assert runner in done
        assert runner.cancelled()
        assert store.get(first.id).state == State.CANCELLED
        assert store.get(second.id).state == State.PENDING
    finally:
        release.set()
        if not runner.done():
            runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
