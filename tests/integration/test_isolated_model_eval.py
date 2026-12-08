"""The AI-model evaluation on the isolated path, under bubblewrap on Linux.

Each journey's detector runs in the sandbox from src.control_plane.isolated_team. Only this
test process, the supervisor, reads the key file. The provider is an httpx.MockTransport, so
nothing leaves the host and nothing is paid. Where bubblewrap or unprivileged namespaces are
missing these tests skip, and a skip proves nothing about containment on that host.
"""

import asyncio
import json
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from benchmark.shop.manifest import Scenario
from scripts import run_model_eval
from src.control_plane.budget import BudgetLedger
from src.control_plane.engine import ControlPlane
from src.control_plane.isolated_team import IsolatedEvaluationWorker, detector_sandbox_available
from src.control_plane.models import JobRequest, State
from src.control_plane.store import Store
from src.evaluation.model_session import JourneyRecord, isolated_worker, model_shop
from src.evaluation.runner import Budget, WorkerAssignment
from src.harnesses.live_openai import LiveOpenAIModel
from tests.evaluation.test_run_model_eval import SEEDED as SEEDED_DEFECT
from tests.evaluation.test_run_model_eval import _manifest
from tests.harnesses.test_live_model import KEY, key_file
from tests.integration.test_isolated_eval_worker import (
    CONFIG_FIELDS,
    SCRIPTS,
    private_directory,
    scripted,
)
from tests.verification.test_verifier import shop

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or not shutil.which("bwrap"),
    reason="bubblewrap unavailable: the isolated detector runs on Linux only "
    "(scripts/codex_host.sh test runs these)",
)

SEEDED = Scenario(id="seeded", defects=(SEEDED_DEFECT,))
CLEAN = Scenario(id="clean", defects=())
RUN_CAP = 2_000_000


@pytest.fixture
def namespace():
    if not detector_sandbox_available():
        pytest.skip("host refused required detector namespaces")


def _task(journey, cost):
    return WorkerAssignment("t1", 0, 7, (journey,), Budget(500, 10**6, 10**5, cost, 120), None)


async def _run(tmp_path, journey, scenario, script, cost=250_000):
    sent: list[dict] = []
    model = LiveOpenAIModel(key_file(private_directory(tmp_path)), transport=scripted(script, sent))
    log: list[JourneyRecord] = []
    prepare = model_shop(
        tmp_path / "scratch",
        ledger=tmp_path / "ledger.sqlite3",
        run_cap_microusd=RUN_CAP,
        worker=isolated_worker(model),
        log=log,
    )
    async with prepare(scenario) as execute:
        receipt = await execute(_task(journey, cost))
    return receipt, log, sent


@pytest.mark.parametrize(
    ("journey", "scenario", "verified"),
    [
        ("login", CLEAN, ()),
        ("search", CLEAN, ()),
        ("cart", SEEDED, ("cart.total_reflects_quantity",)),
    ],
)
async def test_each_journey_runs_sandboxed_and_its_finding_is_verified(
    namespace, tmp_path, journey, scenario, verified
):
    receipt, log, sent = await _run(tmp_path, journey, scenario, SCRIPTS[journey])
    assert receipt.outcome == "completed" and receipt.objectives == (journey,)
    (record,) = log
    assert (record.state, record.failure, record.verified) == ("COMPLETED", None, verified)
    assert record.requests == len(SCRIPTS[journey]) == len(sent)
    assert {request["authorization"] for request in sent} == {f"Bearer {KEY}"}
    assert (receipt.cost_microusd, receipt.uncertain_microusd) == (1000 * len(sent), 0)
    assert receipt.actions > 0


async def test_a_spent_share_is_refused_in_the_sandbox_before_any_request(namespace, tmp_path):
    receipt, log, sent = await _run(tmp_path, "cart", CLEAN, SCRIPTS["cart"], cost=42_000)
    assert receipt.outcome == "behavioral_failure"
    (record,) = log
    assert (record.state, record.failure, record.requests) == (
        "FAILED",
        "cost_budget_exhausted",
        0,
    )
    assert sent == []


