"""Exercise the separate synthetic credential process from the isolated Cart supervisor."""

import asyncio
import json
import os
import shutil
import ssl
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from scripts.offline_broker_boundary import _make_certificate
from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.engine import ControlPlane
from src.control_plane.escalation import Escalations
from src.control_plane.isolated_team import BrokeredCartWorker, detector_sandbox_available
from src.control_plane.model_run import ModelRunApproval, ModelRunPolicy
from src.control_plane.models import JobRequest, State
from src.control_plane.provider_relay import PROXYD, fixture_relay_command
from src.control_plane.store import Store
from src.harnesses.brokered_openai_model import BrokeredOpenAIModel
from src.harnesses.budgeted_model import BrokerReceiptPolicy
from src.verification.gate import Gate
from src.verification.service import ReportStore, VerificationService
from src.verification.verifier import VerdictSigner
from tests.verification.test_replay_assertion import assertion_verifier
from tests.verification.test_verifier import shop

_KEY = b"synthetic-broker-supervisor-receipt-key"
_CREDENTIAL = b"qa-synthetic-broker-cart-provider-marker"
_PROJECT = "project-fixture"
_ACTIONS = (
    ("activate", {"control": "find_ceramic_mug"}),
    ("activate", {"control": "add_ceramic_mug"}),
    ("activate", {"control": "set_mug_quantity_two"}),
    (
        "report_assertion",
        {
            "evidence_action": 3,
            "property": "cart.line_quantity_total",
            "item": "Ceramic Mug",
            "quantity": 2,
        },
    ),
)


