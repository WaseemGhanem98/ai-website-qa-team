"""The real Codex CLI binary on a Cart job, with a scripted provider. No network, no spend.

Needs Linux, bubblewrap namespaces and QA_CODEX_BINARY (the Docker host from
scripts/codex_host.sh provides all three). The provider is an httpx MockTransport that answers
Codex's Responses requests with a fixed sequence of gateway tool calls, so the test checks the
CLI, sandbox, broker, gateway, harness, ledger, verifier and gate together.
"""

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

import httpx
import pytest

from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.engine import ControlPlane
from src.control_plane.isolated_team import detector_sandbox_available
from src.control_plane.models import JobRequest, State
from src.control_plane.store import Store
from src.harnesses import codex_cli as codex
from src.harnesses.codex_worker import LABEL, CodexProductionWorker
from src.harnesses.fake_codex_transport import CART_REPORT, CART_STEPS
from src.verification.candidates import candidate_from_evidence
from src.verification.gate import Gate
from src.verification.verifier import VerdictSigner
from tests.verification.test_replay_assertion import assertion_verifier
from tests.verification.test_verifier import shop

BINARY = os.environ.get("QA_CODEX_BINARY", "")


@pytest.fixture(scope="module", autouse=True)
def host():
    if sys.platform != "linux" or not shutil.which("bwrap") or not detector_sandbox_available():
        pytest.skip("host refused required namespaces")
    if not BINARY or not Path(BINARY).is_file():
        pytest.skip("QA_CODEX_BINARY not installed")


class ScriptedProvider:
    """Answers request n with the n-th scripted output item and records what Codex sent."""

    def __init__(self, script):
        self.script = list(script)
        self.bodies: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.bodies.append(body)
        n = len(self.bodies)
        item = self.script[n - 1] if n <= len(self.script) else _message("done")
        response = {
            "id": f"resp_{n}",
            "object": "response",
            "model": codex.MODEL,
            "status": "completed",
            "output": [item],
            # The full usage shape OpenAI returns; Codex rejects a response without it.
            "usage": {
                "input_tokens": 1000,
                "input_tokens_details": {"cached_tokens": 0},
                "output_tokens": 50,
                "output_tokens_details": {"reasoning_tokens": 0},
                "total_tokens": 1050,
            },
        }
        events = [
            {
                "type": "response.created",
                "response": {**response, "status": "in_progress", "output": []},
            },
            {"type": "response.output_item.added", "output_index": 0, "item": item},
            {"type": "response.output_item.done", "output_index": 0, "item": item},
            {"type": "response.completed", "response": response},
        ]
        data = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
        return httpx.Response(
            200, content=data.encode(), headers={"content-type": "text/event-stream"}
        )


def _call(n, name, arguments):
    return {
        "type": "function_call",
        "id": f"fc_{n}",
        "call_id": f"call_{n}",
        "namespace": codex.NAMESPACE,
        "name": name,
        "arguments": json.dumps(arguments),
        "status": "completed",
    }


def _message(text):
    return {
        "type": "message",
        "id": "msg_1",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    }


CART_SCRIPT = [
    *(_call(n, "activate", {"control": step}) for n, step in enumerate(CART_STEPS, 1)),
    _call(4, "report_assertion", CART_REPORT),
]


def _run(tmp_path, origin, provider, *, timeout=60):
    artifacts = tmp_path / "detector"
    store = Store(str(tmp_path / "queue.db"))
    job = store.create(
        JobRequest(target_url=origin, authorized=True, journey="cart", timeout_seconds=timeout)
    )
    ledger = BudgetLedger(store.path)
    account = Account("demo", job.id, "conformance")
    ledger.configure(account, job_cap=1_000_000, run_cap=1_000_000)
    worker = CodexProductionWorker(
        store=store,
        origin=origin,
        artifacts=artifacts,
        binary=codex.CodexBinary(Path(BINARY)),
        upstream=codex.Upstream(
            key="sk-test-not-a-real-key-000000",
            url="https://provider.invalid/v1/responses",
            transport=httpx.MockTransport(provider),
        ),
        ledger=ledger,
        account_for=lambda _task: account,
    )
    plane = ControlPlane(store)
    plane.register(worker)
    return store, job, ledger, account, worker, plane, artifacts


