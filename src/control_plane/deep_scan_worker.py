"""Use the isolated detector transport with product-owned scope and attempt-fenced spend."""

import json
from pathlib import Path

from benchmark.shop.controls import SHOP_CONTROLS
from benchmark.shop.detector import SECRETS
from src.browser.tools import GatewayTools
from src.control_plane.attempts import Attempt
from src.control_plane.budget import BudgetLedger
from src.control_plane.deep_scan import DeepScanStore
from src.control_plane.isolated_journey import IsolatedJourney
from src.control_plane.isolated_team import _IsolatedWorker
from src.control_plane.mock_broker import AttemptBroker
from src.control_plane.model_run import ModelRunApproval
from src.control_plane.models import DetectorLabel, Job, Result
from src.control_plane.worker_diagnostic import Diagnostic, WorkerFailure
from src.harnesses.budgeted_model import BudgetedModel
from src.harnesses.live_openai import LiveOpenAIModel
from src.harnesses.live_shop import property_offers

_PERSPECTIVES = {
    "Atlas": "Start with the journey's core functionality.",
    "Orion": "Pay particular attention to whether state stays consistent across controls.",
    "Nova": "Consider boundary cases available through the controls.",
}


class DeepScanWorker(_IsolatedWorker):
    detector_label: DetectorLabel | None = "AI model: OpenAI gpt-5.4-mini"

    def __init__(
        self,
        name: str,
        *,
        store: DeepScanStore,
        ledger: BudgetLedger,
        model: LiveOpenAIModel,
        origin: str,
        artifacts: Path,
    ):
        self.deep_store = store
        self.ledger = ledger
        self.model = model
        super().__init__(name, store=store, origin=origin, artifacts=artifacts, secrets=SECRETS)

    def _journey(self, task: Job) -> IsolatedJourney:
        if task.attempt != 1 or task.request.target_url != self.scope.origin:
            raise ValueError("deep_scan_scope_denied")
        agent = self.deep_store.agent_for(task.id)
        journey = task.request.journey
        return IsolatedJourney(
            journey,
            f"You are {agent}, independently testing the {journey} journey. {_PERSPECTIVES[agent]} "
            "Choose authorized controls and compare browser observations with the public "
            "properties. If you observe a contradiction, report the exact assertion and cite "
            "its evidence action. Use a pass only for behavior you actually checked.",
            tuple(SHOP_CONTROLS[journey]),
            property_offers(journey),
            max_turns=16,
            max_actions=14,
            max_seconds=90,
        )

    def _make_broker(
        self,
        task: Job,
        attempt: Attempt,
        journey: IsolatedJourney,
        browser: GatewayTools,
        seconds: float,
        approval: ModelRunApproval | None,
    ) -> AttemptBroker:
        account, cap = self.deep_store.budget_for(task.id)
        self.ledger.configure(account, job_cap=cap, run_cap=cap)
        return AttemptBroker(
            store=self.store,
            account=account,
            attempt=attempt,
            journey=journey,
            browser=browser,
            model=BudgetedModel(
                self.model, self.ledger, account, self.model.rate_card, attempt=attempt
            ),
            seconds=seconds,
        )

    async def _start_attempt(self, task: Job) -> Result:
        try:
            return await super()._start_attempt(task)
        except WorkerFailure as error:
            receipt = self.artifacts / task.id / str(task.attempt) / "agent.jsonl"
            try:
                code = Diagnostic(json.loads(receipt.read_text())["code"])
            except (OSError, ValueError, KeyError):
                raise error from None
            raise WorkerFailure(code) from None
