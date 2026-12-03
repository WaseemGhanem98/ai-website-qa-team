"""Opt-in live OpenAI adapter for the local AI-model detector (ADR-012).

Off unless the operator starts the app with `./start.sh --ai-model`. It differs from the
mock-only `OpenAIModel` in three ways:

* it sends to the real endpoint, with the key read from an owner-only file
  (never from the environment, the job or the page);
* it reserves 32k input tokens a call instead of the full 400k window, and refuses before
  sending any request whose JSON could exceed that (a token is at least one byte);
* it is a demonstration path on the operator's own machine. It is not the isolated
  production path in FIRST_MODEL_LAUNCH_READINESS.md, which still needs the provider-only
  relay and the separate credential broker.
"""

import json
import os
import stat
from pathlib import Path

import httpx

from src.harnesses.contracts import HarnessError, JsonObject, ModelCall, Pricing
from src.harnesses.openai_model import OpenAIModel, chat_payload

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


def check_key_file(path: Path) -> None:
    """Fail at startup, in the process that does not need the key, if the file is unusable."""
    read_key_file(path)


class LiveOpenAIModel(OpenAIModel):
    label = "OpenAI gpt-5.4-mini"
    pricing = Pricing(
        max_input_tokens=32_000,
        max_output_tokens=OpenAIModel.pricing.max_output_tokens,
        input_microusd_per_token=OpenAIModel.pricing.input_microusd_per_token,
        output_microusd_per_token=OpenAIModel.pricing.output_microusd_per_token,
    )
    rate_card = OpenAIModel.rate_card

    def __init__(self, key_file: Path, *, transport: httpx.AsyncBaseTransport | None = None):
        # Deliberately not OpenAIModel.__init__, which only accepts a mock transport.
        # `None` is httpx's real transport; tests pass httpx.MockTransport.
        self._mock_credential = read_key_file(Path(key_file))
        self._transport = transport  # type: ignore[assignment]

    def __repr__(self) -> str:
        return f"LiveOpenAIModel({self.label})"

    async def call(
        self, system: str, history: list[JsonObject], tools: list[JsonObject]
    ) -> ModelCall:
        size = len(json.dumps(chat_payload(system, history, tools)).encode())
        if size + _FRAMING_TOKENS > self.pricing.max_input_tokens:
            raise HarnessError("model_request_too_large")
        return await super().call(system, history, tools)