@pytest.mark.parametrize("defect", [None, "cart.total_ignores_quantity"], ids=["clean", "seeded"])
async def test_real_codex_cli_runs_the_cart_job_through_the_gateway_and_gate(tmp_path, defect):
    provider = ScriptedProvider(CART_SCRIPT)
    with shop(*([defect] if defect else [])) as (origin, admin, _):
        store, job, ledger, account, worker, plane, artifacts = _run(tmp_path, origin, provider)
        completed = await plane.process_one()
        assert completed.state == State.COMPLETED, (completed, worker.failure_code(job.id))
        result = completed.result
        assert result and result.detector_label == LABEL
        assert result.reproduction_steps == [f"Activate {step}" for step in CART_STEPS]
        # Four settled requests at the conservative rate card: 1,000 in and 50 out each.
        usage = ledger.job_usage(account)
        assert (usage.requests, usage.uncertain_microusd) == (4, 0)
        assert result.cost_microusd == usage.settled_microusd == 4 * (1000 + 50 * 5)
        assert (result.input_tokens, result.output_tokens) == (4000, 200)

        # Codex really ran the loop: each later request carries the gateway's observation.
        assert len(provider.bodies) == 4
        outputs = [
            item
            for item in provider.bodies[3]["input"]
            if item.get("type") == "function_call_output"
        ]
        assert len(outputs) == 3 and "untrusted_observation" in json.dumps(outputs[-1])
        for body in provider.bodies:
            assert [tool["name"] for tool in body["tools"]] == [codex.NAMESPACE]

        receipt = worker.receipt(job.id)
        assert receipt and receipt.requests == 4 and receipt.session_id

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
        verdict = await assertion_verifier(origin, admin, tmp_path, signer).verify(candidate)
        assert signer.valid(verdict)
        gated = Gate(signer, credit_basis="replay_assertion").publish(
            job.id, [candidate], [verdict]
        )
        assert len(gated.verified) == int(bool(defect))


async def test_a_provider_reply_calling_an_unoffered_tool_stops_the_attempt(tmp_path):
    shell = {
        "type": "function_call",
        "id": "fc_1",
        "call_id": "call_1",
        "name": "shell",
        "arguments": json.dumps({"command": ["cat", "/etc/passwd"]}),
        "status": "completed",
    }
    provider = ScriptedProvider([shell])
    with shop() as (origin, _admin, _):
        _store, job, ledger, account, worker, plane, _ = _run(tmp_path, origin, provider)
        completed = await plane.process_one()
        assert completed.state == State.FAILED
        assert worker.failure_code(job.id) == "cli_tool_denied"
        # The broker never delivered the call to Codex, so Codex made no second request.
        assert ledger.job_usage(account).requests == 1 and len(provider.bodies) == 1


async def test_an_attempt_that_runs_out_of_time_is_reaped(tmp_path):
    class Hanging(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            await asyncio.sleep(3600)
            raise AssertionError("unreachable")

    with shop() as (origin, _admin, _):
        _store, job, ledger, account, worker, plane, _ = _run(tmp_path, origin, None, timeout=8)
        worker._upstream = codex.Upstream(
            key="sk-test-not-a-real-key-000000",
            url="https://provider.invalid/v1/responses",
            transport=Hanging(),
        )
        completed = await asyncio.wait_for(plane.process_one(), 30)
        assert completed.state == State.TIMED_OUT
        # The engine's deadline starts before the worker's, so the engine cancels the worker
        # first; the job state above is the record of the timeout.
        assert await worker.status(job.id) == "cancelled"
        receipt = worker.receipt(job.id)
        assert receipt and receipt.exit_code is not None  # the sandboxed CLI was killed and reaped
        usage = ledger.job_usage(account)
        assert usage.requests == 1 and usage.uncertain_microusd > 0  # the hung request stays held
