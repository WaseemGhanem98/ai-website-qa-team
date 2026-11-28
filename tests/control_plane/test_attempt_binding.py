from dataclasses import replace
from pathlib import Path
from time import time

import pytest

from src.control_plane.attempts import Attempt, live_attempt
from src.control_plane.models import JobRequest
from src.control_plane.store import Store


@pytest.fixture
def live_claim(tmp_path: Path) -> tuple[Store, Attempt]:
    store = Store(str(tmp_path / "queue.sqlite3"))
    store.create(JobRequest(target_url="http://127.0.0.1:8001", authorized=True))
    claimed = store.claim_attempt("cart-worker", lease_seconds=30)
    assert claimed is not None
    return store, claimed[1]


def test_live_attempt_accepts_persisted_worker(live_claim: tuple[Store, Attempt]) -> None:
    store, attempt = live_claim
    with store.connect() as db:
        assert live_attempt(db, attempt, time())


def test_live_attempt_denies_a_mismatched_worker(live_claim: tuple[Store, Attempt]) -> None:
    store, attempt = live_claim
    with store.connect() as db:
        assert not live_attempt(db, replace(attempt, worker="different-worker"), time())


def test_live_attempt_denies_inconsistent_job_worker(live_claim: tuple[Store, Attempt]) -> None:
    store, attempt = live_claim
    with store.connect() as db:
        db.execute("UPDATE jobs SET worker=? WHERE id=?", ("different-worker", attempt.job_id))
        assert not live_attempt(db, attempt, time())
