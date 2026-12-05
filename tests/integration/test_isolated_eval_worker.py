"""The isolated evaluation worker, with its sandboxed process run inside this test.

Everything here is the real code except two parts that need Linux: bubblewrap, and Chromium's
own network namespace. The worker, broker, ledger, gateway, shop and detector entry point are
the real ones, and the provider is an httpx.MockTransport. The test records the exact launch
the worker asks for (arguments, mounts, config and projected code) and checks that none of it
carries the key or the key file's path. tests/integration/test_isolated_model_eval.py runs
the same worker under bubblewrap on Linux.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from benchmark.shop.controls import SHOP_CONTROLS
from benchmark.shop.detector import SECRETS
from benchmark.shop.manifest import Scenario
from src.browser.tools import gateway_factory
from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.engine import ControlPlane
from src.control_plane.isolated_team import _RUNTIME, IsolatedEvaluationWorker
from src.control_plane.models import JobRequest, State
from src.control_plane.store import Store
from src.control_plane.worker_diagnostic import Diagnostic, WorkerFailure
from src.evaluation.model_session import Isolated, JourneyRecord, model_shop
from src.evaluation.runner import Budget, WorkerAssignment
from src.harnesses import detector_entry
from src.harnesses.live_openai import LiveOpenAIModel
from src.harnesses.live_shop import TEST_PLANS
from tests.harnesses.test_live_model import CART, KEY, key_file
from tests.verification.test_verifier import shop

SCRIPTS = {
    "login": [
        ("activate", {"control": "open_login"}),
        ("activate", {"control": "enter_username"}),
        ("activate", {"control": "enter_password"}),
        ("activate", {"control": "submit_login"}),
        ("report", {"outcome": "passed", "evidence_action": 4}),
    ],
    "search": [
        ("activate", {"control": "search_mug"}),
        ("report", {"outcome": "passed", "evidence_action": 1}),
    ],
    "cart": CART,
}
RUN_CAP = 2_000_000
CONFIG_FIELDS = {
    "job",
    "run",
    "attempt",
    "token",
    "origin",
    "objective",
    "controls",
    "assertions",
    "turns",
    "actions",
    "seconds",
    "max_input_tokens",
    "max_output_tokens",
}
_BINDS = {"--ro-bind", "--bind", "--ro-bind-try", "--bind-try", "--dev-bind", "--dev-bind-try"}


def scripted(script, sent: list[dict], *, output_tokens=20) -> httpx.MockTransport:
    """The Responses endpoint, replaying scripted function calls."""

    def handle(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        sent.append({"authorization": request.headers["authorization"], "payload": payload})
        name, arguments = script[len(sent) - 1]
        return httpx.Response(
            200,
            headers={"x-request-id": f"req_{len(sent)}"},
            json={
                "model": payload["model"],
                "status": "completed",
                "output": [
                    {
                        "type": "function_call",
                        "id": f"fc_{len(sent)}",
                        "call_id": f"call_{len(sent)}",
                        "name": name,
                        "arguments": json.dumps(arguments),
                    }
                ],
                "usage": {"input_tokens": 900, "output_tokens": output_tokens},
            },
        )

    return httpx.MockTransport(handle)


@dataclass
class Launch:
    command: tuple[str, ...]
    mounts: dict[str, str]  # sandbox path -> host path
    config: str
    code: dict[str, bytes] = field(repr=False)


class InProcessWorker(IsolatedEvaluationWorker):
    """The real worker. Its detector runs in this process, and Chromium in the host network."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.launches: list[Launch] = []

    def _browser_factory(self, journey):
        return gateway_factory(
            scope=self.scope,
            artifacts=self.artifacts,
            secrets=SECRETS,
            controls=journey.shop_controls(),
        )

    async def _run_process(self, *command):
        mounts = {
            target: source
            for flag, source, target in zip(command, command[1:], command[2:], strict=False)
            if flag in _BINDS
        }
        code = Path(mounts["/app"])
        self.launches.append(
            Launch(
                command,
                mounts,
                Path(mounts["/config"]).read_text(),
                {str(p.relative_to(code)): p.read_bytes() for p in code.rglob("*") if p.is_file()},
            )
        )
        scratch = code.parent / "detector-tmp"
        scratch.mkdir()
        try:
            await detector_entry.run(Path(mounts["/config"]), Path(mounts["/broker"]), scratch)
        except Exception:
            raise WorkerFailure(Diagnostic.PROCESS_FAILED, 1) from None


