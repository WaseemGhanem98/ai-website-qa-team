"""Evaluation lease behavior with a scripted worker and the real SQLite store."""

import asyncio
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from scripts import run_model_eval
from src.control_plane import engine
from src.control_plane import store as job_store
from src.evaluation.model_session import model_shop
from src.evaluation.runner import Arms, Budget, WorkerReceipt, run_experiment
from tests.control_plane.test_engine import FakeWorker
from tests.evaluation.test_model_session import CLEAN, assignment
from tests.evaluation.test_run_model_eval import _manifest
from tests.evaluation.test_runner import plan


def _shop(tmp_path, worker, records):
    return model_shop(
        tmp_path / "scratch",
        ledger=tmp_path / "ledger.sqlite3",
        run_cap_microusd=1_000_000,
        worker=lambda *_: worker,
        log=records,
    )


async def test_a_renewal_delayed_beyond_five_seconds_survives_the_default_evaluation_lease(
    tmp_path, monkeypatch
):
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(job_store, "time", SimpleNamespace(time=lambda: clock.now))
    renewed = asyncio.Event()
    original_renew = job_store.Store.renew
    renewals = []

    async def delayed_sleep(seconds):
        if renewed.is_set():
            await asyncio.Future()
        await asyncio.sleep(0)
        clock.now += max(seconds, 6.0)

    class DelayedHeartbeat:
        sleep = staticmethod(delayed_sleep)

        def __getattr__(self, name):
            return getattr(asyncio, name)

    def record_renewal(store, attempt, *, lease_seconds):
        accepted = original_renew(store, attempt, lease_seconds=lease_seconds)
        renewals.append((clock.now - attempt.started_at, lease_seconds, accepted))
        renewed.set()
        return accepted

    class Worker(FakeWorker):
        async def start(self, job):
            await renewed.wait()
            return await super().start(job)

    monkeypatch.setattr(engine, "asyncio", DelayedHeartbeat())
    monkeypatch.setattr(job_store.Store, "renew", record_renewal)
    records = []
    async with _shop(tmp_path, Worker(), records)(CLEAN) as execute:
        receipt = await execute(assignment(("cart",), 250_000))
    [(elapsed, lease, accepted)] = renewals
    assert 5 < elapsed < lease == 30.0
    assert accepted and receipt.outcome == "completed"
    assert records[0].failure is None


async def test_an_expired_evaluation_lease_still_fails_the_trial_as_infrastructure(
    tmp_path, monkeypatch
):
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(job_store, "time", SimpleNamespace(time=lambda: clock.now))
    reclaimed = []
    finish = job_store.Store.finish

    def recover_before_late_result(store, attempt, *args, **kwargs):
        reclaimed.extend([store.recover_expired()])
        return finish(store, attempt, *args, **kwargs)

    class Worker(FakeWorker):
        async def start(self, job):
            # The supervisor stopped renewing. At expiry a late result must be fenced.
            clock.now += 31.0
            return await super().start(job)

    monkeypatch.setattr(job_store.Store, "finish", recover_before_late_result)
    records = []
    study = plan(tmp_path, repetitions=1, arms=Arms(widths=(1,)), budget=Budget(20, 20, 20, 20, 5))
    result = await run_experiment(study, _shop(tmp_path, Worker(), records), tmp_path / "out")
    assert reclaimed == [1, 1]
    assert [record.failure for record in records] == ["lease_expired", "lease_expired"]
    arm = result["arms"]["agents-1"]
    assert arm["infrastructure_trials"] == 2
    assert arm["reliable_trials"] == 0


@pytest.mark.parametrize(
    ("flags", "expected"), [([], 30.0), (["--worker-lease-seconds", "18.5"], 18.5)]
)
def test_lease_cli_reaches_the_worker_and_run_receipt(tmp_path, monkeypatch, flags, expected):
    from contextlib import asynccontextmanager

    configured = []

    def model_shop(_scratch, **kwargs):
        configured.append(kwargs.get("worker_lease_seconds"))

        @asynccontextmanager
        async def prepare(_scenario):
            async def execute(_task):
                return WorkerReceipt("behavioral_failure")

            yield execute

        return prepare

    monkeypatch.setattr(run_model_eval, "model_shop", model_shop)
    out = tmp_path / "out"
    assert run_model_eval.main([str(_manifest(tmp_path)), str(out), "--dry-run", *flags]) == 0
    (receipt,) = out.glob("*/run.json")
    assert configured == [expected]
    assert json.loads(receipt.read_text())["worker_lease_seconds"] == expected


async def test_the_trial_deadline_still_bounds_a_worker_with_a_longer_lease(tmp_path):
    study = replace(
        plan(tmp_path, repetitions=1, arms=Arms(widths=(1,)), budget=Budget(20, 20, 20, 20, 0.05)),
        worker_lease_seconds=30.0,
    )
    async with asyncio.timeout(5):
        result = await run_experiment(
            study, _shop(tmp_path, FakeWorker(behavior="slow"), []), tmp_path / "out"
        )
    arm = result["arms"]["agents-1"]
    assert arm["worker_counts"]["timeout"] == arm["infrastructure_trials"] == 2
