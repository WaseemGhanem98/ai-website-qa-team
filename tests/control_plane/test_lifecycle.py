import asyncio
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.control_plane import store as store_module
from src.control_plane.attempts import Outcome
from src.control_plane.engine import ControlPlane
from src.control_plane.models import State
from src.control_plane.process_worker import ProcessWorker
from src.control_plane.store import Store
from tests.control_plane.test_engine import FakeWorker, request


async def until(predicate, *, seconds=4):
    async with asyncio.timeout(seconds):
        while not predicate():
            await asyncio.sleep(0.01)


def make_store(tmp_path):
    return Store(str(tmp_path / "queue.sqlite3"))


def process_worker(tmp_path, behavior):
    return ProcessWorker(
        behavior,
        factory="tests.control_plane.process_fixtures:make_worker",
        config={
            "root": str(tmp_path),
            "marker": str(tmp_path / "marker"),
            "behavior": behavior,
        },
        artifacts=tmp_path,
    )


@pytest.mark.parametrize("concurrency", [2, 3])
async def test_parallel_workers_respect_limit(tmp_path, concurrency, monkeypatch):
    # Exercise real heartbeats and SQLite while controlling their lease clock. Host
    # scheduling stalls should not expire a batch in this concurrency test.
    now = 1_000.0
    monkeypatch.setattr(store_module, "time", SimpleNamespace(time=lambda: now))
    store = make_store(tmp_path)
    plane = ControlPlane(store, concurrency=concurrency, lease_seconds=0.2)
    gate = asyncio.Event()
    active = set()
    peak = 0
    names = set()

    class WaitingWorker(FakeWorker):
        async def start(self, job):
            nonlocal peak
            assert self.name not in active
            names.add(self.name)
            active.add(self.name)
            peak = max(peak, len(active))
            try:
                await gate.wait()
                return await super().start(job)
            finally:
                active.remove(self.name)

    for i in range(3):
        worker = WaitingWorker()
        worker.name = f"worker-{i}"
        plane.register(worker)
    jobs = [store.create(request()) for _ in range(5)]
    runner = asyncio.create_task(plane.run())
    try:
        await until(lambda: len(active) == concurrency)
        running = [job.id for job in jobs if store.get(job.id).state == State.RUNNING]
        first_leases = {job_id: store.watch(job_id).attempts[0].lease_until for job_id in running}
        now += 0.05
        await until(
            lambda: all(
                store.watch(job_id).attempts[0].lease_until > first_lease
                for job_id, first_lease in first_leases.items()
            )
        )
        assert sum(store.get(job.id).state == State.RUNNING for job in jobs) == concurrency
        gate.set()
        await until(lambda: all(store.get(job.id).state == State.COMPLETED for job in jobs))
        assert peak == concurrency and len(names) == 3
        assert all(len(store.watch(job.id).attempts) == 1 for job in jobs)
    finally:
        runner.cancel()
        with suppress(asyncio.CancelledError):
            await runner


def test_one_claim_per_attempt_and_stale_completion(tmp_path):
    store = make_store(tmp_path)
    job = store.create(request(), retry_safe=True)
    with ThreadPoolExecutor(max_workers=8) as pool:
        claims = list(
            pool.map(
                lambda i: Store(store.path).claim_attempt(f"worker-{i}", lease_seconds=10),
                range(8),
            )
        )
    (claimed,) = [claim for claim in claims if claim is not None]
    _, first = claimed
    store.finish(first, State.FAILED, error="worker_failed")
    store.transition(job.id, State.PENDING)
    _, second = store.claim_attempt("replacement", lease_seconds=10)
    assert not store.renew(first, lease_seconds=10)
    assert store.finish(first, State.FAILED) is None
    assert store.get(job.id).state == State.RUNNING
    assert store.finish(second, State.FAILED, error="replacement_failed").attempt == 2
    assert store.finish(second, State.CANCELLED) is None
    attempts = store.watch(job.id).attempts
    assert [a.number for a in attempts] == [1, 2]
    assert [a.error_code for a in attempts] == ["worker_failed", "replacement_failed"]


