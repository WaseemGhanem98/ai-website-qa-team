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
from src.harnesses.live_openai import LiveOpenAIModel
from src.harnesses.team_worker import TeamAgentWorker

TENANT = "live-demo"

# General test plans for each journey, written without the seeded defects' names or expected
# values. The team objective ("Exercise the cart and inspect totals and quantities.") left a
# real model stopping after one add (the 2026-12-03 live run), so the AI detector gets a plan
# a human tester would follow. The verifier stays independent of it.
TEST_PLANS = {
    "login": (
        "Test login with the preauthorized account. Try a correct sign-in, a wrong password "
        "and signing out, observing the page after each step. Report a bug candidate if any "
        "of them behaves unlike a normal login page; otherwise report a pass."
    ),
    "search": (
        "Test search. Try several queries: matching ones, different letter case, an empty "
        "query and one that matches nothing. Observe the results after each and check they "
        "are complete, consistent and clearly worded. Report a bug candidate if any is wrong; "
        "otherwise report a pass."
    ),
    "cart": (
        "Test the cart like a careful shopper: add two products, change a quantity, try an "
        "invalid quantity, remove an item and apply a discount code, one change at a time. "
        "After each change, before acting again, check the cart shown: each price times its "
        "quantity, their sum against the subtotal, and the total after any discount. As soon "
        "as a number or item is wrong, stop and report a bug candidate citing that action. "
        "Report a pass only if every check held."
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
    model = LiveOpenAIModel(Path(key_file), transport=transport)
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
            model=BudgetedModel(model, budget, account, model.rate_card),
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

    return TeamAgentWorker(
        harness, gateway_artifacts=root, detector_label="AI model: OpenAI gpt-5.4-mini"
    )
