"""Opt-in live OpenAI adapter for the local AI-model detector (ADR-012).

Off unless the operator starts the app with `./start.sh --ai-model`. It differs from the
mock-only `OpenAIModel` in three ways:

* it sends to the real endpoint, with the key read from an owner-only file
  (never from the environment, the job or the page);
* it reserves 32k input tokens a call instead of the full 400k window, and refuses before
  sending any request whose JSON could exceed that (a token is at least one byte);
* it uses the Responses endpoint with low reasoning effort and 2,048 output tokens to hold
  the reasoning. With no reasoning, the first live run (2026-12-03) saw a cart total that
  ignored a quantity of 2 and reported a pass, and OpenAI allows reasoning with function
  tools only on /v1/responses. The harness keeps its chat-style history; `responses_input`
  translates it;
* it is a demonstration path on the operator's own machine. It is not the isolated
  production path in FIRST_MODEL_LAUNCH_READINESS.md, which still needs the provider-only
  relay and the separate credential broker.
"""

import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import httpx

from src.control_plane.budget import RateCard
from src.control_plane.models import DetectorLabel
from src.control_plane.worker_diagnostic import Diagnostic
from src.harnesses.agent import _unique_keys
from src.harnesses.contracts import HarnessError, JsonObject, ModelCall, Pricing
from src.harnesses.openai_model import _MODEL, OpenAIModel

_RESPONSES = "https://api.openai.com/v1/responses"


@dataclass(frozen=True)
class LiveModel:
    """One approved model. Its rate card is whole micro-USD per token, so each rate is the list
    price rounded up: the ledger, and so every cap, overstates what the provider charges."""

    model_id: str
    label: str
    detector_label: DetectorLabel
    rate_card: RateCard


DEFAULT_MODEL = "gpt-5.4-mini"

# List prices on 2026-12-27, USD per million input / output tokens: gpt-5.4-mini 0.75 / 4.50,
# gpt-5.4-nano 0.20 / 1.25, gpt-6-luna 0.10 / 0.50 (0.125 for input written to its cache).
# gpt-6-luna has no dated snapshot. Each model needs its own approval (AGENTS.md).
LIVE_MODELS: dict[str, LiveModel] = {
    DEFAULT_MODEL: LiveModel(
        _MODEL,
        "OpenAI gpt-5.4-mini",
        "AI model: OpenAI gpt-5.4-mini",
        OpenAIModel.rate_card,
    ),
    "gpt-5.4-nano": LiveModel(
        "gpt-5.4-nano-2026-03-17",
        "OpenAI gpt-5.4-nano",
        "AI model: OpenAI gpt-5.4-nano",
        RateCard("openai", "gpt-5.4-nano-2026-03-17", "conservative-2026-12-27", 1, 2),
    ),
    "gpt-6-luna": LiveModel(
        "gpt-6-luna",
        "OpenAI gpt-6-luna",
        "AI model: OpenAI gpt-6-luna",
        RateCard("openai", "gpt-6-luna", "conservative-2026-12-27", 1, 1),
    ),
}

# Room for per-message and tool-schema framing the provider adds beyond the JSON bytes.
_FRAMING_TOKENS = 2_000


def read_key_file(path: Path) -> str:
    """The key from an owner-only regular file holding exactly one line."""
    try:
        info = os.stat(path)  # follows a symlink: the file it points to must be owner-only
    except FileNotFoundError:
        raise ValueError("ai_key_file_missing") from None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("ai_key_file_invalid")
    if info.st_mode & 0o077 or info.st_uid != os.getuid():
        raise ValueError("ai_key_file_permissions")
    lines = path.read_text(encoding="ascii", errors="replace").strip().splitlines()
    if len(lines) != 1 or not lines[0].isascii() or not 20 <= len(lines[0]) <= 400:
        raise ValueError("ai_key_file_invalid")
    key = lines[0].strip()
    if any(character.isspace() for character in key):
        raise ValueError("ai_key_file_invalid")
    return key


def responses_input(history: list[JsonObject]) -> list[JsonObject]:
    """The harness's chat-style history as Responses input items."""
    items: list[JsonObject] = []
    for message in history:
        if message["role"] == "user":
            items.append({"role": "user", "content": message["content"]})
        elif message["role"] == "assistant":
            for call in cast(list[dict[str, Any]], message["tool_calls"]):
                items.append(
                    {
                        "type": "function_call",
                        "call_id": call["id"],
                        "name": call["function"]["name"],
                        "arguments": call["function"]["arguments"],
                    }
                )
        elif message["role"] == "tool":
            items.append(
                {
                    "type": "function_call_output",
                    "call_id": message["tool_call_id"],
                    "output": message["content"],
                }
            )
        else:
            raise HarnessError("unsupported_history_message")
    return items


def check_key_file(path: Path) -> None:
    """Fail at startup, in the process that does not need the key, if the file is unusable."""
    read_key_file(path)


