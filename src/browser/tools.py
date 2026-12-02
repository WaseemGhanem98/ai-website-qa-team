"""Adapter from the gateway to the team harness tool protocol (#15): observe() and activate().

Observations are plain dicts with `text` and `evidence_ref`, which the harness validates into
its own Observation model. `evidence_ref` is `<artifact path>#actions=<first>-<last>`: the
screenshot plus the authoritative gateway action range that produced it. A control that is
blocked or fails returns no evidence, so the model cannot cite a policy refusal as a bug.
"""

import re
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from typing import Any

from src.browser.gateway import ActionRequest, Gateway, Scope

_CONTROL = re.compile(r"[a-z][a-z0-9_]{0,39}")
Observation = dict[str, str | None]


class GatewayTools:
    def __init__(self, gateway: Gateway, controls: Mapping[str, tuple[ActionRequest, ...]]):
        if not 1 <= len(controls) <= 16 or any(not _CONTROL.fullmatch(n) for n in controls):
            raise ValueError("invalid_control_set")
        if any(not actions for actions in controls.values()):
            raise ValueError("empty_control")
        self.gateway = gateway
        self.controls = dict(controls)

    async def observe(self) -> Observation:
        result = await self.gateway.perform(ActionRequest(kind="observe"))
        return {"text": self._bounded(f"Page {result.url}", result.text), "evidence_ref": None}

    async def activate(self, control: str) -> Observation:
        actions = self.controls.get(control)
        if actions is None:
            raise ValueError("unknown_control")
        first: int | None = None
        for request in actions:
            result = await self.gateway.perform(request)
            first = first or result.action_id
            if result.outcome != "ok":
                stopped = f"Control {control} stopped: {result.kind} {result.outcome}"
                reason = f" ({result.reason})" if result.reason else ""
                return {"text": f"{stopped}{reason}. Page {result.url}", "evidence_ref": None}
        seen = await self.gateway.perform(ActionRequest(kind="observe"))
        shot = await self.gateway.perform(ActionRequest(kind="screenshot", label=control[:40]))
        if shot.evidence is None:
            return {"text": self._bounded(f"Page {seen.url}", seen.text), "evidence_ref": None}
        reference = f"{shot.evidence.path}#actions={first}-{shot.action_id}"
        return {"text": self._bounded(f"Page {seen.url}", seen.text), "evidence_ref": reference}

    def _bounded(self, header: str, text: str) -> str:
        body = text[: max(self.gateway.scope.observation_limit - len(header) - 1, 0)]
        return f"{header}\n{body}" if body else header


def gateway_factory(
    *,
    scope: Scope,
    artifacts: Path,
    secrets: Mapping[str, str],
    controls: Mapping[str, tuple[ActionRequest, ...]],
    isolate_network: bool = False,
) -> Callable[[Any], AbstractAsyncContextManager[GatewayTools]]:
    """A trusted, attempt-bound browser factory in the shape the #15 harness expects."""

    @asynccontextmanager
    async def open_tools(assignment: Any) -> AsyncIterator[GatewayTools]:
        if assignment.origin != scope.origin:
            raise ValueError("target_out_of_scope")
        async with Gateway(
            scope,
            job_id=assignment.job_id.hex,
            attempt=assignment.attempt,
            artifacts=artifacts,
            secrets=secrets,
            isolate_network=isolate_network,
        ) as gateway:
            yield GatewayTools(gateway, controls)

    return open_tools
