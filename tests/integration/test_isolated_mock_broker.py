"""Run the production-shaped, mock-only launch from the actual control plane."""

import json
import shutil
import sys

import httpx
import pytest

from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.engine import ControlPlane
from src.control_plane.escalation import Escalations
from src.control_plane.isolated_team import IsolatedCartWorker, detector_sandbox_available
from src.control_plane.model_run import ModelRunApproval, ModelRunPolicy
from src.control_plane.models import JobRequest, State
from src.control_plane.store import Store
from src.harnesses.openai_model import OpenAIModel
from src.verification.gate import Gate
from src.verification.service import ReportStore, VerificationService
from src.verification.verifier import VerdictSigner
from tests.verification.test_replay_assertion import assertion_verifier
from tests.verification.test_verifier import shop

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or not shutil.which("bwrap"), reason="bubblewrap unavailable"
)


@pytest.fixture
def namespace():
    if not detector_sandbox_available():
        pytest.skip("host refused required detector namespaces")


@pytest.mark.parametrize(
    "defect", ["cart.total_ignores_quantity", "cart.discount_applied_twice", None]
)
async def test_isolated_control_plane_launch_publishes_cart_assertion(
    namespace, tmp_path, monkeypatch, defect
):
    secret = "synthetic-isolated-key"
    monkeypatch.setenv("OPENAI_API_KEY", secret)
    db = str(tmp_path / "queue.sqlite3")
    store = Store(db)
    ledger = BudgetLedger(db)
    artifacts = tmp_path / "detector"
    hold = OpenAIModel.pricing.reservation
    turns = []
    script = [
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
    ]

    def transport(request):
        payload = json.loads(request.content)
        assert request.headers["authorization"] == f"Bearer {secret}"
        assert secret not in str(payload)
        with store.connect() as conn:
            holds = conn.execute(
                "SELECT attempt_number, state FROM budget_reservations WHERE job=?",
                (account.job,),
            ).fetchall()
        assert sum(tuple(row) == (1, "uncertain") for row in holds) == 1
        name, arguments = script[len(turns)]
        assert name in [tool["function"]["name"] for tool in payload["tools"]]
        turns.append(name)
        return httpx.Response(
            200,
            headers={"x-request-id": "req_" + request.headers["x-client-request-id"]},
            json={
                "model": OpenAIModel.rate_card.model,
                "usage": {"prompt_tokens": 6, "completion_tokens": 1},
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "tool_calls": [
                                {
                                    "type": "function",
                                    "function": {"name": name, "arguments": json.dumps(arguments)},
                                }
                            ]
                        },
                    }
                ],
            },
        )

    with shop(*([defect] if defect else [])) as (site, admin, _):
        job = store.create(
            JobRequest(target_url=site, authorized=True, journey="cart", timeout_seconds=55)
        )
        account = Account("mock", job.id, "cart-test")
        ledger.configure(account, job_cap=4 * hold, run_cap=4 * hold)
        approvals = Escalations(db, require_live_attempt=True)
        policy = ModelRunPolicy(max_requests=4, timeout_seconds=15, cap_microusd=4 * hold)

        def grant(attempt):
            pricing = OpenAIModel.pricing
            scope = policy.scope(
                account,
                attempt,
                OpenAIModel.rate_card,
                pricing.max_input_tokens,
                pricing.max_output_tokens,
            )
            key = approvals.request(scope, ttl_seconds=55)
            approvals.decide(
                key, tenant=account.tenant, actor="synthetic-operator", decision="approved"
            )
            return ModelRunApproval(key, policy)

        plane = ControlPlane(store)
        plane.register(
            IsolatedCartWorker(
                store=store,
                ledger=ledger,
                account=account,
                origin=site,
                artifacts=artifacts,
                transport=httpx.MockTransport(transport),
                credential=secret,
                approval_for=grant,
            )
        )
        completed = await plane.process_one()
        assert completed.state == State.COMPLETED, completed
        assert completed.result.cost_microusd == 44
        assert ledger.totals(account) == (44, 44)
        assert len(turns) == 4
        signer = VerdictSigner.generate()
        reports = ReportStore(db)
        service = VerificationService(
            reports=reports,
            verifier=assertion_verifier(site, admin, tmp_path, signer),
            gate=Gate(signer, credit_basis="replay_assertion"),
            artifacts=artifacts,
        )
        assert await service.run_once() == 1
        report = reports.get(job.id, 1)
        assert report["credit_basis"] == "replay_assertion"
        if defect == "cart.total_ignores_quantity":
            (finding,) = report["verified"]
            assert finding["oracle_id"] == "cart.total_reflects_quantity"
            assert finding["detector_evidence"] and finding["verifier_evidence"]
        else:
            assert report["verified"] == []
            assert [item["reason"] for item in report["unresolved"]] == ["not_reproduced"]
        assert secret not in json.dumps(report)
        assert all(
            secret.encode() not in file.read_bytes()
            for root in (artifacts, tmp_path / "verifier")
            for file in root.rglob("*")
            if file.is_file()
        )


