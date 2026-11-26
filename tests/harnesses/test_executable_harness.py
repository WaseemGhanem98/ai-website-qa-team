"""Executable prototype checks against trusted fixtures and the real localhost shop."""

import asyncio
import json
import shutil
import sys
from contextlib import asynccontextmanager

import pytest

from benchmark.shop.controls import SHOP_CONTROLS
from src.browser.gateway import Scope
from src.browser.tools import gateway_factory
from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.engine import ControlPlane
from src.control_plane.isolated_team import detector_sandbox_available
from src.control_plane.models import JobRequest, State
from src.control_plane.store import Store
from src.harnesses import experimental_production as prototype
from src.harnesses import fake_codex_transport as transport
from src.harnesses.agent import AgentHarness
from src.harnesses.contracts import HarnessError, Limits, ModelCall
from src.harnesses.detector_ipc import CART_ASSERTION
from src.harnesses.team_worker import TeamAgentWorker
from src.verification.candidates import candidate_from_evidence
from src.verification.gate import Gate
from src.verification.verifier import VerdictSigner
from tests.verification.test_replay_assertion import assertion_verifier
from tests.verification.test_verifier import shop

_ORIGIN = "http://127.0.0.1:8001"


@pytest.fixture(scope="module", autouse=True)
def namespace():
    if sys.platform != "linux" or not shutil.which("bwrap") or not detector_sandbox_available():
        pytest.skip("host refused required executable namespaces")


@pytest.mark.parametrize("defect", [None, "cart.total_ignores_quantity"], ids=["clean", "seeded"])
async def test_same_cart_job_result_and_signed_gate_for_both_harnesses(tmp_path, defect):
    class Scripted:
        pricing = transport.FakeSession.pricing

        async def call(self, system, history, tools):
            turn = (len(history) - 1) // 2
            if turn < len(transport.CART_STEPS):
                name, payload = "activate", {"control": transport.CART_STEPS[turn]}
            else:
                name, payload = "report_assertion", transport.CART_REPORT
            return ModelCall(
                name=name, arguments=json.dumps(payload), input_tokens=2, output_tokens=1
            )

    with shop(*([defect] if defect else [])) as (origin, admin, _):
        for kind in ("team", "executable"):
            root = tmp_path / kind
            artifacts = root / "detector"
            store = Store(str(root / "queue.db"))
            request = JobRequest(
                target_url=origin, authorized=True, journey="cart", timeout_seconds=45
            )
            job = store.create(request)
            account = Account("demo", job.id, "fixture")
            ledger = BudgetLedger(store.path)
            ledger.configure(account, job_cap=0, run_cap=0)
            if kind == "team":
                harness = AgentHarness(
                    model=Scripted(),
                    browser=gateway_factory(
                        scope=Scope(origin=origin),
                        artifacts=artifacts,
                        secrets={},
                        controls={k: SHOP_CONTROLS["cart"][k] for k in transport.CART_STEPS},
                        isolate_network=True,
                    ),
                    origin=origin,
                    controls=transport.CART_STEPS,
                    limits=Limits(turns=4, actions=3),
                    trace_root=artifacts,
                    assertion_properties=(CART_ASSERTION,),
                )
                worker = TeamAgentWorker(
                    harness,
                    gateway_artifacts=artifacts,
                    detector_label="scripted, knows expected values",
                )
            else:
                worker = prototype.ExperimentalProductionWorker(
                    store=store,
                    origin=origin,
                    artifacts=artifacts,
                    executable=transport.FakeExecutable(transport.FAKE_SCRIPT),
                )
            plane = ControlPlane(store)
            plane.register(worker)
            completed = await plane.process_one()
            assert completed.state == State.COMPLETED, completed
            assert await worker.status(job.id) == "completed"
            result = completed.result
            assert result and result.journey == "cart"
            assert result.detector_label == "scripted, knows expected values"
            assert (result.input_tokens, result.output_tokens, result.cost_microusd) == (8, 4, 0)
            assert ledger.totals(account) == (0, 0)
            assert result.reproduction_steps == [
                f"Activate {step}" for step in transport.CART_STEPS
            ]
            (finding,) = result.findings
            candidate = candidate_from_evidence(
                artifacts=artifacts,
                job_id=job.id,
                attempt=1,
                journey="cart",
                finding_id=finding.finding_id,
                title=finding.title,
                claim=finding.claim,
                evidence_ref=finding.evidence_ref,
                assertion=finding.assertion,
            )
            signer = VerdictSigner.generate()
            verdict = await assertion_verifier(origin, admin, root, signer).verify(candidate)
            assert signer.valid(verdict)
            gated = Gate(signer, credit_basis="replay_assertion").publish(
                job.id, [candidate], [verdict]
            )
            assert len(gated.verified) == int(bool(defect))
            if defect:
                assert gated.verified[0].verdict.oracle_id == "cart.total_reflects_quantity"
            else:
                assert verdict.verdict == "not_reproduced"
            if kind == "executable":
                receipt = worker.receipt(job.id)
                assert receipt and (
                    receipt.attempt,
                    receipt.input_tokens,
                    receipt.output_tokens,
                ) == (1, 8, 4)