@asynccontextmanager
async def _relay_to_fixture(path, provider, tls):
    async with await asyncio.start_server(provider, host="127.0.0.1", port=0, ssl=tls) as server:
        relay = await asyncio.create_subprocess_exec(
            "/usr/bin/systemd-socket-activate",
            "--listen",
            str(path),
            *fixture_relay_command(server.sockets[0].getsockname()[1]),
            env={},
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            async with asyncio.timeout(5):
                while not path.exists():
                    if relay.returncode is not None:
                        pytest.fail("fixture relay exited early")
                    await asyncio.sleep(0.02)
            yield
        finally:
            if relay.returncode is None:
                relay.terminate()
                await asyncio.wait_for(relay.wait(), timeout=5)


@pytest.mark.parametrize("scenario", ["seeded", "clean", "missing_usage", "invalid_action"])
async def test_separate_broker_cart_transport(tmp_path, scenario):
    if not (shutil.which("systemd-socket-activate") and Path(PROXYD).exists()):
        pytest.skip("fixture relay unavailable")
    if not detector_sandbox_available():
        pytest.skip("host refused required detector namespaces")
    db = str(tmp_path / "queue.sqlite3")
    store = Store(db)
    ledger = BudgetLedger(db)
    artifacts = tmp_path / "detector"
    model_type = BrokeredOpenAIModel
    hold = model_type.pricing.reservation
    calls = []
    fixture_errors = []

    async def provider(reader, writer):
        try:
            head = (await reader.readuntil(b"\r\n\r\n")).decode("ascii").split("\r\n")
            assert head[0] == "POST /v1/chat/completions HTTP/1.1"
            fields = (line.split(": ", 1) for line in head[1:] if line)
            headers = {name.lower(): value for name, value in fields}
            assert headers["authorization"] == "Bearer " + _CREDENTIAL.decode()
            body = await reader.readexactly(int(headers["content-length"]))
            assert _CREDENTIAL not in body and _KEY not in body
            payload = json.loads(body)
            reservation = headers["x-client-request-id"]
            with store.connect() as conn:
                row = conn.execute(
                    "SELECT state,send_fenced_at FROM budget_reservations WHERE id=?",
                    (reservation,),
                ).fetchone()
            assert row["state"] == "uncertain" and row["send_fenced_at"] is not None
            name, arguments = _ACTIONS[len(calls)]
            calls.append(reservation)
            assert payload["store"] is False and payload["model"] == model_type.rate_card.model
            assert name in {tool["function"]["name"] for tool in payload["tools"]}
            response = {
                "model": model_type.rate_card.model,
                "usage": {"prompt_tokens": 6, "completion_tokens": 1},
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "tool_calls": [
                                {
                                    "type": "function",
                                    "function": {
                                        "name": name,
                                        "arguments": json.dumps(arguments),
                                    },
                                }
                            ]
                        },
                    }
                ],
            }
            if scenario == "missing_usage":
                response.pop("usage")
            if scenario == "invalid_action":
                response.pop("choices")
            raw = json.dumps(response).encode()
            writer.write(
                b"HTTP/1.1 200 OK\r\n"
                + f"Content-Length: {len(raw)}\r\nx-request-id: req_{reservation}\r\n".encode()
                + b"Connection: close\r\n\r\n"
                + raw
            )
            await writer.drain()
        except Exception as error:
            fixture_errors.append(error)
        finally:
            writer.close()
            await writer.wait_closed()

    defects = ["cart.total_ignores_quantity"] if scenario == "seeded" else []
    with TemporaryDirectory(prefix="qa-rpc-") as temp, shop(*defects) as (site, admin, _):
        scratch = Path(temp)
        cert, key = _make_certificate(scratch, "fixture", "broker-fixture.invalid")
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        trusted_socket = scratch / "b"
        relay_socket = scratch / "r"
        for file, material in ((scratch / "key", _KEY), (scratch / "token", _CREDENTIAL)):
            file.write_bytes(material)
            file.chmod(0o600)
        async with _relay_to_fixture(relay_socket, provider, tls):
            job = store.create(
                JobRequest(target_url=site, authorized=True, journey="cart", timeout_seconds=55)
            )
            account = Account("fixture", job.id, "cart-first")
            ledger.configure(account, job_cap=hold * 4, run_cap=hold * 4)
            approvals = Escalations(db, require_live_attempt=True)
            policy = ModelRunPolicy(max_requests=4, timeout_seconds=15, cap_microusd=hold * 4)

            def approval(attempt):
                scope = policy.scope(
                    account,
                    attempt,
                    model_type.rate_card,
                    model_type.pricing.max_input_tokens,
                    model_type.pricing.max_output_tokens,
                )
                grant = approvals.request(scope, ttl_seconds=55)
                approvals.decide(
                    grant, tenant=account.tenant, actor="synthetic-operator", decision="approved"
                )
                return ModelRunApproval(grant, policy)

            process = await asyncio.create_subprocess_exec(
                "/usr/bin/systemd-socket-activate",
                "--listen",
                str(trusted_socket),
                sys.executable,
                "-m",
                "src.harnesses.credential_broker",
                "--systemd-socket",
                "--key",
                str(scratch / "key"),
                "--credential",
                str(scratch / "token"),
                "--relay",
                str(relay_socket),
                "--ca",
                str(cert),
                "--supervisor-uid",
                str(os.getuid()),
                "--tenant",
                account.tenant,
                "--job",
                account.job,
                "--run",
                account.run,
                "--project",
                _PROJECT,
                env={"PATH": "/usr/bin:/bin"},
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                async with asyncio.timeout(5):
                    while not trusted_socket.exists():
                        if process.returncode is not None:
                            pytest.fail("fixture broker exited early")
                        await asyncio.sleep(0.02)
                plane = ControlPlane(store)
                plane.register(
                    BrokeredCartWorker(
                        store=store,
                        ledger=ledger,
                        account=account,
                        origin=site,
                        artifacts=artifacts,
                        model=model_type(
                            trusted_socket, os.getuid(), BrokerReceiptPolicy(_PROJECT, _KEY)
                        ),
                        approval_for=approval,
                    )
                )
                completed = await plane.process_one()
                assert not fixture_errors, fixture_errors
                if scenario == "missing_usage":
                    assert completed.state == State.FAILED
                    assert len(calls) == 1 and ledger.state(calls[0]) == "uncertain"
                    assert ledger.totals(account) == (hold, hold)
                    return
                if scenario == "invalid_action":
                    assert completed.state == State.FAILED
                    assert len(calls) == 1 and ledger.state(calls[0]) == "settled"
                    assert ledger.totals(account) == (11, 11)
                    return
                assert completed.state == State.COMPLETED, completed
                assert ledger.totals(account) == (44, 44)
                assert len(calls) == 4 and all(ledger.state(key) == "settled" for key in calls)
                signer = VerdictSigner.generate()
                reports = ReportStore(db)
                verifier = VerificationService(
                    reports=reports,
                    verifier=assertion_verifier(site, admin, tmp_path, signer),
                    gate=Gate(signer, credit_basis="replay_assertion"),
                    artifacts=artifacts,
                )
                assert await verifier.run_once() == 1
                report = reports.get(job.id, 1)
                assert [item["oracle_id"] for item in report["verified"]] == (
                    ["cart.total_reflects_quantity"] if scenario == "seeded" else []
                )
                for root in (artifacts, tmp_path / "verifier"):
                    for path in root.rglob("*"):
                        if path.is_file():
                            data = path.read_bytes()
                            assert _CREDENTIAL not in data and _KEY not in data
            finally:
                if process.returncode is None:
                    process.terminate()
                    await asyncio.wait_for(process.wait(), timeout=5)