# The probe runs in the worker's own sandbox launch, with the same mounts, config and broker
# socket, and prints what it can see: its environment, arguments, mounts and every file under
# the capability mounts and its private /tmp.
PROBE = r"""
import json, os
from pathlib import Path

def files(root):
    found = {}
    for path in sorted(Path(root).rglob("*"))[:5000]:
        try:
            if path.is_file() and not path.is_symlink():
                with path.open("rb") as handle:
                    found[str(path)] = handle.read(65536).decode("utf-8", "replace")
        except OSError:
            pass
    return found

print(json.dumps({
    "environ": Path("/proc/self/environ").read_bytes().decode("utf-8", "replace").split("\0"),
    "cmdline": Path("/proc/self/cmdline").read_bytes().decode("utf-8", "replace").split("\0"),
    "mounts": Path("/proc/self/mountinfo").read_text().splitlines(),
    "config": Path("/config").read_text(),
    "files": {**files("/app"), **files("/tmp")},
    "root": sorted(os.listdir("/")),
}))
"""


@dataclass
class Probe:
    returncode: int
    stdout: bytes
    stderr: bytes


class ProbedWorker(IsolatedEvaluationWorker):
    """The real worker. Before its detector runs, the same sandbox launch runs PROBE."""

    def __init__(self, *, key: Path, **kwargs):
        super().__init__(**kwargs)
        self.key = key
        self.commands: list[tuple[str, ...]] = []
        self.probes: list[Probe] = []

    async def _run_process(self, *command):
        self.commands.append(command)
        entry = command.index("-m")
        # The supervisor's environment holds the key and its path, as an operator's shell
        # might. Only the sandbox's own --clearenv stands between them and the detector.
        environment = {
            **os.environ,
            "OPENAI_API_KEY": self.key.read_text().strip(),
            "QA_KEY_FILE": str(self.key),
        }
        probe = await asyncio.create_subprocess_exec(
            *command[:entry],
            "-c",
            PROBE,
            env=environment,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(probe.communicate(), timeout=30)
        assert probe.returncode is not None
        self.probes.append(Probe(probe.returncode, stdout, stderr))
        await super()._run_process(*command)


async def test_the_sandboxed_detector_sees_no_key_in_its_environment_arguments_files_or_config(
    namespace, tmp_path
):
    key = key_file(private_directory(tmp_path))
    secret = key.read_text().strip()
    sent: list[dict] = []
    with shop(SEEDED_DEFECT) as (site, _, _):
        store = Store(str(tmp_path / "queue.sqlite3"))
        store.create(
            JobRequest(target_url=site, authorized=True, journey="cart", timeout_seconds=120)
        )
        worker = ProbedWorker(
            key=key,
            store=store,
            ledger=BudgetLedger(str(tmp_path / "ledger.sqlite3")),
            origin=site,
            artifacts=tmp_path / "detector",
            model=LiveOpenAIModel(key, transport=scripted(SCRIPTS["cart"], sent)),
            job_cap=250_000,
            run_cap=RUN_CAP,
        )
        plane = ControlPlane(store)
        plane.register(worker)
        done = await plane.process_one()

    # The real detector then ran the journey in that sandbox, and the key reached the
    # provider only from the supervisor.
    assert done is not None and done.state == State.COMPLETED, done
    assert {request["authorization"] for request in sent} == {f"Bearer {KEY}"}

    (probe,) = worker.probes
    assert probe.returncode == 0, probe.stderr.decode()
    view = json.loads(probe.stdout)
    seen = json.dumps(view)
    # Not the key, not its file's path, not even its directory's name: in the environment,
    # the arguments, the mount table, the config or any file the detector can read.
    assert secret not in seen
    assert str(key) not in seen and key.parent.name not in seen
    environment = dict(entry.split("=", 1) for entry in view["environ"] if entry)
    # bubblewrap itself sets PWD to the sandbox's working directory; nothing else is passed.
    assert environment.keys() - {"PWD"} == {"HOME", "PYTHONDONTWRITEBYTECODE", "PYTHONPATH"}
    assert not environment.get("PWD", "/").startswith(str(tmp_path))
    assert set(json.loads(view["config"])) == CONFIG_FIELDS
    assert all(not path.startswith("/tmp/") for path in view["files"])  # a fresh, empty /tmp
    # The filesystem is a fresh tmpfs root with only the runtime and capability mounts.
    points = {}
    for line in view["mounts"]:
        left, right = line.split(" - ", 1)
        points[left.split()[4]] = right.split()[0]
    assert points["/"] == "tmpfs"
    allowed = ("/proc", "/dev", "/tmp", "/runtime", "/usr/lib", "/packages")
    assert all(
        point in ("/", "/app", "/config", "/broker") or point.startswith(allowed)
        for point in points
    ), points
    (command,) = worker.commands
    for flag, source, _ in zip(command, command[1:], command[2:], strict=False):
        if flag.startswith(("--ro-bind", "--bind", "--dev-bind")):
            assert not key.resolve().is_relative_to(Path(source).resolve()), source


def test_the_isolated_dry_run_scores_both_arms_like_the_in_process_one(namespace, tmp_path, capsys):
    # The in-process dry run's public pair and assertions
    # (tests/evaluation/test_run_model_eval.py), on the isolated path.
    out = tmp_path / "out"
    code = run_model_eval.main(
        [
            str(_manifest(tmp_path)),
            str(out),
            "--dry-run",
            "--isolated",
            "--seed",
            "5",
            "--repetitions",
            "1",
        ]
    )
    printed, _ = capsys.readouterr()
    assert code == 0
    summary = json.loads(printed)
    assert summary["isolated"] is True
    assert set(summary["arms"]) == {"agents-1", "agents-3"}
    for arm in summary["arms"].values():
        assert (arm["attempted_trials"], arm["reliable_trials"]) == (2, 2), arm["journey_failures"]
        assert (arm["detected"], arm["eligible"]) == (1, 1)
        assert arm["clean_with_verified_false_positive"] == 0
        # The mock reports a cart bug on both shops: one true, one a false alarm the gate drops.
        assert arm["seeded_journeys"] == {"journeys": 1, "with_candidate": 1}
        assert arm["unseeded_journeys"] == {"journeys": 5, "with_candidate": 1}
        assert arm["per_defect"] == {SEEDED_DEFECT: {"detected": 1, "trials": 1}}
        assert arm["journey_failures"] == {}
        assert arm["cost_microusd"] > 0
    assert summary["paired_seeded"] == {
        "both": 1,
        "only_agents_1": 0,
        "only_agents_3": 0,
        "neither": 0,
    }
    # Scenario identities stay in trusted memory; claims go only to the private output.
    assert "public-clean" not in printed and "public-cart" not in printed
    (claims,) = out.glob("*/claims.json")
    assert json.loads(claims.read_text())


def test_the_isolated_dry_run_credits_replayed_assertions(namespace, tmp_path, capsys):
    # The sandboxed detector is offered each journey's properties through its config and
    # commits its Cart finding to one; the verifier replays that assertion.
    out = tmp_path / "out"
    code = run_model_eval.main(
        [
            str(_manifest(tmp_path)),
            str(out),
            "--dry-run",
            "--isolated",
            "--credit-basis",
            "replay_assertion",
            "--seed",
            "5",
        ]
    )
    printed, _ = capsys.readouterr()
    assert code == 0
    summary = json.loads(printed)
    assert (summary["isolated"], summary["credit_basis"]) == (True, "replay_assertion")
    assert summary["halted"] is None
    for arm in summary["arms"].values():
        assert (arm["attempted_trials"], arm["reliable_trials"]) == (2, 2), arm["journey_failures"]
        assert (arm["detected"], arm["eligible"]) == (1, 1)
        assert arm["clean_with_verified_false_positive"] == 0
        assert arm["journey_failures"] == {}


async def test_a_sandboxed_cart_assertion_is_replayed_and_verified(namespace, tmp_path):
    script = [
        *SCRIPTS["cart"][:-1],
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
    sent: list[dict] = []
    model = LiveOpenAIModel(key_file(private_directory(tmp_path)), transport=scripted(script, sent))
    log: list[JourneyRecord] = []
    prepare = model_shop(
        tmp_path / "scratch",
        ledger=tmp_path / "ledger.sqlite3",
        run_cap_microusd=RUN_CAP,
        worker=isolated_worker(model, "replay_assertion"),
        log=log,
        credit_basis="replay_assertion",
    )
    async with prepare(SEEDED) as execute:
        receipt = await execute(_task("cart", 250_000))
    assert receipt.outcome == "completed"
    (record,) = log
    assert (record.state, record.failure, record.candidates) == ("COMPLETED", None, 1)
    assert len(record.verified) == 1
    # No evidence yet, so no report tool. Once there is, the offers are the Cart properties.
    assert {tool["name"] for tool in sent[0]["payload"]["tools"]} == {"observe", "activate"}
    assert "report_assertion" in {tool["name"] for tool in sent[-1]["payload"]["tools"]}