async def test_gateway_chromium_has_its_own_network_namespace(namespace, tmp_path, monkeypatch):
    from pathlib import Path

    from src.browser.gateway import ActionRequest, Gateway, Scope
    from tests.browser.test_gateway import hits_app, site
    from tests.conftest import benchmark_server

    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-browser-canary")
    outside_app, outside_hits = hits_app()
    with benchmark_server(app=outside_app) as outside:
        app, hits, _ = site(outside)
        with benchmark_server(app=app) as origin:
            async with Gateway(
                Scope(origin=origin),
                job_id="a" * 32,
                attempt=1,
                artifacts=tmp_path,
                isolate_network=True,
            ) as gateway:
                allowed = await gateway.perform(ActionRequest(kind="navigate", path="/"))
                blocked = await gateway.perform(
                    ActionRequest(kind="navigate", path="/__bench/reset")
                )
                assert allowed.outcome == "ok" and blocked.outcome == "blocked"
                assert gateway._browser is not None
                session = await gateway._browser.new_browser_cdp_session()
                process_info = await session.send("SystemInfo.getProcessInfo")
                (pid,) = [
                    info["id"] for info in process_info["processInfo"] if info["type"] == "browser"
                ]
                assert (
                    Path(f"/proc/{pid}/ns/net").stat().st_ino
                    != Path("/proc/self/ns/net").stat().st_ino
                )
                environment = Path(f"/proc/{pid}/environ").read_bytes()
                assert b"synthetic-browser-canary" not in environment
                (home,) = [
                    entry[5:] for entry in environment.split(b"\0") if entry.startswith(b"HOME=")
                ]
                browser_home = Path(home.decode())
                assert browser_home.is_dir()
            assert not browser_home.exists()
        assert hits["home"] == 1 and hits["reset"] == 0 and outside_hits == {}


async def test_detector_cannot_reach_host_files_or_host_listener_canaries(namespace, tmp_path):
    import asyncio
    from pathlib import Path

    from src.control_plane.isolated_team import detector_python, detector_sandbox_command

    protected = [
        tmp_path / "hidden-oracle",
        tmp_path / "verifier-key",
        tmp_path / "verifier-report",
        tmp_path / "other-job",
    ]
    for file in protected:
        file.write_text("synthetic-private-canary")
    hits = []

    async def canary(reader, writer):
        hits.append(writer.get_extra_info("sockname")[1])
        writer.close()
        await writer.wait_closed()

    servers = [await asyncio.start_server(canary, "127.0.0.1", 0) for _ in range(3)]
    try:
        ports = [server.sockets[0].getsockname()[1] for server in servers]
        detector = """
import os, resource, socket, sys
from pathlib import Path
assert resource.getrlimit(resource.RLIMIT_CORE) == (0, 0)
assert resource.getrlimit(resource.RLIMIT_NOFILE) == (64, 64)
assert 'OPENAI_API_KEY' not in os.environ
assert os.readlink('/proc/self/ns/net') != sys.argv[1]
for path in sys.argv[5:]:
    assert not Path(path).exists()
    assert not Path("/tmp/../../" + path.lstrip("/")).exists()
    link = Path('/tmp/alias')
    link.symlink_to(path)
    try:
        link.read_bytes()
    except FileNotFoundError:
        pass
    else:
        raise AssertionError('unexpected synthetic file access')
    link.unlink()
try:
    Path(sys.argv[7]).write_text('tampered')
except FileNotFoundError:
    pass
else:
    raise AssertionError('unexpected verifier report access')
for port in sys.argv[2:5]:
    try:
        with socket.create_connection(('127.0.0.1', int(port)), timeout=0.5):
            raise AssertionError('unexpected host listener access')
    except OSError:
        pass
"""
        proc = await asyncio.create_subprocess_exec(
            *detector_sandbox_command(),
            detector_python(),
            "-SP",
            "-c",
            detector,
            str(Path("/proc/self/ns/net").readlink()),
            *map(str, ports),
            *map(str, protected),
            env={"OPENAI_API_KEY": "synthetic-provider-canary"},
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=8)
        assert proc.returncode == 0, stderr.decode()
        assert hits == []
        assert all(file.read_text() == "synthetic-private-canary" for file in protected)
        for port in ports:  # positive control for all three independently bound listeners
            _, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.close()
            await writer.wait_closed()
        assert sorted(hits) == sorted(ports)
    finally:
        for server in servers:
            server.close()
            await server.wait_closed()


