"""Detector -> candidate -> verifier -> gate -> report, against the shop, through the gateway."""

import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import httpx
import pytest

from benchmark.shop.app import create_shop
from benchmark.shop.controls import SHOP_CONTROLS
from benchmark.shop.oracles import SHOP_ORACLES
from src.browser.gateway import Scope
from src.browser.tools import GatewayTools, gateway_factory
from src.reporting.report import build_report
from src.verification.candidates import CandidateError, candidate_from_evidence
from src.verification.gate import Gate
from src.verification.verifier import VerdictSigner, Verifier
from tests.conftest import benchmark_server

JOB = UUID("12345678123456781234567812345678")
SECRETS = {"qa_password": "demo-password"}


@contextmanager
def shop(*defects: str):
    benchmark = create_shop(frozenset(defects))
    with (
        benchmark_server(app=benchmark.admin) as admin,
        benchmark_server(app=benchmark.app) as site,
    ):
        yield site, admin


def assignment(site: str) -> SimpleNamespace:
    # Structurally matches the #15 harness Assignment fields the factory reads.
    return SimpleNamespace(job_id=JOB, attempt=1, origin=site)


async def scripted_detector(site: str, root: Path, controls: tuple[str, ...]) -> dict:
    """Stands in for a model: activates controls in order and keeps the last observation."""
    opened = gateway_factory(
        scope=Scope(origin=site), artifacts=root, secrets=SECRETS, controls=SHOP_CONTROLS["cart"]
    )
    async with opened(assignment(site)) as tools:
        first = await tools.observe()
        assert first["evidence_ref"] is None and first["text"]
        last: dict = {}
        for control in controls:
            last = await tools.activate(control)
    return last


async def verify(site: str, admin: str, root: Path, candidate):
    async def reset() -> None:
        async with httpx.AsyncClient() as client:
            (await client.post(f"{admin}/reset")).raise_for_status()

    signer = VerdictSigner.generate()
    verifier = Verifier(
        scope=Scope(origin=site),
        detector_artifacts=root / "detector",
        verifier_artifacts=root / "verifier",
        secrets=SECRETS,
        oracles=SHOP_ORACLES,
        reset=reset,
        signer=signer,
    )
    verdict = await verifier.verify(candidate)
    return Gate(signer).publish(JOB.hex, [candidate], [verdict])


def test_controls_fit_the_harness_allowlist():
    for journey, controls in SHOP_CONTROLS.items():
        assert journey in {"login", "search", "cart"}
        assert 1 <= len(controls) <= 16
        assert all(name.replace("_", "").isalnum() and name[0].isalpha() for name in controls)


async def test_activate_returns_bounded_text_and_gateway_evidence(tmp_path):
    with shop() as (site, _):
        last = await scripted_detector(
            site, tmp_path, ("find_ceramic_mug", "add_ceramic_mug", "set_mug_quantity_two")
        )
    assert 0 < len(last["text"]) <= 1500 and "Total: $24.00" in last["text"]
    path, _, actions = last["evidence_ref"].partition("#actions=")
    first, last_id = (int(n) for n in actions.split("-"))
    # The range covers this control's actions and ends at its screenshot.
    assert (tmp_path / path).is_file() and 1 <= first < last_id
    assert Path(path).name.startswith(f"{last_id:03d}-")


async def test_blocked_control_gives_no_citable_evidence(tmp_path):
    with shop() as (site, _):
        last = await scripted_detector(site, tmp_path, ("open_cart", "set_mug_quantity_two"))
    assert last["evidence_ref"] is None
    assert "stopped" in last["text"]


async def test_true_bug_flows_to_a_verified_report(tmp_path):
    with shop("cart.total_ignores_quantity") as (site, admin):
        last = await scripted_detector(
            site,
            tmp_path / "detector",
            ("find_ceramic_mug", "add_ceramic_mug", "set_mug_quantity_two"),
        )
        candidate = candidate_from_evidence(
            artifacts=tmp_path / "detector",
            job_id=JOB.hex,
            attempt=1,
            finding_id="f1",
            journey="cart",
            title="Cart total ignores quantity",
            claim=last["text"][:200],
            evidence_ref=last["evidence_ref"],
        )
        outcome = await verify(site, admin, tmp_path, candidate)
    assert [p.verdict.oracle_id for p in outcome.verified] == ["cart.total_reflects_quantity"]
    report = build_report(outcome, detector_artifacts=tmp_path / "detector")
    assert report.verified[0].steps[:2] == (
        "Navigate to /search?q=Ceramic",
        'Click button "Add Ceramic Mug"',
    )


