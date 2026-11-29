"""Without Linux peer credentials, both ends of the broker exchange refuse before sending a byte.

`SO_PEERCRED` exists only on Linux. Elsewhere the peer's uid cannot be checked, so the exchange
must fail closed with a `ValueError` that callers already turn into `broker_response_unavailable`,
not escape as an `AttributeError`. These run only where that path is real.
"""

import asyncio
import os
import socket
import sys

import pytest

from src.control_plane.usage_receipt import UsageScope
from src.harnesses.broker_transport import SignedExchange

pytestmark = pytest.mark.skipif(
    sys.platform == "linux", reason="Linux has peer credentials; see test_broker_transport.py"
)

_KEY = b"only-for-broker-ipc-portability-tests"
_SCOPE = UsageScope(
    reservation="r" * 32,
    tenant="team-a",
    job="j" * 32,
    run="run-1",
    attempt=1,
    approval="a" * 32,
    provider="openai",
    model="gpt-fixture",
    rate_version="v1",
    project="project-fixture",
)


async def _pair() -> tuple[asyncio.StreamReader, asyncio.StreamWriter, socket.socket]:
    ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    reader, writer = await asyncio.open_unix_connection(sock=ours)
    theirs.setblocking(False)
    return reader, writer, theirs


def _nothing_sent(peer: socket.socket) -> bool:
    try:
        return peer.recv(1) == b""
    except BlockingIOError:
        return True  # no bytes waiting


async def test_broker_side_refuses_without_peer_credentials():
    reader, writer, peer = await _pair()
    try:
        with pytest.raises(ValueError, match="^broker_peer_identity_unavailable$"):
            await SignedExchange(_KEY, os.getuid()).challenge(reader, writer)
        assert _nothing_sent(peer)
    finally:
        writer.close()
        peer.close()


async def test_supervisor_side_refuses_without_peer_credentials_and_never_authorizes_send():
    reader, writer, peer = await _pair()
    authorized: list[bool] = []
    try:
        with pytest.raises(ValueError, match="^broker_peer_identity_unavailable$"):
            await SignedExchange(_KEY, os.getuid()).request(
                reader,
                writer,
                _SCOPE,
                system="objective",
                history=[],
                tools=[],
                before_write=lambda: authorized.append(True),
            )
        assert authorized == []  # the spend capability is never consumed
        assert _nothing_sent(peer)
    finally:
        writer.close()
        peer.close()