def assert_no_key(launch: Launch, key: Path) -> None:
    secret = key.read_text().strip()
    readable = [" ".join(launch.command), launch.config]
    readable += [content.decode("utf-8", "replace") for content in launch.code.values()]
    for blob in readable:
        assert secret not in blob
        assert str(key) not in blob and key.parent.name not in blob
    for target, source in launch.mounts.items():
        assert not key.resolve().is_relative_to(Path(source).resolve()), (target, source)
    assert "--clearenv" in launch.command
    names = [launch.command[i + 1] for i, arg in enumerate(launch.command) if arg == "--setenv"]
    assert sorted(names) == ["HOME", "PYTHONDONTWRITEBYTECODE", "PYTHONPATH"]
    assert sorted(launch.code) == sorted(_RUNTIME)
    assert set(json.loads(launch.config)) == CONFIG_FIELDS


async def run_journey(tmp_path, site, journey, script, *, job_cap=250_000, output_tokens=20):
    sent: list[dict] = []
    store = Store(str(tmp_path / "queue.sqlite3"))
    ledger = BudgetLedger(str(tmp_path / "ledger.sqlite3"))
    key = key_file(private_directory(tmp_path))
    model = LiveOpenAIModel(key, transport=scripted(script, sent, output_tokens=output_tokens))
    job = store.create(
        JobRequest(target_url=site, authorized=True, journey=journey, timeout_seconds=120)
    )
    worker = InProcessWorker(
        store=store,
        ledger=ledger,
        origin=site,
        artifacts=tmp_path / "detector",
        model=model,
        job_cap=job_cap,
        run_cap=RUN_CAP,
    )
    plane = ControlPlane(store)
    plane.register(worker)
    done = await plane.process_one()
    assert done is not None and done.id == job.id
    usage = ledger.job_usage(Account("live-demo", job.id, f"live-{RUN_CAP}"))
    return done, worker, usage, sent, key


def private_directory(root: Path) -> Path:
    """A directory with a name that appears nowhere else, so a leak of its path is visible."""
    directory = root / f"keys-{uuid4().hex[:12]}"
    directory.mkdir()
    return directory


def trusted_trace(tmp_path: Path, job) -> list[dict]:
    path = tmp_path / "detector" / job.id / str(job.attempt) / "agent.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.mark.parametrize(
    ("journey", "defects", "outcome"),
    [
        ("login", (), "passed"),
        ("search", (), "passed"),
        ("cart", ("cart.total_ignores_quantity",), "bug_candidate"),
    ],
)
async def test_each_journey_completes_and_its_launch_carries_no_key(
    tmp_path, journey, defects, outcome
):
    with shop(*defects) as (site, _, _):
        done, worker, usage, sent, key = await run_journey(
            tmp_path, site, journey, SCRIPTS[journey]
        )
    assert done.state == State.COMPLETED, done
    assert done.result is not None and done.result.outcome == outcome
    assert done.result.detector_label == "AI model: OpenAI gpt-5.4-mini"
    assert done.result.expected == TEST_PLANS[journey]
    # The supervisor's broker sent the key in the header, the plan, and only these controls.
    assert {request["authorization"] for request in sent} == {f"Bearer {KEY}"}
    assert sent[0]["payload"]["input"][0] == {"role": "user", "content": TEST_PLANS[journey]}
    # Each call was reserved in the run's ledger and settled at the rate card.
    calls = len(SCRIPTS[journey])
    assert len(sent) == calls
    assert (usage.requests, usage.settled_microusd, usage.uncertain_microusd) == (
        calls,
        calls * 1000,
        0,
    )
    (launch,) = worker.launches
    assert worker.config == {}  # the old process worker's key_file config is gone
    assert_no_key(launch, key)
    config = json.loads(launch.config)
    assert config["objective"] == TEST_PLANS[journey]
    assert config["controls"] == list(SHOP_CONTROLS[journey])
    assert (config["turns"], config["actions"], config["seconds"]) == (16, 14, 120)


