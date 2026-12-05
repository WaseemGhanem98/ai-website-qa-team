"""The isolated detector can request a turn or invoke a returned named control."""

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import Field

from src.harnesses.contracts import (
    HarnessError,
    JsonObject,
    ModelCall,
    Observation,
    Pricing,
    PropertyOffer,
    Strict,
)

CART_ASSERTION = "cart.line_quantity_total"
CART_OBJECTIVE = "Exercise the cart and inspect totals and quantities."
MAX_TURNS = 4
# The most turns any isolated journey may take: the AI-model evaluation's sixteen.
MAX_ISOLATED_TURNS = 16
MAX_FRAME = 8192


class DetectorConfig(Strict):
    """Everything the sandboxed detector is told. It names no credential and no host path."""

    job: str = Field(pattern=r"^[0-9a-f]{32}$")
    run: str = Field(min_length=1, max_length=128)  # policy_db identifiers
    attempt: int = Field(ge=1)
    token: str = Field(pattern=r"^[0-9a-f]{64}$")
    origin: str = Field(max_length=200)
    objective: str = Field(min_length=1, max_length=500)
    controls: tuple[str, ...] = Field(min_length=1, max_length=16)
    # The supervisor's offers: the bare Cart name, or the journey's catalog entries as data.
    # The harness validates each again (agent.offered) before the model sees it.
    assertions: tuple[PropertyOffer | str, ...] = Field(max_length=8)
    turns: int = Field(ge=1, le=MAX_ISOLATED_TURNS)
    actions: int = Field(ge=1, le=MAX_ISOLATED_TURNS - 1)
    seconds: float = Field(gt=0, le=120)
    # The trusted model's bounds, so the detector accepts what the broker accepted.
    max_input_tokens: int = Field(gt=0)
    max_output_tokens: int = Field(gt=0)


@dataclass(frozen=True)
class Endpoint:
    path: Path
    token: str
    job: str
    run: str
    attempt: int

    def request(self, seq: int, op: str, control: str | None = None) -> JsonObject:
        return {
            "token": self.token,
            "job": self.job,
            "run": self.run,
            "attempt": self.attempt,
            "seq": seq,
            "op": op,
            "control": control,
        }


class DetectorIPC:
    def __init__(
        self, endpoint: Endpoint, *, max_input_tokens: int = 400_000, max_output_tokens: int = 512
    ):
        self.endpoint = endpoint
        self.seq = 0
        # This side cannot charge or call a provider. Trusted pricing is applied at the broker.
        self.pricing = Pricing(
            max_input_tokens=max_input_tokens,
            max_output_tokens=max_output_tokens,
            input_microusd_per_token=0,
            output_microusd_per_token=0,
        )

    async def _request(self, op: str, control: str | None = None) -> object:
        self.seq += 1
        reader, writer = await asyncio.open_unix_connection(self.endpoint.path, limit=MAX_FRAME)
        try:
            writer.write(json.dumps(self.endpoint.request(self.seq, op, control)).encode() + b"\n")
            await writer.drain()
            data = json.loads(await reader.readuntil(b"\n"))
            if not isinstance(data, dict) or set(data) != {"result"}:
                raise HarnessError("broker_denied")
            return data["result"]
        finally:
            writer.close()
            await writer.wait_closed()

    async def call(
        self, system: str, history: list[JsonObject], tools: list[JsonObject]
    ) -> ModelCall:
        return ModelCall.model_validate(await self._request("model"))

    async def observe(self) -> Observation:
        return Observation.model_validate(await self._request("observe"))

    async def activate(self, control: str) -> Observation:
        return Observation.model_validate(await self._request("activate", control))

    async def complete(self) -> None:
        if await self._request("complete") is not True:
            raise HarnessError("broker_denied")
