import asyncio
import json
import os
import sys
from dataclasses import asdict

import pytest

from src.control_plane.usage_receipt import UsageScope
from src.harnesses.broker_transport import SignedExchange, _read_frame
from tests.control_plane.test_provider_usage_receipt import held  # noqa: F401

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux Unix peer identity required")

_KEY = b"only-for-broker-ipc-fixture-tests"


async def test_signed_exchange_authenticates_scope_and_rejects_replay(tmp_path, held):  # noqa: F811
    _, _, receipt, _ = held
    scope = asdict(receipt)
    for field in ("upstream_id", "input_tokens", "output_tokens"):
        scope.pop(field)
    scope = UsageScope(**scope)
    saved = []

    async def handler(reader, writer):
        try:
            exchange = SignedExchange(_KEY, os.getuid())
            await exchange.challenge(reader, writer)
            raw = await _read_frame(reader)
            saved.append(exchange.verify_request(raw))
        except ValueError:
            saved.append("denied")
        finally:
            writer.close()
            await writer.wait_closed()

    socket = tmp_path / "s.sock"
    async with await asyncio.start_unix_server(handler, path=socket):
        reader, writer = await asyncio.open_unix_connection(socket)
        exchange = SignedExchange(_KEY, os.getuid())
        request = await exchange.request(
            reader, writer, scope, system="objective", history=[], tools=[]
        )
        await reader.read()
        writer.close()
        await writer.wait_closed()
        reader, writer = await asyncio.open_unix_connection(socket)
        writer.write(json.dumps("a" * 64).encode() + b"\n")
        await writer.drain()
        await _read_frame(reader)
        writer.write(request)
        await writer.drain()
        await reader.read()
        writer.close()
        await writer.wait_closed()
    assert saved[0].scope == asdict(scope)
    assert saved[1] == "denied"


async def test_wrong_unix_peer_gets_no_challenge(tmp_path):
    rejected = asyncio.Event()

    async def handler(reader, writer):
        try:
            await SignedExchange(_KEY, os.getuid() + 1).challenge(reader, writer)
        except ValueError as error:
            assert str(error) == "broker_peer_denied"
            rejected.set()
        finally:
            writer.close()
            await writer.wait_closed()

    socket = tmp_path / "replay.sock"
    async with await asyncio.start_unix_server(handler, path=socket):
        reader, writer = await asyncio.open_unix_connection(socket)
        try:
            async with asyncio.timeout(2):
                assert await reader.read() == b""
                await rejected.wait()
        finally:
            writer.close()
            await writer.wait_closed()


async def test_lease_fence_denial_sends_no_request_bytes(tmp_path, held):  # noqa: F811
    _, _, receipt, _ = held
    fields = asdict(receipt)
    for field in ("upstream_id", "input_tokens", "output_tokens"):
        fields.pop(field)
    scope = UsageScope(**fields)
    observed = []

    async def handler(reader, writer):
        try:
            await SignedExchange(_KEY, os.getuid()).challenge(reader, writer)
            observed.append(await reader.read())
        finally:
            writer.close()

    def denied():
        raise ValueError("attempt_inactive")

    socket = tmp_path / "denied.sock"
    async with await asyncio.start_unix_server(handler, path=socket):
        reader, writer = await asyncio.open_unix_connection(socket)
        try:
            await SignedExchange(_KEY, os.getuid()).request(
                reader, writer, scope, system="objective", history=[], tools=[], before_write=denied
            )
        except ValueError as error:
            assert str(error) == "attempt_inactive"
        else:
            raise AssertionError("request bypassed the lease fence")
        finally:
            writer.close()
            await writer.wait_closed()
        await reader.read()
    assert observed == [b""]


async def test_same_uid_listener_without_key_cannot_read_scope(tmp_path, held):  # noqa: F811
    _, _, receipt, _ = held
    fields = asdict(receipt)
    for field in ("upstream_id", "input_tokens", "output_tokens"):
        fields.pop(field)
    scope = UsageScope(**fields)
    finished = asyncio.Event()
    observed = []

    async def handler(reader, writer):
        try:
            await SignedExchange(b"x" * 32, os.getuid()).challenge(reader, writer)
            observed.append(await reader.read())
        finally:
            writer.close()
            finished.set()

    socket = tmp_path / "impostor.sock"
    async with await asyncio.start_unix_server(handler, path=socket):
        reader, writer = await asyncio.open_unix_connection(socket)
        try:
            await SignedExchange(_KEY, os.getuid()).request(
                reader, writer, scope, system="objective", history=[], tools=[]
            )
        except ValueError as error:
            assert str(error) == "invalid_broker_challenge"
        else:
            raise AssertionError("impostor broker could read Cart data")
        finally:
            writer.close()
            await writer.wait_closed()
        async with asyncio.timeout(2):
            await finished.wait()
    assert observed == [b""]
