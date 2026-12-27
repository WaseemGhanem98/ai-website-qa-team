"""The AI-model detector for the benchmark shop: a real model drives the team harness.

The model sees the journey's objective and the shop's named controls, and chooses which to
use. It never sees a URL it could change, a credential or a free-form browser action. With
replay-assertion credit it is also given the journey's public properties, from the public
catalog, and must commit each finding to one of them. Every call is reserved in the durable
budget ledger against a per-check cap and a total cap before it is sent, and settled at a
conservative rate card after. The verifier then replays any claim in a fresh browser, exactly
as for the scripted detectors.
"""

from pathlib import Path

import httpx

from benchmark.shop.controls import SHOP_CONTROLS
from benchmark.shop.properties import for_journey
from src.browser.gateway import Scope
from src.browser.tools import gateway_factory
from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.models import Job
from src.harnesses.agent import AgentHarness
from src.harnesses.budgeted_model import BudgetedModel
from src.harnesses.contracts import Assignment, AttemptResult, Limits, PropertyOffer
from src.harnesses.live_openai import DEFAULT_MODEL, LiveOpenAIModel
from src.harnesses.team_worker import TeamAgentWorker

TENANT = "live-demo"

# Test plans for each journey, written on 2026-12-05 by a fresh agent that saw only
# docs/SHOP_SPEC.md, the control list and the harness limits, never the defect catalog (E3).
# This is the third blind run; docs/designs/blind-test-plans-brief.md has the brief and why
# the first two were rejected. tests/benchmark/test_blind_plans.py pins the text: any change
# needs a new, logged blind run.
TEST_PLANS = {
    "login": (
        "Test login against the spec, working out each expected value from the spec and the "
        "page. Observe after each change before acting again; semicolons split changes: "
        "open_login, enter_username, enter_other_password, submit_login; enter_username, "
        "enter_password, submit_login, open_account; log_out; open_account. As soon as an "
        "observation contradicts the spec, stop and report bug_candidate citing that "
        "observation's action number; report passed only if every check held."
    ),
    "search": (
        "Test search against the spec. Use open_search, search_ceramic, search_mug, "
        "search_mug_uppercase, search_tee, search_zzqx and search_blank, observing after "
        "each change before acting again. Each time, work out from the spec and the page "
        "what should show, then compare message, products, prices and query box. As soon as "
        "an observation contradicts the spec, stop and report bug_candidate citing that "
        "observation's action number; report passed only if every check held."
    ),
    "cart": (
        "Test the cart against the spec, working out each expected value from the spec and "
        "the page. Observe after each change before acting again; semicolons split changes: "
        "find_ceramic_mug, add_ceramic_mug, find_notebook, add_notebook; "
        "set_mug_quantity_two; set_mug_quantity_minus_one; apply_discount; remove_notebook. "
        "As soon as an observation contradicts the spec, stop and report bug_candidate "
        "citing that observation's action number; report passed only if every check held."
    ),
}


class _PlannedHarness(AgentHarness):
    """The team harness, given the journey's test plan as its objective."""

    plan: str

    async def run(self, assignment: Assignment) -> AttemptResult:
        return await super().run(assignment.model_copy(update={"objective": self.plan}))


def property_offers(journey: str) -> tuple[PropertyOffer, ...]:
    """The journey's entries in the public catalog, as the data the harness is built with."""
    return tuple(
        PropertyOffer.model_validate(
            {"name": entry.name, "says": entry.says, "operands": entry.operands}
        )
        for entry in for_journey(journey)
    )


def live_factory(
    origin: str,
    artifacts: str,
    key_file: str,
    ledger: str,
    job_cap_microusd: str,
    run_cap_microusd: str,
    transport: httpx.AsyncBaseTransport | None = None,
    credit_basis: str = "journey_oracle",
    model: str = DEFAULT_MODEL,
) -> TeamAgentWorker:
    """With `credit_basis="replay_assertion"` the model is offered the journey's public
    properties and must commit each finding to one. The default offers none."""
    if credit_basis not in {"journey_oracle", "replay_assertion"}:
        raise ValueError("invalid_credit_basis")
    scope = Scope(origin=origin)
    root = Path(artifacts).resolve()
    job_cap, run_cap = int(job_cap_microusd), int(run_cap_microusd)
    if not 0 < job_cap <= run_cap:
        raise ValueError("invalid_ai_caps")
    provider = LiveOpenAIModel(Path(key_file), transport=transport, model=model)
    budget = BudgetLedger(ledger)
    # One run account per total cap: restarting with the same cap keeps counting the same
    # spend; a different cap starts a new account, and the operator chose it explicitly.
    run = f"live-{run_cap}"

    def harness(job: Job) -> AgentHarness:
        journey = job.request.journey
        controls = SHOP_CONTROLS[journey]
        account = Account(TENANT, job.id, run)
        budget.configure(account, job_cap=job_cap, run_cap=run_cap)
        planned = _PlannedHarness(
            model=BudgetedModel(provider, budget, account, provider.rate_card),
            browser=gateway_factory(
                scope=scope,
                artifacts=root,
                controls=controls,
                secrets={"qa_password": "demo-password"},
            ),
            origin=scope.origin,
            controls=tuple(controls),
            limits=Limits(turns=16, actions=14, cost_microusd=job_cap),
            trace_root=root,
            assertion_properties=(
                property_offers(journey) if credit_basis == "replay_assertion" else ()
            ),
        )
        planned.plan = TEST_PLANS[journey]
        return planned

    return TeamAgentWorker(harness, gateway_artifacts=root, detector_label=provider.detector_label)