def claim(tmp_path, mode, *, timeout=4, **fixture):
    store = Store(str(tmp_path / "queue.db"))
    store.create(
        JobRequest(target_url=_ORIGIN, authorized=True, journey="cart", timeout_seconds=timeout)
    )
    worker = prototype.ExperimentalProductionWorker(
        store=store,
        origin=_ORIGIN,
        artifacts=tmp_path / "artifacts",
        executable=transport.FakeExecutable(transport.FAKE_SCRIPT, mode=mode, **fixture),
    )
    job, attempt = store.claim_attempt(worker.name, lease_seconds=30)
    return store, worker, job, attempt


@pytest.fixture
def browser(monkeypatch):
    entered, release = asyncio.Event(), asyncio.Event()
    calls = []

    class Browser:
        async def activate(self, control):
            calls.append(control)
            entered.set()
            await release.wait()
            return {"text": "synthetic cart", "evidence_ref": "fixture.png"}

    @asynccontextmanager
    async def open_browser(_assignment):
        yield Browser()

    monkeypatch.setattr(prototype, "gateway_factory", lambda **_: open_browser)
    return calls, entered, release


@pytest.mark.parametrize(
    ("mode", "code", "calls_expected"),
    [
        ("shell", "invalid_fake_event", 0),
        ("file", "invalid_fake_event", 0),
        ("network", "invalid_fake_event", 0),
        ("mcp", "invalid_fake_event", 0),
        ("unknown_control", "invalid_fake_event", 0),
        ("wrong_attempt", "fake_event_identity", 0),
        ("wrong_worker", "fake_event_identity", 0),
        ("wrong_run", "fake_event_identity", 0),
        ("wrong_session", "fake_event_identity", 0),
        ("forge_evidence", "invalid_fake_event", 0),
        ("duplicate", "fake_event_sequence", 0),
        ("late_duplicate", "fake_event_sequence", 3),
        ("malformed", "invalid_fake_event", 0),
        ("reordered", "fake_event_sequence", 0),
        ("missing_usage", "fake_event_missing", 3),
        ("bad_usage", "fake_usage_mismatch", 3),
        ("bad_usage_schema", "invalid_fake_event", 3),
        ("trailing", "fake_event_trailing", 3),
        ("oversize", "invalid_fake_event", 0),
    ],
)
async def test_untrusted_events_fail_closed(tmp_path, browser, mode, code, calls_expected):
    calls, _, release = browser
    release.set()
    _, worker, job, _ = claim(tmp_path, mode)
    with pytest.raises(HarnessError, match=f"^{code}$"):
        await worker.start(job)
    assert len(calls) == calls_expected
    assert worker.receipt(job.id) is None
    assert await worker.status(job.id) == "failed"