async def test_a_reply_with_more_output_tokens_than_the_cart_adapter_allows_reaches_the_worker(
    tmp_path,
):
    # The Responses model reasons, and reasoning counts as output: up to 2,048 tokens a call.
    # The sandboxed side must accept what the trusted broker accepted.
    with shop() as (site, _, _):
        done, _, usage, sent, _ = await run_journey(
            tmp_path, site, "search", SCRIPTS["search"], output_tokens=1_500
        )
    assert done.state == State.COMPLETED, done
    assert len(sent) == 2
    assert usage.settled_microusd == 2 * (900 + 1_500 * 5)


async def test_a_spent_share_fails_before_sending_and_leaves_the_brokers_reason(tmp_path):
    with shop() as (site, _, _):
        done, worker, usage, sent, _ = await run_journey(
            tmp_path, site, "login", SCRIPTS["login"], job_cap=42_000
        )
    assert done.state == State.FAILED
    assert sent == [] and usage.requests == 0
    assert trusted_trace(tmp_path, done)[-1] == {"event": "failed", "code": "cost_budget_exhausted"}


async def test_a_report_the_worker_refuses_leaves_the_brokers_diagnosis(tmp_path):
    script = [("observe", {}), ("report", {"outcome": "passed", "evidence_action": 1})]
    with shop() as (site, _, _):
        done, _, usage, sent, _ = await run_journey(tmp_path, site, "search", script)
    assert done.state == State.FAILED
    assert len(sent) == 2 and usage.settled_microusd == 2000
    assert trusted_trace(tmp_path, done)[-1] == {
        "event": "failed",
        "code": "invalid_report_evidence",
    }


async def test_a_job_outside_the_workers_scope_is_refused_before_any_launch(tmp_path):
    with shop() as (site, _, _), shop() as (other, _, _):
        sent: list[dict] = []
        store = Store(str(tmp_path / "queue.sqlite3"))
        worker = InProcessWorker(
            store=store,
            ledger=BudgetLedger(str(tmp_path / "ledger.sqlite3")),
            origin=site,
            artifacts=tmp_path / "detector",
            model=LiveOpenAIModel(key_file(tmp_path), transport=scripted([], sent)),
            job_cap=250_000,
            run_cap=RUN_CAP,
        )
        store.create(JobRequest(target_url=other, authorized=True, journey="cart"))
        plane = ControlPlane(store)
        plane.register(worker)
        done = await plane.process_one()
    assert done is not None and done.state == State.FAILED
    assert worker.launches == [] and sent == []


async def test_model_shop_runs_an_isolated_worker_on_the_workers_own_store(tmp_path):
    sent: list[dict] = []
    model = LiveOpenAIModel(key_file(tmp_path), transport=scripted(CART, sent))
    built: list[InProcessWorker] = []

    def build(store, origin, artifacts, ledger, job_cap, run_cap):
        worker = InProcessWorker(
            store=store,
            ledger=BudgetLedger(ledger),
            origin=origin,
            artifacts=artifacts,
            model=model,
            job_cap=job_cap,
            run_cap=run_cap,
        )
        built.append(worker)
        return worker

    log: list[JourneyRecord] = []
    prepare = model_shop(
        tmp_path / "scratch",
        ledger=tmp_path / "ledger.sqlite3",
        run_cap_microusd=RUN_CAP,
        worker=Isolated(build),
        log=log,
    )
    seeded = Scenario(id="seeded", defects=("cart.total_ignores_quantity",))
    task = WorkerAssignment("t1", 0, 7, ("cart",), Budget(500, 10**6, 10**5, 250_000, 120), None)
    async with prepare(seeded) as execute:
        receipt = await execute(task)
    assert receipt.outcome == "completed" and receipt.objectives == ("cart",)
    (report,) = receipt.reports
    assert [item["oracle_id"] for item in report["verified"]] == ["cart.total_reflects_quantity"]
    assert (receipt.cost_microusd, receipt.uncertain_microusd) == (4_000, 0)
    (record,) = log
    assert (record.state, record.failure, record.requests) == ("COMPLETED", None, 4)
    (worker,) = built
    assert worker.name == "isolated-ai-model" and len(worker.launches) == 1