async def test_false_claim_on_clean_shop_stays_unresolved(tmp_path):
    with shop() as (site, admin):
        last = await scripted_detector(
            site, tmp_path / "detector", ("find_lamp", "add_desk_lamp", "apply_discount")
        )
        candidate = candidate_from_evidence(
            artifacts=tmp_path / "detector",
            job_id=JOB.hex,
            attempt=1,
            finding_id="f1",
            journey="cart",
            title="Discount looks wrong",
            claim="I think the discount is wrong.",
            evidence_ref=last["evidence_ref"],
        )
        outcome = await verify(site, admin, tmp_path, candidate)
    assert outcome.verified == ()
    assert [u.reason for u in outcome.unresolved] == ["not_reproduced"]


@pytest.mark.parametrize(
    "evidence_ref",
    [
        None,
        "x.png",
        "../../etc/passwd#actions=1-3",
        f"{'0' * 32}/1/003-cart.png#actions=1-3",
        "PATH#actions=1-999",
    ],
)
async def test_candidate_builder_rejects_unbacked_evidence(tmp_path, evidence_ref):
    with shop() as (site, _):
        last = await scripted_detector(site, tmp_path, ("find_ceramic_mug", "add_ceramic_mug"))
    if evidence_ref == "PATH#actions=1-999":
        evidence_ref = last["evidence_ref"].split("#")[0] + "#actions=1-999"
    with pytest.raises(CandidateError):
        candidate_from_evidence(
            artifacts=tmp_path,
            job_id=JOB.hex,
            attempt=1,
            finding_id="f1",
            journey="cart",
            title="t",
            claim="c",
            evidence_ref=evidence_ref,
        )


async def test_runs_inside_the_team_harness_when_available(tmp_path):
    agent = pytest.importorskip("src.harnesses.agent")
    contracts = pytest.importorskip("src.harnesses.contracts")

    class ScriptedModel:
        pricing = contracts.Pricing(
            max_input_tokens=10,
            max_output_tokens=3,
            input_microusd_per_token=0,
            output_microusd_per_token=0,
        )

        def __init__(self, *calls: tuple[str, str]):
            self.calls = iter(calls)

        async def call(self, system, history, tools):
            name, arguments = next(self.calls)
            return contracts.ModelCall(
                name=name, arguments=arguments, input_tokens=1, output_tokens=1
            )

    with shop("cart.total_ignores_quantity") as (site, admin):
        controls = SHOP_CONTROLS["cart"]
        harness = agent.AgentHarness(
            model=ScriptedModel(
                ("activate", json.dumps({"control": "find_ceramic_mug"})),
                ("activate", json.dumps({"control": "add_ceramic_mug"})),
                ("activate", json.dumps({"control": "set_mug_quantity_two"})),
                ("report", json.dumps({"outcome": "bug_candidate", "evidence_action": 3})),
            ),
            browser=gateway_factory(
                scope=Scope(origin=site),
                artifacts=tmp_path / "detector",
                secrets=SECRETS,
                controls=controls,
            ),
            origin=site,
            controls=tuple(controls),
            limits=contracts.Limits(),
            trace_root=tmp_path / "detector",
        )
        result = await harness.run(
            contracts.Assignment(
                job_id=JOB,
                attempt=1,
                origin=site,
                objective="Exercise the cart.",
                timeout_seconds=60,
            )
        )
        candidate = candidate_from_evidence(
            artifacts=tmp_path / "detector",
            job_id=JOB.hex,
            attempt=1,
            finding_id="f1",
            journey="cart",
            title="Cart total ignores quantity",
            claim=result.observed[:200],
            evidence_ref=result.evidence_ref,
        )
        outcome = await verify(site, admin, tmp_path, candidate)
    assert result.outcome == "bug_candidate"
    assert [p.verdict.oracle_id for p in outcome.verified] == ["cart.total_reflects_quantity"]


def test_tools_reject_unknown_controls():
    with pytest.raises(ValueError):
        GatewayTools(None, {"Bad-Name": ()})  # type: ignore[arg-type]
