import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from src.browser.gateway import EvidenceRef
from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.escalation import ApprovalError, ApprovalScope, Escalations
from src.control_plane.models import JobRequest, State
from src.control_plane.store import Store
from src.harnesses.budgeted_model import BudgetedModel
from src.harnesses.contracts import AttemptResult, HarnessError
from src.harnesses.openai_model import OpenAIModel
from src.harnesses.team_worker import TeamAgentWorker
from src.verification.candidates import CandidateError, candidate_from_evidence


def claim(tmp_path):
    store = Store(str(tmp_path / "queue.sqlite3"))
    job = store.create(
        JobRequest(target_url="http://127.0.0.1:8001", authorized=True, journey="cart")
    )
    return store, store.claim(job.id)


def evidence(tmp_path, job):
    from hashlib import sha256

    folder = tmp_path / job.id / str(job.attempt)
    folder.mkdir(parents=True)
    shot = folder / "002-cart.png"
    shot.write_bytes(b"controlled fixture image")
    reference = shot.relative_to(tmp_path).as_posix()
    proof = EvidenceRef(
        kind="screenshot",
        action_id=2,
        job_id=job.id,
        attempt=job.attempt,
        path=reference,
        sha256=sha256(shot.read_bytes()).hexdigest(),
    )
    log = folder / "actions.jsonl"
    log.write_text(
        "\n".join(
            json.dumps(item)
            for item in [
                {
                    "job_id": job.id,
                    "attempt": job.attempt,
                    "action_id": 1,
                    "kind": "navigate",
                    "outcome": "ok",
                    "path": "/",
                },
                {
                    "job_id": job.id,
                    "attempt": job.attempt,
                    "action_id": 2,
                    "kind": "screenshot",
                    "outcome": "ok",
                    "evidence": proof.model_dump(),
                },
            ]
        )
        + "\n"
    )
    trace = folder / "agent.jsonl"
    trace.write_text("{}\n")
    return shot, trace, log, reference + "#actions=1-2"


@pytest.mark.parametrize("mutation", ["none", "modified", "foreign", "missing", "trace_symlink"])
async def test_team_worker_separates_action_reference_and_attempt_files(tmp_path, mutation):
    _, job = claim(tmp_path)
    shot, trace, _, reference = evidence(tmp_path, job)
    if mutation == "modified":
        shot.write_bytes(b"changed")
    elif mutation == "foreign":
        reference = reference.replace(job.id, "0" * 32)
    elif mutation == "missing":
        shot.unlink()
    elif mutation == "trace_symlink":
        trace.unlink()
        outside = tmp_path / "outside.log"
        outside.write_text("fixture")
        trace.symlink_to(outside)

    async def run(assignment):
        return AttemptResult(
            outcome="bug_candidate",
            expected="consistent totals",
            observed="mismatch",
            action_ids=(1,),
            steps=("Inspect",),
            evidence_ref=reference,
            trace_ref=str(trace),
            cost_microusd=0,
            input_tokens=2,
            output_tokens=3,
        )

    worker = TeamAgentWorker(SimpleNamespace(run=run), gateway_artifacts=tmp_path)
    if mutation != "none":
        with pytest.raises(HarnessError, match="invalid_team_evidence"):
            await worker.start(job)
        return
    result = await worker.start(job)
    assert result.journey == "cart"
    assert result.findings[0].evidence_ref == reference
    assert (result.input_tokens, result.output_tokens) == (2, 3)
    assert result.verification == "not_independently_verified"
    assert str(shot) in result.artifacts and all(Path(path).is_file() for path in result.artifacts)


@pytest.mark.parametrize("mutation", ["json", "symlink", "inverted_range"])
def test_bad_candidate_log_or_range_fails_closed(tmp_path, mutation):
    _, job = claim(tmp_path)
    _, _, log, reference = evidence(tmp_path, job)
    if mutation == "json":
        log.write_text("invalid-json\n")
    elif mutation == "symlink":
        outside = tmp_path / "outside.jsonl"
        log.rename(outside)
        log.symlink_to(outside)
    else:
        reference = reference.replace("1-2", "3-2")
    with pytest.raises(CandidateError):
        candidate_from_evidence(
            artifacts=tmp_path,
            job_id=job.id,
            attempt=job.attempt,
            journey="cart",
            finding_id="f1",
            title="test",
            claim="fixture",
            evidence_ref=reference,
        )