def test_restart_with_stale_and_cancelled_attempts(tmp_path):
    store = make_store(tmp_path)
    lost = store.create(request(), retry_safe=True)
    cancelled = store.create(request(), retry_safe=True)
    pending = store.create(request())
    _, first = store.claim_attempt("gone", lease_seconds=10)
    _, second = store.claim_attempt("gone", lease_seconds=10)
    store.transition(cancelled.id, State.CANCELLED)
    with store.connect() as db:
        db.execute("UPDATE attempts SET lease_until=0")
    reopened = Store(store.path)
    assert not reopened.renew(first, lease_seconds=10)
    assert reopened.finish(first, State.FAILED) is None
    assert reopened.recover_expired() == 1
    assert reopened.watch(lost.id).outcome == Outcome.INCONCLUSIVE
    assert reopened.watch(lost.id).attempts[0].stopped_at is None
    assert reopened.get(cancelled.id).state == State.CANCELLED
    assert reopened.finish(second, State.CANCELLED) is None
    for job in (lost, cancelled):
        with pytest.raises(ValueError, match="attempt_stop_unconfirmed"):
            reopened.transition(job.id, State.PENDING)
    assert reopened.claim("fresh").id == pending.id
    assert reopened.claim("fresh") is None


async def test_collect_mixed_batch_without_verifying(tmp_path):
    store = make_store(tmp_path)
    plane = ControlPlane(store, concurrency=3)
    batch = store.fan_out([request(timeout_seconds=0.025)] * 4)
    assert not batch.done
    await plane.cancel(batch.tasks[3].job.id)
    for behavior in ("pass", "fail", "slow"):
        worker = FakeWorker(behavior)
        worker.name = behavior
        plane.register(worker)
    await asyncio.gather(*(plane.process_one() for _ in range(3)))
    restored = Store(store.path).collect(batch.id)
    assert restored.done
    tasks = restored.tasks
    assert [task.outcome for task in tasks] == [
        Outcome.SUCCEEDED,
        Outcome.FAILED,
        Outcome.INCONCLUSIVE,
        Outcome.CANCELLED,
    ]
    evidence = tasks[0].attempts[0]
    assert evidence.result.artifacts == ["fixture://evidence"]
    assert evidence.result.verification == "not_independently_verified"
    assert evidence.worker == "pass"
    assert evidence.job_id == tasks[0].job.id
    assert evidence.started_at <= evidence.finished_at <= evidence.stopped_at
    assert tasks[1].attempts[0].error_code == "worker_failed"
    assert tasks[3].attempts == ()


@pytest.mark.parametrize("operator_cancel", [True, False])
async def test_real_process_stops_on_cancel_or_timeout(tmp_path, operator_cancel):
    store = make_store(tmp_path)
    plane = ControlPlane(store)
    worker = process_worker(tmp_path, "hang")
    plane.register(worker)
    job = store.create(request(timeout_seconds=2), retry_safe=True)
    marker = tmp_path / "marker"
    dispatch = asyncio.create_task(plane.process_one())
    await until(marker.exists)
    pid = int(marker.read_text())
    assert await worker.status(job.id) == "running"
    if operator_cancel:
        await plane.cancel(job.id)
    terminal = await asyncio.wait_for(dispatch, 4)
    assert terminal.state == (State.CANCELLED if operator_cancel else State.TIMED_OUT)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert store.watch(job.id).attempts[0].stopped_at is not None
    assert (await plane.resume(job.id)).state == State.PENDING


async def test_process_failure_never_replays_unsafe_effect(tmp_path):
    store = make_store(tmp_path)
    plane = ControlPlane(store)
    plane.register(process_worker(tmp_path, "fail_first"))
    job = store.create(request())
    # A separate queued job can still be supervised after an abrupt child exit.
    second = store.create(request())
    assert (await plane.process_one()).state == State.FAILED
    with pytest.raises(ValueError, match="retry_not_authorized"):
        await plane.resume(job.id)
    assert (await plane.process_one()).id == second.id
    assert await plane.process_one() is None
    assert (tmp_path / "marker").read_text().splitlines() == [job.id, second.id]
    assert len(store.watch(job.id).attempts) == 1


async def test_process_rejects_artifact_from_wrong_attempt(tmp_path):
    store = make_store(tmp_path)
    plane = ControlPlane(store)
    plane.register(process_worker(tmp_path, "wrong_attempt"))
    job = store.create(request())
    assert (await plane.process_one()).state == State.FAILED
    assert store.watch(job.id).attempts[0].result is None
    assert (tmp_path / job.id / "0" / "evidence.txt").is_file()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux parent-death signal")
async def test_abrupt_supervisor_death_kills_direct_child_and_fences_attempt(tmp_path):
    store = make_store(tmp_path)
    job = store.create(request())
    marker = tmp_path / "marker"
    supervisor = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "tests.control_plane.process_fixtures",
        store.path,
        str(tmp_path),
        str(marker),
    )
    try:
        await until(marker.exists)
        child = int(marker.read_text())
        supervisor.kill()
        await supervisor.wait()
        status = Path(f"/proc/{child}/stat")

        def stopped():
            try:
                return status.read_text().rsplit(")", 1)[1].split()[0] == "Z"
            except FileNotFoundError:
                return True

        await until(stopped)
        reopened = Store(store.path)
        plane = ControlPlane(reopened)
        runner = asyncio.create_task(plane.run())
        try:
            await until(lambda: reopened.watch(job.id).outcome == Outcome.INCONCLUSIVE)
            assert not marker.with_suffix(".late").exists()
            assert reopened.watch(job.id).attempts[0].stopped_at is None
            assert reopened.get(job.id).result is None
        finally:
            runner.cancel()
            with suppress(asyncio.CancelledError):
                await runner
    finally:
        if supervisor.returncode is None:
            supervisor.kill()
            await supervisor.wait()


