"""Single-call OpenAI adapter. The team harness owns tools, state and spend."""

import json

import httpx

from src.control_plane.budget import RateCard
from src.control_plane.worker_diagnostic import Diagnostic
from src.harnesses.agent import _unique_keys
from src.harnesses.budgeted_model import consume_reserved_call
from src.harnesses.contracts import HarnessError, JsonObject, ModelCall, Pricing

_MODEL = "gpt-5.4-mini-2026-03-17"
_ENDPOINT = "https://api.openai.com/v1/chat/completions"


class OpenAIModel:
    # Reserve the full published input context plus our bounded output.
    # Integer rates round above the published standard input/output prices.
    pricing = Pricing(
        max_input_tokens=400_000,
        max_output_tokens=512,
        input_microusd_per_token=1,
        output_microusd_per_token=5,
    )

    rate_card = RateCard("openai", _MODEL, "conservative-2026-11-22", 1, 5)
    endpoint = _ENDPOINT

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        mock_credential: str | None = None,
    ):
        if not isinstance(transport, httpx.MockTransport):
            raise ValueError("real_provider_disabled")
        self._mock_credential = mock_credential
        self._transport = transport

    async def call(
        self, system: str, history: list[JsonObject], tools: list[JsonObject]
    ) -> ModelCall:
        reservation = consume_reserved_call(self)
        api_key = self._mock_credential
        if not api_key:
            raise HarnessError("provider_not_configured")
        payload = self.payload(system, history, tools)
        try:
            async with (
                httpx.AsyncClient(
                    timeout=15, follow_redirects=False, trust_env=False, transport=self._transport
                ) as client,
                client.stream(
                    "POST",
                    self.endpoint,
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "X-Client-Request-Id": reservation.key,
                        # Uncompressed replies: http_failure reads only an uncompressed error
                        # envelope, and size limits then count the bytes actually received.
                        "Accept-Encoding": "identity",
                    },
                ) as response,
            ):
                request_ids = response.headers.get_list("x-request-id")
                if response.is_success or request_ids:
                    if len(request_ids) != 1:
                        raise HarnessError("invalid_provider_request_id")
                    # Retain identity if a response arrives but usable accounting does not.
                    reservation.bind_provider_request(request_ids[0])
                if not response.is_success:
                    raise await self.http_failure(response)
                body = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=8192):
                    body.extend(chunk)
                    if len(body) > 65536:
                        raise HarnessError("provider_response_too_large")
        except httpx.TimeoutException:
            raise TimeoutError("provider_timeout") from None
        except httpx.HTTPError:
            raise HarnessError("provider_request_failed") from None

        return self.decode(body)

    async def http_failure(self, response: httpx.Response) -> HarnessError:
        return HarnessError("provider_request_failed")

    def payload(
        self, system: str, history: list[JsonObject], tools: list[JsonObject]
    ) -> JsonObject:
        return chat_payload(system, history, tools)

    def decode(self, body: bytes | bytearray) -> ModelCall:
        return decode_model_reply(body)


def chat_payload(system: str, history: list[JsonObject], tools: list[JsonObject]) -> JsonObject:
    return {
        "model": _MODEL,
        "messages": [{"role": "system", "content": system}, *history],
        "tools": tools,
        "tool_choice": "required",
        "parallel_tool_calls": False,
        "max_completion_tokens": OpenAIModel.pricing.max_output_tokens,
        "service_tier": "default",
        "reasoning_effort": "none",
        "store": False,
    }


def decode_model_reply(body: bytes | bytearray) -> ModelCall:
    try:
        data = json.loads(body, object_pairs_hook=_unique_keys)
        model, choices = data["model"], data["choices"]
        if not isinstance(model, str) or not isinstance(choices, list) or len(choices) != 1:
            raise ValueError
        if model != _MODEL:
            raise HarnessError(Diagnostic.PROVIDER_MODEL_MISMATCH.value)
        choice = choices[0]
        message = choice["message"]
        reason = choice["finish_reason"]
        if not isinstance(message, dict) or not isinstance(reason, str):
            raise ValueError
        if reason in {"length", "content_filter"}:
            raise HarnessError(Diagnostic.PROVIDER_RESPONSE_INCOMPLETE.value)
        calls = message.get("tool_calls")
        if calls is None:
            calls = []
        if not isinstance(calls, list) or any(call["type"] != "function" for call in calls):
            raise ValueError
        if not calls:
            raise HarnessError(Diagnostic.PROVIDER_NO_TOOL_CALL.value)
        if len(calls) > 1:
            raise HarnessError(Diagnostic.PROVIDER_MULTIPLE_TOOL_CALLS.value)
        if reason != "tool_calls" or message.get("refusal"):
            raise ValueError
        function = calls[0]["function"]
        return ModelCall(
            name=function["name"],
            arguments=function["arguments"],
            input_tokens=data["usage"]["prompt_tokens"],
            output_tokens=data["usage"]["completion_tokens"],
        )
    except (AttributeError, KeyError, IndexError, RecursionError, TypeError, ValueError):
        raise HarnessError(Diagnostic.PROVIDER_RESPONSE_INVALID.value) from None