class LiveOpenAIModel(OpenAIModel):
    label = "OpenAI gpt-5.4-mini"
    pricing = Pricing(
        max_input_tokens=32_000,
        max_output_tokens=2_048,
        input_microusd_per_token=OpenAIModel.pricing.input_microusd_per_token,
        output_microusd_per_token=OpenAIModel.pricing.output_microusd_per_token,
    )
    rate_card = OpenAIModel.rate_card
    endpoint = _RESPONSES

    def __init__(
        self,
        key_file: Path,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        model: str = DEFAULT_MODEL,
    ):
        chosen = LIVE_MODELS.get(model)
        if chosen is None:
            raise ValueError("ai_model_not_approved")
        self.model_id = chosen.model_id
        self.label = chosen.label
        self.detector_label = chosen.detector_label
        self.rate_card = chosen.rate_card
        self.pricing = Pricing(
            max_input_tokens=type(self).pricing.max_input_tokens,
            max_output_tokens=type(self).pricing.max_output_tokens,
            input_microusd_per_token=chosen.rate_card.input_rate,
            output_microusd_per_token=chosen.rate_card.output_rate,
        )
        # Deliberately not OpenAIModel.__init__, which only accepts a mock transport.
        # `None` is httpx's real transport; tests pass httpx.MockTransport.
        self._mock_credential = read_key_file(Path(key_file))
        self._transport = transport  # type: ignore[assignment]

    def __repr__(self) -> str:
        return f"LiveOpenAIModel({self.label})"

    def payload(
        self, system: str, history: list[JsonObject], tools: list[JsonObject]
    ) -> JsonObject:
        return {
            "model": self.model_id,
            "instructions": system,
            "input": responses_input(history),
            "tools": [{"type": "function", **cast(JsonObject, tool["function"])} for tool in tools],
            "tool_choice": "required",
            "parallel_tool_calls": False,
            "max_output_tokens": self.pricing.max_output_tokens,
            "reasoning": {"effort": "low"},
            "service_tier": "default",
            "store": False,
        }

    async def http_failure(self, response: httpx.Response) -> HarnessError:
        status = response.status_code
        if status == 429:
            # Inspect only a small identity-encoded envelope. Never retain the response text.
            limit = 4096
            code = None
            if response.headers.get("content-encoding", "identity") == "identity":
                try:
                    if response.is_stream_consumed:
                        body = response.content[: limit + 1]
                    else:
                        buffer = bytearray()
                        async for chunk in response.aiter_raw():
                            buffer.extend(chunk[: limit + 1 - len(buffer)])
                            if len(buffer) > limit:
                                break
                        body = bytes(buffer)
                    if len(body) <= limit:
                        code = json.loads(body, object_pairs_hook=_unique_keys)["error"]["code"]
                except (ValueError, KeyError, TypeError, RecursionError, httpx.HTTPError):
                    pass
            category = (
                Diagnostic.PROVIDER_QUOTA
                if code
                in (
                    "insufficient_quota",
                    "credit_balance_exhausted",
                    "organization_usage_limit_exceeded",
                )
                else Diagnostic.PROVIDER_RATE_LIMIT
                if code == "rate_limit_exceeded"
                else Diagnostic.PROVIDER_LIMIT
            )
        else:
            category = {
                400: Diagnostic.PROVIDER_REQUEST_REJECTED,
                401: Diagnostic.PROVIDER_AUTHENTICATION,
                403: Diagnostic.PROVIDER_PERMISSION,
                404: Diagnostic.PROVIDER_MODEL,
                422: Diagnostic.PROVIDER_REQUEST_REJECTED,
            }.get(
                status,
                Diagnostic.PROVIDER_UNAVAILABLE
                if status >= 500
                else Diagnostic.PROVIDER_REQUEST_FAILED,
            )
        return HarnessError(category.value)

    def decode(self, body: bytes | bytearray) -> ModelCall:
        """Exactly one function call from a completed response of the pinned model."""
        try:
            data = json.loads(body, object_pairs_hook=_unique_keys)
            model, status, output = data["model"], data["status"], data["output"]
            if not isinstance(model, str) or not isinstance(status, str):
                raise ValueError
            if model != self.model_id:
                raise HarnessError(Diagnostic.PROVIDER_MODEL_MISMATCH.value)
            if not isinstance(output, list):
                raise ValueError
            if status != "completed":
                raise HarnessError(Diagnostic.PROVIDER_RESPONSE_INCOMPLETE.value)
            calls = [item for item in output if item["type"] == "function_call"]
            types = {item["type"] for item in output}
            if not types <= {"function_call", "reasoning", "message"}:
                raise ValueError
            if not calls:
                raise HarnessError(Diagnostic.PROVIDER_NO_TOOL_CALL.value)
            if len(calls) > 1:
                raise HarnessError(Diagnostic.PROVIDER_MULTIPLE_TOOL_CALLS.value)
            if "message" in types:
                raise ValueError
            return ModelCall(
                name=calls[0]["name"],
                arguments=calls[0]["arguments"],
                input_tokens=data["usage"]["input_tokens"],
                output_tokens=data["usage"]["output_tokens"],
            )
        except (AttributeError, KeyError, IndexError, RecursionError, TypeError, ValueError):
            raise HarnessError(Diagnostic.PROVIDER_RESPONSE_INVALID.value) from None

    def check_request(
        self, system: str, history: list[JsonObject], tools: list[JsonObject]
    ) -> None:
        """Refuse a request that could exceed the reservation. BudgetedModel calls this first."""
        size = len(json.dumps(self.payload(system, history, tools)).encode())
        if size + _FRAMING_TOKENS > self.pricing.max_input_tokens:
            raise HarnessError("model_request_too_large")

    async def call(
        self, system: str, history: list[JsonObject], tools: list[JsonObject]
    ) -> ModelCall:
        self.check_request(system, history, tools)
        return await super().call(system, history, tools)
