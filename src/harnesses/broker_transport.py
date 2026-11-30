"""Single-exchange, mutually authenticated Unix IPC for the trusted broker."""

import asyncio
import hmac
import json
import re
import secrets
import socket
import struct
import sys
from collections.abc import Callable
from dataclasses import asdict

from pydantic import BaseModel, ConfigDict

from src.control_plane.usage_receipt import UsageReceipt, UsageScope
from src.harnesses.agent import _unique_keys
from src.harnesses.contracts import JsonObject, ModelCall

MAX_BROKER_FRAME = 262144
# The broker gives up well before the supervisor, so a charged reply is never sent to a
# supervisor that has already stopped waiting. The supervisor stays within the 15 s
# per-request ceiling that ModelRunPolicy lets an approval grant.
SUPERVISOR_EXCHANGE_SECONDS = 15.0
BROKER_EXCHANGE_SECONDS = 12.0
PROVIDER_REQUEST_SECONDS = 11.0


class BrokerRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    scope: dict[str, str | int]
    system: str
    history: list[JsonObject]
    tools: list[JsonObject]


class BrokerResponse(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    call: ModelCall | None
    receipt: dict[str, str | int]
    tag: str


async def _read_frame(reader: asyncio.StreamReader) -> bytes:
    raw = await reader.readuntil(b"\n")
    if len(raw) > MAX_BROKER_FRAME:
        raise ValueError("broker_frame_too_large")
    return raw


def _json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


class SignedExchange:
    def __init__(self, key: bytes, peer_uid: int):
        if len(key) < 32 or type(peer_uid) is not int or peer_uid < 0:
            raise ValueError("invalid_broker_peer_policy")
        self._key = key
        self._peer_uid = peer_uid
        self._nonce: str | None = None

    def _check_peer(self, writer: asyncio.StreamWriter) -> None:
        if sys.platform != "linux":
            # Only Linux reports the peer's uid (SO_PEERCRED); without it, refuse the exchange.
            raise ValueError("broker_peer_identity_unavailable")
        sock = writer.get_extra_info("socket")
        size = struct.calcsize("3i")
        _, uid, _ = struct.unpack(
            "3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, size)
        )
        if uid != self._peer_uid:
            raise ValueError("broker_peer_denied")

    async def challenge(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._check_peer(writer)
        hello = json.loads(await _read_frame(reader))
        if not isinstance(hello, str) or not re.fullmatch(r"[0-9a-f]{64}", hello):
            raise ValueError("invalid_broker_hello")
        self._nonce = secrets.token_hex(32)
        tag = self._tag("challenge", self._nonce, hello)
        writer.write(_json({"nonce": self._nonce, "tag": tag}) + b"\n")
        await writer.drain()

    def _tag(self, role: str, nonce: str, payload: object) -> str:
        return hmac.digest(
            self._key, _json(["qa-broker-ipc-v1", role, nonce, payload]), "sha256"
        ).hex()

    def _encode(self, role: str, nonce: str, payload: JsonObject) -> bytes:
        frame = _json({"payload": payload, "tag": self._tag(role, nonce, payload)}) + b"\n"
        if len(frame) > MAX_BROKER_FRAME:
            raise ValueError("broker_frame_too_large")
        return frame

    def _decode(self, role: str, nonce: str, raw: bytes) -> JsonObject:
        value = json.loads(raw, object_pairs_hook=_unique_keys)
        if not isinstance(value, dict) or set(value) != {"payload", "tag"}:
            raise ValueError("invalid_broker_frame")
        payload, tag = value["payload"], value["tag"]
        if (
            not isinstance(payload, dict)
            or not isinstance(tag, str)
            or not re.fullmatch(r"[0-9a-f]{64}", tag)
            or not hmac.compare_digest(self._tag(role, nonce, payload), tag)
        ):
            raise ValueError("invalid_broker_authentication")
        return payload

    async def request(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        scope: UsageScope,
        *,
        system: str,
        history: list[JsonObject],
        tools: list[JsonObject],
        before_write: Callable[[], None] | None = None,
    ) -> bytes:
        self._check_peer(writer)
        hello = secrets.token_hex(32)
        writer.write(_json(hello) + b"\n")
        await writer.drain()
        challenge = json.loads(await _read_frame(reader), object_pairs_hook=_unique_keys)
        if not isinstance(challenge, dict) or set(challenge) != {"nonce", "tag"}:
            raise ValueError("invalid_broker_challenge")
        nonce, tag = challenge["nonce"], challenge["tag"]
        if (
            not isinstance(nonce, str)
            or not re.fullmatch(r"[0-9a-f]{64}", nonce)
            or not isinstance(tag, str)
            or not re.fullmatch(r"[0-9a-f]{64}", tag)
            or not hmac.compare_digest(self._tag("challenge", nonce, hello), tag)
        ):
            raise ValueError("invalid_broker_challenge")
        self._nonce = nonce
        frame = self._encode(
            "request",
            nonce,
            {"scope": asdict(scope), "system": system, "history": history, "tools": tools},
        )
        if before_write is not None:
            before_write()
        writer.write(frame)
        await writer.drain()
        return frame

    def verify_request(self, raw: bytes) -> BrokerRequest:
        if self._nonce is None:
            raise ValueError("broker_challenge_required")
        return BrokerRequest.model_validate(self._decode("request", self._nonce, raw))

    async def reply(
        self, writer: asyncio.StreamWriter, call: ModelCall | None, receipt: UsageReceipt, tag: str
    ) -> None:
        if self._nonce is None:
            raise ValueError("broker_challenge_required")
        writer.write(
            self._encode(
                "response",
                self._nonce,
                {
                    "call": call.model_dump(mode="json") if call is not None else None,
                    "receipt": asdict(receipt),
                    "tag": tag,
                },
            )
        )
        await writer.drain()

    async def response(self, reader: asyncio.StreamReader) -> BrokerResponse:
        if self._nonce is None:
            raise ValueError("broker_challenge_required")
        return BrokerResponse.model_validate(
            self._decode("response", self._nonce, await _read_frame(reader))
        )
