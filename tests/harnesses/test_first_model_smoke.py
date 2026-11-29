"""Exercise the provider wire format offline against one real localhost journey."""

import json

import httpx
import pytest

from benchmark.shop.controls import SHOP_CONTROLS
from src.browser.gateway import Scope
from src.browser.tools import gateway_factory
from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.engine import ControlPlane
from src.control_plane.models import JobRequest, State
from src.control_plane.store import Store
from src.harnesses.agent import AgentHarness
from src.harnesses.budgeted_model import BudgetedModel
from src.harnesses.contracts import Limits
from src.harnesses.openai_model import OpenAIModel
from src.harnesses.team_worker import TeamAgentWorker
from src.verification.gate import Gate
from src.verification.service import ReportStore, VerificationService
from src.verification.verifier import VerdictSigner
from tests.verification.test_replay_assertion import assertion_verifier
from tests.verification.test_verifier import shop, verifier


@pytest.mark.parametrize(
    ("allow_reservation", "replay_assertion"), [(True, False), (False, False), (True, True)]
)
async def test_single_cart_smoke_with_mock_provider_transport(
    tmp_path, monkeypatch, allow_reservation, replay_assertion
):
    monkeypatch.setenv("OPENAI_API_KEY", "qa-synthetic-key")
    database = str(tmp_path / "queue.sqlite3")
    store = Store(database)
    ledger = BudgetLedger(database)
    artifacts = tmp_path / "detector"
    script = [
        ("activate", {"control": "find_ceramic_mug"}),
        ("activate", {"control": "add_ceramic_mug"}),
        ("activate", {"control": "set_mug_quantity_two"}),
        ("report", {"outcome": "bug_candidate", "evidence_action": 3}),
    ]
    if replay_assertion:
        script[-1] = (
            "report_assertion",
            {
                "evidence_action": 3,
                "property": "cart.line_quantity_total",
                "item": "Ceramic Mug",
                "quantity": 2,
            },
        )
    turns = []

    def transport(request):
        payload = json.loads(request.content)
        assert request.url == "https://api.openai.com/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer qa-synthetic-key"
        assert payload["model"] == "gpt-5.4-mini-2026-03-17"
        assert payload["reasoning_effort"] == "none"
        assert payload["service_tier"] == "default"
        assert payload["max_completion_tokens"] == 512
        assert payload["store"] is False
        assert "qa-synthetic-key" not in request.content.decode()
        assert ledger.totals(account) == (hold + 11 * len(turns),) * 2
        name, arguments = script[len(turns)]
        assert name in {tool["function"]["name"] for tool in payload["tools"]}
        turns.append(name)
        return httpx.Response(
            200,
            headers={"x-request-id": "req_" + request.headers["x-client-request-id"]},
            json={
                "model": payload["model"],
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
                "usage": {"prompt_tokens": 6, "completion_tokens": 1},
            },
        )

    adapter = OpenAIModel(
        transport=httpx.MockTransport(transport), mock_credential="qa-synthetic-key"
    )
    hold = adapter.pricing.reservation
    with shop("cart.total_ignores_quantity") as (site, admin, _):
        job = store.create(
            JobRequest(target_url=site, authorized=True, journey="cart", timeout_seconds=60)
        )
        account = Account("mock-smoke", job.id, "first-model")
        cap = 4 * hold if allow_reservation else hold - 1
        ledger.configure(account, job_cap=cap, run_cap=cap)
        controls = SHOP_CONTROLS["cart"]
        harness = AgentHarness(
            model=BudgetedModel(adapter, ledger, account, adapter.rate_card),
            browser=gateway_factory(
                scope=Scope(origin=site), artifacts=artifacts, secrets={}, controls=controls
            ),
            origin=site,
            controls=tuple(controls),
            limits=Limits(turns=4, actions=3, cost_microusd=4 * hold),
            trace_root=artifacts,
            **({"assertion_properties": ("cart.line_quantity_total",)} if replay_assertion else {}),
        )
        plane = ControlPlane(store)
        plane.register(TeamAgentWorker(harness, gateway_artifacts=artifacts))
        completed = await plane.process_one()
        if not allow_reservation:
            assert completed.state == State.FAILED
            assert turns == []
            assert ledger.totals(account) == (0, 0)
            trace = artifacts / job.id / str(completed.attempt) / "agent.jsonl"
            last = json.loads(trace.read_text().splitlines()[-1])
            assert (last["event"], last["code"]) == ("failed", "insufficient_budget")
            return

        assert completed.state == State.COMPLETED
        assert completed.result.verification == "not_independently_verified"
        assert "#actions=" in completed.result.findings[0].evidence_ref
        assert (completed.result.input_tokens, completed.result.output_tokens) == (24, 4)
        assert completed.result.cost_microusd == 44
        assert ledger.totals(account) == (44, 44)
        assert turns == ["activate", "activate", "activate", script[-1][0]]
        if replay_assertion:
            assert completed.result.findings[0].assertion.model_dump() == {
                "property": "cart.line_quantity_total",
                "item": "Ceramic Mug",
                "quantity": 2,
            }

        signer = VerdictSigner.generate()
        reports = ReportStore(database)
        basis = "replay_assertion" if replay_assertion else "journey_oracle"
        service = VerificationService(
            reports=reports,
            verifier=(
                assertion_verifier(site, admin, tmp_path, signer)
                if replay_assertion
                else verifier(site, admin, tmp_path, signer)
            ),
            gate=Gate(signer, credit_basis=basis),
            artifacts=artifacts,
        )
        assert await service.run_once() == 1
        report = reports.get(job.id, completed.attempt)
        assert report["job_id"] == job.id and report["attempt"] == 1
        assert report["credit_basis"] == basis
        (finding,) = report["verified"]
        assert finding["oracle_id"] == "cart.total_reflects_quantity"
        assert finding["detector_evidence"] and finding["verifier_evidence"]
