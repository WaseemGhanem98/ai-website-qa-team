"""The isolated detector can request a turn or invoke a returned named control."""

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path

from src.harnesses.contracts import HarnessError, JsonObject, ModelCall, Observation, Pricing

CART_ASSERTION = "cart.line_quantity_total"
CART_OBJECTIVE = "Exercise the cart and inspect totals and quantities."
MAX_TURNS = 4
MAX_FRAME = 8192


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
    # This side cannot charge or call a provider. Trusted pricing is applied at the broker.
    pricing = Pricing(
        max_input_tokens=400_000,
        max_output_tokens=512,
        input_microusd_per_token=0,
        output_microusd_per_token=0,
    )

    def __init__(self, endpoint: Endpoint):
        self.endpoint = endpoint
        self.seq = 0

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
