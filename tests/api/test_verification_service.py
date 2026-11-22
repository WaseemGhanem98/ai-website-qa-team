"""Completed jobs are verified in the control plane, and the gate's report is served."""

import time
from contextlib import contextmanager

from fastapi.testclient import TestClient

from benchmark.shop.app import create_shop
from src.api.app import create_app
from tests.conftest import benchmark_server


@contextmanager
def shop_api(tmp_path, *defects: str, dispatch: bool = True):
    shop = create_shop(frozenset(defects))
    with benchmark_server(app=shop.app) as site:
        app = create_app(
            str(tmp_path / "api.sqlite3"),
            auto_dispatch=dispatch,
            benchmark_url=site,
            benchmark="shop",
            artifacts=tmp_path / "artifacts",
        )
        with TestClient(app) as client:
            yield client, site


def run_job(client: TestClient, site: str, journey: str) -> str:
    body = {"target_url": site, "authorized": True, "journey": journey, "timeout_seconds": 60}
    return client.post("/jobs", json=body).json()["id"]


def wait_report(client: TestClient, job: str) -> dict:
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        response = client.get(f"/jobs/{job}/report")
        if response.status_code == 200:
            return response.json()
        assert response.status_code == 409, response.text
        time.sleep(0.2)
    raise AssertionError("report never became available")


def test_seeded_bug_is_verified_and_reported(tmp_path):
    with shop_api(tmp_path, "cart.total_ignores_quantity") as (client, site):
        job = run_job(client, site, "cart")
        report = wait_report(client, job)
    oracles = {finding["oracle_id"] for finding in report["verified"]}
    assert oracles == {"cart.total_reflects_quantity"}
    assert report["counts"]["verified"] >= 1
    assert all(f["claim"].startswith("[untrusted detector claim]") for f in report["verified"])


def test_clean_job_gets_an_empty_report(tmp_path):
    with shop_api(tmp_path) as (client, site):
        job = run_job(client, site, "search")
        report = wait_report(client, job)
    assert report["counts"] == {"verified": 0, "unresolved": 0}


def test_report_states_before_and_unknown(tmp_path):
    with shop_api(tmp_path, dispatch=False) as (client, site):
        job = run_job(client, site, "login")
        assert client.get(f"/jobs/{job}/report").status_code == 409
        assert client.get(f"/jobs/{'0' * 32}/report").status_code == 404


async def test_unreproduced_findings_stay_unresolved(tmp_path):
    """Findings captured on a seeded shop, verified against a clean one: nothing is published."""
    from benchmark.shop.detector import SECRETS, BaselineDetector
    from benchmark.shop.oracles import SHOP_ORACLES
    from src.browser.gateway import Scope
    from src.control_plane.models import JobRequest, State
    from src.control_plane.store import Store
    from src.verification.gate import Gate
    from src.verification.service import ReportStore, VerificationService
    from src.verification.verifier import VerdictSigner, Verifier

    root = tmp_path / "artifacts"
    store = Store(str(tmp_path / "q.sqlite3"))
    reports = ReportStore(str(tmp_path / "q.sqlite3"))
    seeded, clean = create_shop(frozenset({"cart.total_ignores_quantity"})), create_shop()
    with benchmark_server(app=seeded.app) as bad, benchmark_server(app=clean.app) as good:
        job = store.create(JobRequest(target_url=bad, authorized=True, journey="cart"))
        claimed, attempt = store.claim_attempt("baseline", lease_seconds=120)
        result = await BaselineDetector(bad, root).start(claimed)
        assert result.findings
        store.finish(attempt, State.COMPLETED, result=result)

        async def no_reset() -> None:
            return None

        signer = VerdictSigner.generate()
        verifier = Verifier(
            scope=Scope(origin=good),
            detector_artifacts=root,
            verifier_artifacts=root / "verification",
            secrets=SECRETS,
            oracles=SHOP_ORACLES,
            reset=no_reset,
            signer=signer,
        )
        service = VerificationService(
            reports=reports, verifier=verifier, gate=Gate(signer), artifacts=root
        )
        assert await service.run_once() == 1
    report = reports.get(job.id, 1)
    assert report is not None
    assert report["verified"] == []
    assert {u["reason"] for u in report["unresolved"]} == {"not_reproduced"}
    assert await service.run_once() == 0  # stored once per attempt
