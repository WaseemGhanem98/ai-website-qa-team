"""An offline, public fixture driver for the team harness."""

import json
import re
from pathlib import Path

from benchmark.shop.controls import SHOP_CONTROLS
from src.browser.gateway import Scope
from src.browser.tools import gateway_factory
from src.control_plane.models import Job, Journey
from src.harnesses.agent import AgentHarness
from src.harnesses.contracts import JsonObject, Limits, ModelCall, Pricing
from src.harnesses.team_worker import TeamAgentWorker

_STEPS: dict[Journey, tuple[str, ...]] = {
    "login": ("open_login", "enter_username", "enter_password", "submit_login"),
    "search": ("search_ceramic",),
    "cart": ("find_ceramic_mug", "add_ceramic_mug", "set_mug_quantity_two"),
}


class ScriptedShopModel:
    """Scripted, knows expected values for the public fixture; measures harness plumbing."""

    pricing = Pricing(
        max_input_tokens=1,
        max_output_tokens=1,
        input_microusd_per_token=0,
        output_microusd_per_token=0,
    )

    def __init__(self, journey: Journey):
        self.journey = journey

    async def call(
        self, system: str, history: list[JsonObject], tools: list[JsonObject]
    ) -> ModelCall:
        steps = _STEPS[self.journey]
        index = (len(history) - 1) // 2
        if index < len(steps):
            return ModelCall(
                name="activate",
                arguments=json.dumps({"control": steps[index]}),
                input_tokens=0,
                output_tokens=0,
            )
        last = json.loads(str(history[-1]["content"]))
        text = str(last["untrusted_observation"])
        expected = {
            "login": r"^Page /account\b",
            "search": r"Ceramic Mug",
            "cart": r"(?m)^.*\bTotal: \$24\.00\b",
        }[self.journey]
        outcome = "passed" if re.search(expected, text) else "bug_candidate"
        return ModelCall(
            name="report",
            arguments=json.dumps(
                {
                    "outcome": outcome,
                    "evidence_action": index,
                }
            ),
            input_tokens=0,
            output_tokens=0,
        )


def scripted_factory(origin: str, artifacts: str) -> TeamAgentWorker:
    scope = Scope(origin=origin)
    root = Path(artifacts).resolve()

    def harness(job: Job) -> AgentHarness:
        journey = job.request.journey
        controls = SHOP_CONTROLS[journey]
        return AgentHarness(
            model=ScriptedShopModel(journey),
            browser=gateway_factory(
                scope=scope,
                artifacts=root,
                controls=controls,
                secrets={"qa_password": "demo-password"},
            ),
            origin=scope.origin,
            controls=tuple(controls),
            limits=Limits(),
            trace_root=root,
        )

    return TeamAgentWorker(
        harness, gateway_artifacts=root, detector_label="scripted, knows expected values"
    )
