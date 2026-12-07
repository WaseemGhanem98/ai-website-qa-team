"""A whole run with properties offered: scripted model, real browser, loopback shop (E2).

`live_factory(credit_basis="replay_assertion")` gives the harness the journey's public
properties. The scripted model uses the shop's controls and commits to one property. The
verifier then replays the cited actions and probes only that property. The provider is an
httpx.MockTransport: nothing is paid for and nothing leaves the machine.
"""

import pytest

from benchmark.shop.assertions import SHOP_ASSERTIONS
from benchmark.shop.defects import DEFECTS
from src.control_plane.engine import ControlPlane
from src.control_plane.models import JobRequest, State
from src.control_plane.store import Store
from src.harnesses.live_shop import live_factory
from src.verification.gate import Gate
from src.verification.service import ReportStore, VerificationService
from src.verification.verifier import VerdictSigner
from tests.harnesses.test_live_model import key_file, provider
from tests.verification.test_replay_assertion import assertion_verifier
from tests.verification.test_verifier import shop

# journey, the seeded defect, the controls the script uses, and the property it commits to
RUNS = {
    "login": (
        "login.valid_rejected",
        ["open_login", "enter_username", "enter_password", "submit_login"],
        {"property": "login.valid_password_signs_in"},
    ),
    "search": (
        "search.case_sensitive",
        ["search_mug"],
        {"property": "search.ignores_letter_case"},
    ),
    "cart": (
        "cart.discount_applied_twice",
        ["find_ceramic_mug", "add_ceramic_mug", "apply_discount"],
        {"property": "cart.discount_applied_once", "item": None, "quantity": None},
    ),
    "cart with operands": (
        "cart.total_ignores_quantity",
        ["find_ceramic_mug", "add_ceramic_mug", "set_mug_quantity_two"],
        {"property": "cart.line_quantity_total", "item": "Ceramic Mug", "quantity": 2},
    ),
}


def script(controls: list[str], report: dict) -> list[tuple[str, dict]]:
    steps = [("activate", {"control": control}) for control in controls]
    claim = {key: value for key, value in report.items() if value is not None}
    return [*steps, ("report_assertion", {"evidence_action": len(controls), "claim": claim})]


async def run_and_verify(tmp_path, journey, defects, calls, **factory):
    """One job through the control plane, then the replay-assertion verifier and gate."""
    sent: list[dict] = []
    artifacts = tmp_path / "detector"
    with shop(*defects) as (site, admin, _):
        database = str(tmp_path / "queue.sqlite3")
        store = Store(database)
        job = store.create(
            JobRequest(target_url=site, authorized=True, journey=journey, timeout_seconds=60)
        )
        plane = ControlPlane(store)
        plane.register(
            live_factory(
                origin=site,
                artifacts=str(artifacts),
                key_file=str(key_file(tmp_path)),
                ledger=database,
                job_cap_microusd="500000",
                run_cap_microusd="2000000",
                transport=provider(calls, sent),
                **factory,
            )
        )
        completed = await plane.process_one()
        signer = VerdictSigner.generate()
        reports = ReportStore(database)
        service = VerificationService(
            reports=reports,
            verifier=assertion_verifier(site, admin, tmp_path, signer),
            gate=Gate(signer, credit_basis="replay_assertion"),
            artifacts=artifacts,
        )
        if completed.state == State.COMPLETED:
            assert await service.run_once() == 1
        report = reports.get(job.id, completed.attempt)
    return completed, report, sent


@pytest.mark.parametrize("name", sorted(RUNS))
async def test_a_scripted_run_commits_to_one_property_and_the_verifier_reproduces_it(
    tmp_path, name
):
    journey = name.split()[0]
    defect, controls, committed = RUNS[name]
    completed, report, sent = await run_and_verify(
        tmp_path, journey, [defect], script(controls, committed), credit_basis="replay_assertion"
    )
    assert completed.state == State.COMPLETED, completed
    # The model was offered this journey's properties, and only those.
    assert {tool["name"] for tool in sent[0]["payload"]["tools"]} == {"observe", "activate"}
    tools = {tool["name"]: tool for tool in sent[-1]["payload"]["tools"]}
    variants = tools["report_assertion"]["parameters"]["properties"]["claim"]["anyOf"]
    offered = [branch["properties"]["property"]["enum"][0] for branch in variants]
    assert offered == sorted(SHOP_ASSERTIONS.properties(journey))
    assert tools["report"]["parameters"]["properties"]["outcome"]["enum"] == ["passed"]
    assert all("demo-password" not in request["body"] for request in sent)
    # The finding carries exactly the property and its operands.
    (finding,) = completed.result.findings
    operands = {key: value for key, value in committed.items() if value is not None}
    assert finding.assertion.model_dump(exclude_none=True) == operands
    # The verifier replayed the cited actions and that one property failed.
    assert report["credit_basis"] == "replay_assertion"
    (verified,) = report["verified"]
    assert verified["oracle_id"] == DEFECTS[defect].oracle
    assert report["unresolved"] == []


@pytest.mark.parametrize("name", sorted(RUNS))
async def test_the_same_run_on_the_clean_shop_is_not_verified(tmp_path, name):
    journey = name.split()[0]
    _, controls, committed = RUNS[name]
    completed, report, _ = await run_and_verify(
        tmp_path, journey, [], script(controls, committed), credit_basis="replay_assertion"
    )
    assert completed.state == State.COMPLETED, completed
    assert report["verified"] == []
    assert [item["reason"] for item in report["unresolved"]] == ["not_reproduced"]


async def test_a_property_is_not_credited_for_another_defect_of_its_journey(tmp_path):
    # The shop has only the quantity defect; the script commits to the discount property.
    _, controls, committed = RUNS["cart"]
    completed, report, _ = await run_and_verify(
        tmp_path,
        "cart",
        ["cart.total_ignores_quantity"],
        script(controls, committed),
        credit_basis="replay_assertion",
    )
    assert completed.state == State.COMPLETED, completed
    assert report["verified"] == []


async def test_a_vague_bug_report_fails_the_attempt_when_properties_are_offered(tmp_path):
    # Journey-level credit would verify this vague finding against the seeded defect.
    defect, controls, _ = RUNS["cart"]
    vague = [
        *[("activate", {"control": control}) for control in controls],
        ("report", {"outcome": "bug_candidate", "evidence_action": len(controls)}),
    ]
    completed, report, _ = await run_and_verify(
        tmp_path, "cart", [defect], vague, credit_basis="replay_assertion"
    )
    assert completed.state == State.FAILED
    assert completed.result is None and report is None


async def test_by_default_the_factory_offers_no_properties(tmp_path):
    # Journey-level credit stays the default until the evaluation runner opts in.
    defect, controls, _ = RUNS["cart"]
    vague = [
        *[("activate", {"control": control}) for control in controls],
        ("report", {"outcome": "bug_candidate", "evidence_action": len(controls)}),
    ]
    completed, _, sent = await run_and_verify(tmp_path, "cart", [defect], vague)
    assert completed.state == State.COMPLETED
    assert "report_assertion" not in {tool["name"] for tool in sent[0]["payload"]["tools"]}
    assert completed.result.findings[0].assertion is None


def test_an_unknown_credit_basis_is_refused(tmp_path):
    with pytest.raises(ValueError, match="^invalid_credit_basis$"):
        live_factory(
            origin="http://127.0.0.1:8001",
            artifacts=str(tmp_path),
            key_file=str(key_file(tmp_path)),
            ledger=str(tmp_path / "ledger.sqlite3"),
            job_cap_microusd="1",
            run_cap_microusd="1",
            credit_basis="journey",
        )