@pytest.mark.parametrize("stop", ["cancel", "expiry", "deadline"])
async def test_active_gateway_cancel_or_expiry_reaps_fake_tree(tmp_path, browser, stop):
    calls, entered, release = browser
    store, worker, job, _ = claim(tmp_path, "fork_and_wait", timeout=2)
    task = asyncio.create_task(worker.start(job))
    await asyncio.wait_for(entered.wait(), 2)
    assert await worker.status(job.id) == "running"
    if stop == "cancel":
        store.transition(job.id, State.CANCELLED)
        await worker.cancel(job.id)
        expected = asyncio.CancelledError
    elif stop == "expiry":
        with store.connect() as db:
            db.execute("UPDATE attempts SET lease_until=0 WHERE job_id=?", (job.id,))
        release.set()
        expected = HarnessError
    else:
        expected = TimeoutError
    with pytest.raises(expected) as stopped:
        await asyncio.wait_for(task, 6)
    if stop == "expiry":
        assert str(stopped.value) == "fake_attempt_stale"
    assert calls == ["find_ceramic_mug"]
    trace = tmp_path / "artifacts" / job.id / "1" / "agent.jsonl"
    assert "action_completed" not in trace.read_text()
    assert worker.receipt(job.id) is None
    # The fake forks into a separate session and both hold stdout open. The worker
    # cannot leave cleanup until the sandbox process is reaped AND that pipe hits EOF.
    assert (
        await worker.status(job.id)
        == {"cancel": "cancelled", "expiry": "failed", "deadline": "timed_out"}[stop]
    )
    await worker.resume(job.id)
    assert await worker.status(job.id) == "ready_to_restart"


async def test_namespace_keeps_synthetic_credentials_files_and_host_listener_out(
    tmp_path,
    monkeypatch,
    browser,
):
    hits = []

    async def hit(reader, writer):
        hits.append(True)
        writer.close()
        await writer.wait_closed()

    synthetic = tmp_path / "host-canary.txt"
    synthetic.write_text("synthetic host data")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-credential-canary")
    monkeypatch.setenv("PROTOTYPE_SECRET_CANARY", "synthetic-env-canary")
    async with await asyncio.start_server(hit, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        _, worker, job, _ = claim(tmp_path, "canaries", probe_port=port, canary_path=synthetic)
        browser[2].set()
        # The fixture reports readiness only after the independent checks pass.
        # Its intentional forbidden event is then rejected by the parent.
        with pytest.raises(HarnessError, match="^invalid_fake_event$"):
            await worker.start(job)
    assert hits == [] and browser[0] == [] and worker.receipt(job.id) is None


def test_operator_must_select_only_the_bundled_fake(tmp_path):
    path = tmp_path / "alternate.py"
    path.write_text("raise AssertionError")
    with pytest.raises(ValueError, match="fake_executable_required"):
        transport.FakeExecutable(path)


async def test_supervisor_retry_has_a_new_attempt_and_lease(tmp_path, browser):
    calls, entered, _ = browser
    store = Store(str(tmp_path / "queue.db"))
    job = store.create(
        JobRequest(target_url=_ORIGIN, authorized=True, journey="cart"), retry_safe=True
    )
    worker = prototype.ExperimentalProductionWorker(
        store=store,
        origin=_ORIGIN,
        artifacts=tmp_path / "artifacts",
        executable=transport.FakeExecutable(transport.FAKE_SCRIPT, mode="fork_and_wait"),
    )
    plane = ControlPlane(store)
    plane.register(worker)
    for number in (1, 2):
        entered.clear()
        task = asyncio.create_task(plane.process_one())
        await asyncio.wait_for(entered.wait(), 3)
        await plane.cancel(job.id)
        cancelled = await asyncio.wait_for(task, 6)
        assert cancelled.state == State.CANCELLED and cancelled.attempt == number
        assert worker.receipt(job.id) is None
        if number == 1:
            assert (await plane.resume(job.id)).state == State.PENDING
    assert calls == ["find_ceramic_mug"] * 2
    assert all(a.stopped_at is not None for a in store.watch(job.id).attempts)
    with pytest.raises(ValueError, match="attempt_limit_reached"):
        await plane.resume(job.id)


async def test_saved_request_must_match_before_child_or_browser_start(tmp_path, browser):
    _, worker, job, _ = claim(tmp_path, "fork_and_wait")
    changed = job.model_copy(
        update={"request": job.request.model_copy(update={"timeout_seconds": 0.01})}
    )
    with pytest.raises(HarnessError, match="^fake_task_scope$"):
        await worker.start(changed)
    assert browser[0] == [] and worker.receipt(job.id) is None