def test_legacy_running_row_detected_after_schema_upgrade(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    import sqlite3

    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE jobs (id TEXT PRIMARY KEY, request TEXT NOT NULL, state TEXT NOT NULL,
                   attempt INTEGER NOT NULL, worker TEXT, error_code TEXT, result TEXT, trace TEXT NOT NULL)""")
        db.execute(
            "INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?)",
            ("legacy", request().model_dump_json(), "RUNNING", 1, "old", None, None, "[]"),
        )
    reopened = Store(str(path))
    assert reopened.recover_expired() == 1
    assert reopened.watch("legacy").outcome == Outcome.INCONCLUSIVE


async def test_three_distinct_processes_and_attempt_artifacts(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-inherit")
    store = make_store(tmp_path)
    plane = ControlPlane(store, concurrency=3)
    for number in range(3):
        worker = process_worker(tmp_path, "barrier")
        worker.name = f"process-{number}"
        plane.register(worker)
    batch = store.fan_out([request()] * 3)
    marker = tmp_path / "marker"
    runner = asyncio.create_task(plane.run())
    try:
        await until(lambda: all((marker / task.job.id).exists() for task in batch.tasks))
        pids = {int((marker / task.job.id).read_text()) for task in batch.tasks}
        assert len(pids) == 3
        assert all(record.outcome == Outcome.RUNNING for record in store.collect(batch.id).tasks)
        (marker / "release").touch()
        await until(lambda: store.collect(batch.id).done)
        for record in store.collect(batch.id).tasks:
            assert record.outcome == Outcome.SUCCEEDED
            (attempt,) = record.attempts
            assert attempt.result.artifacts == [
                str(tmp_path / record.job.id / "1" / "evidence.txt")
            ]
    finally:
        runner.cancel()
        with suppress(asyncio.CancelledError):
            await runner


async def test_restart_resumes_only_explicitly_safe_and_confirmed_stop(tmp_path):
    store = make_store(tmp_path)
    job = store.create(request(), retry_safe=True)
    _, old = store.claim_attempt("old-worker", lease_seconds=5)
    store.finish(old, State.FAILED, error="worker_failed")

    restarted = ControlPlane(Store(store.path))
    restarted.register(FakeWorker())
    assert restarted.store.claim("other") is None
    assert (await restarted.resume(job.id)).state == State.PENDING
    assert (await restarted.process_one()).state == State.COMPLETED
    first, second = restarted.store.watch(job.id).attempts
    assert (first.worker, first.state, second.worker, second.state) == (
        "old-worker",
        State.FAILED,
        "fixture",
        State.COMPLETED,
    )


async def test_cooperative_late_result_cannot_turn_timeout_into_success(tmp_path):
    class LateWorker(FakeWorker):
        async def start(self, job):
            try:
                await asyncio.Future()
            except asyncio.CancelledError:
                return await super().start(job)

    store = make_store(tmp_path)
    plane = ControlPlane(store)
    plane.register(LateWorker())
    job = store.create(request(timeout_seconds=0.025))
    assert (await plane.process_one()).state == State.TIMED_OUT
    assert store.watch(job.id).attempts[0].result is None


async def test_cancel_hook_failure_does_not_disable_lane(tmp_path):
    class CancellingHook(FakeWorker):
        async def cancel(self, job_id):
            raise asyncio.CancelledError

    store = make_store(tmp_path)
    worker = CancellingHook("slow")
    plane = ControlPlane(store)
    plane.register(worker)
    first = store.create(request(timeout_seconds=0.025))
    second = store.create(request())
    runner = asyncio.create_task(plane.run())
    try:
        await until(lambda: store.get(first.id).state == State.TIMED_OUT)
        # The second job can already be active. If so, cancel it and check a third.
        if store.get(second.id).state == State.RUNNING:
            await plane.cancel(second.id)
        worker.behavior = "pass"
        third = store.create(request())
        await until(lambda: store.get(third.id).state == State.COMPLETED)
    finally:
        runner.cancel()
        with suppress(asyncio.CancelledError):
            await runner