async def test_raw_openai_call_cannot_bypass_durable_reservation(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic")
    calls = []

    def transport(request):
        calls.append(request)
        return httpx.Response(500)

    model = OpenAIModel(transport=httpx.MockTransport(transport), mock_credential="synthetic")
    with pytest.raises(HarnessError, match="durable_budget_required"):
        await model.call("test", [], [])
    assert calls == []


def test_live_approval_cannot_be_consumed_after_job_cancel(tmp_path):
    store, job = claim(tmp_path)
    approvals = Escalations(store.path, require_live_attempt=True)
    scope = ApprovalScope(
        "test-tenant", job.id, job.worker, job.attempt, "fixture_reset", "shop", 0
    )
    key = approvals.request(scope, ttl_seconds=30)
    approvals.decide(key, tenant=scope.tenant, actor="operator", decision="approved")
    store.transition(job.id, State.CANCELLED)
    approvals = Escalations(store.path)
    with pytest.raises(ApprovalError, match="approval_unavailable"):
        approvals.consume(key, scope)
    assert approvals.history(key, tenant=scope.tenant)[-1].event == "cancelled"


def test_gate_does_not_reuse_verdict_for_duplicate_finding_identity(tmp_path):
    from src.verification.gate import Gate
    from src.verification.models import Verdict
    from src.verification.verifier import VerdictSigner

    _, job = claim(tmp_path)
    _, _, _, reference = evidence(tmp_path, job)
    honest = candidate_from_evidence(
        artifacts=tmp_path,
        job_id=job.id,
        attempt=job.attempt,
        journey="cart",
        finding_id="f1",
        title="test",
        claim="fixture",
        evidence_ref=reference,
    )
    duplicate = honest.model_copy(update={"claim": "different claim"})
    signer = VerdictSigner.generate()
    verdict = signer.sign(
        Verdict(
            job_id=job.id,
            attempt=job.attempt,
            finding_id="f1",
            verdict="reproduced",
            verifier_job_id="1" * 32,
            utc="2026-11-22T00:00:00+00:00",
        )
    )
    report = Gate(signer).publish(job.id, [honest, duplicate], [verdict])
    assert not report.verified
    assert {item.reason for item in report.unresolved} == {"duplicate_finding_identity"}


@pytest.mark.parametrize("invalid", ["owner", "cancelled", "expired"])
async def test_attempt_bound_mock_requests_refuse_inactive_leases(tmp_path, monkeypatch, invalid):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-boundary-key")
    path = str(tmp_path / "attempt-bound.sqlite3")
    store = Store(path)
    job = store.create(JobRequest(target_url="http://127.0.0.1:8001", authorized=True))
    _, attempt = store.claim_attempt("trusted-fixture", lease_seconds=5)
    ledger = BudgetLedger(path)
    account = Account("synthetic", job.id)
    requests = []

    def transport(request):
        requests.append(request)
        assert ledger.totals(account) == (hold, None)
        with store.connect() as db:
            rows = db.execute(
                "SELECT attempt_number, state FROM budget_reservations WHERE job = ?", (job.id,)
            ).fetchall()
        assert [tuple(row) for row in rows] == [(attempt.number, "uncertain")]
        return httpx.Response(503)

    adapter = OpenAIModel(
        transport=httpx.MockTransport(transport), mock_credential="synthetic-boundary-key"
    )
    hold = adapter.pricing.reservation
    ledger.configure(account, job_cap=4 * hold)
    model = BudgetedModel(adapter, ledger, account, adapter.rate_card, attempt=attempt)
    with pytest.raises(HarnessError, match="^provider_request_failed$"):
        await model.call("synthetic", [], [])

    if invalid == "owner":
        model = BudgetedModel(
            adapter, ledger, account, adapter.rate_card, attempt=replace(attempt, owner="foreign")
        )
    elif invalid == "cancelled":
        store.transition(job.id, State.CANCELLED)
    else:
        with store.connect() as db:
            db.execute("UPDATE attempts SET lease_until = 0 WHERE job_id = ?", (job.id,))
        assert store.recover_expired() == 1

    with pytest.raises(HarnessError, match="^attempt_inactive$"):
        await model.call("synthetic", [], [])
    assert len(requests) == 1
    assert BudgetLedger(path).totals(account) == (hold, None)