@pytest.mark.parametrize("mode", ["cancel", "deadline", "supervisor_crash"])
async def test_process_worker_reaps_namespaced_descendants(namespace, tmp_path, mode):
    import asyncio

    from src.control_plane.isolated_team import detector_python, detector_sandbox_command
    from src.control_plane.process_worker import ProcessWorker

    ready = asyncio.get_running_loop().create_future()

    async def accepted(reader, writer):
        ready.set_result((reader, writer))

    probe_path = tmp_path / "tree"
    worker = ProcessWorker("probe", factory="unused:unused", config={}, artifacts=tmp_path)
    source = """
import os, socket, time
if os.fork() == 0:
    os.setsid()
    sock = socket.socket(socket.AF_UNIX)
    sock.connect('/tree')
    sock.sendall(b'ready')
time.sleep(30)
"""
    async with await asyncio.start_unix_server(accepted, path=probe_path):
        command = (
            *detector_sandbox_command(),
            "--ro-bind",
            str(probe_path),
            "/tree",
            detector_python(),
            "-SP",
            "-c",
            source,
        )
        parent = None
        task = None
        writer = None
        try:
            if mode == "supervisor_crash":
                parent = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-c",
                    "import subprocess,sys; subprocess.check_call(sys.argv[1:])",
                    *command,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
            else:
                task = asyncio.create_task(worker._run_process(*command))
            reader, writer = await asyncio.wait_for(ready, timeout=5)
            assert await reader.readexactly(5) == b"ready"
            if parent is not None:
                parent.kill()
                await parent.wait()
            elif mode == "cancel":
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                with pytest.raises(TimeoutError):
                    await asyncio.wait_for(task, timeout=0.05)
            assert await asyncio.wait_for(reader.read(), timeout=3) == b""
        finally:
            if writer is not None:
                writer.close()
                await writer.wait_closed()
            if task is not None and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            if parent is not None and parent.returncode is None:
                parent.kill()
                await parent.wait()


@pytest.mark.parametrize("variant", ["prefetch", "prerender", "audio-worklet"])
async def test_namespaced_browser_unrouted_fixtures_have_zero_endpoint_hits(
    namespace, tmp_path, variant
):
    from src.browser.gateway import ActionRequest, Gateway, Scope
    from tests.browser.test_gateway import hits_app, site
    from tests.conftest import benchmark_server

    outside_app, outside_hits = hits_app()
    with benchmark_server(app=outside_app) as outside:
        app, hits, _ = site(outside)
        with benchmark_server(app=app) as origin:
            async with Gateway(
                Scope(origin=origin),
                job_id="b" * 32,
                attempt=1,
                artifacts=tmp_path,
                isolate_network=True,
            ) as gateway:
                result = await gateway.perform(
                    ActionRequest(kind="navigate", path=f"/unrouted/{variant}")
                )
                assert result.outcome == "ok"
                assert gateway._page is not None
                await gateway._page.wait_for_load_state("networkidle")
    assert hits[f"bench-{variant}"] == 0
    assert not outside_hits
