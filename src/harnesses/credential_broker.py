"""Separate credential process for the local synthetic relay acceptance path."""

import argparse
import asyncio
import os
import socket
import ssl
import stat
from pathlib import Path
from typing import Any, cast

import httpx

from src.control_plane.budget import Account
from src.control_plane.usage_receipt import UsageScope
from src.harnesses.broker_transport import (
    BROKER_EXCHANGE_SECONDS,
    MAX_BROKER_FRAME,
    PROVIDER_REQUEST_SECONDS,
    SignedExchange,
    _read_frame,
)
from src.harnesses.contracts import HarnessError, ModelCall
from src.harnesses.openai_model import OpenAIModel, chat_payload, decode_model_reply
from src.harnesses.openai_receipt import attest_completion

FIXTURE_ENDPOINT = "https://broker-fixture.invalid/v1/chat/completions"


def _read_private(path: Path) -> bytes:
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as item:
        attrs = os.fstat(item.fileno())
        if (
            not stat.S_ISREG(attrs.st_mode)
            or attrs.st_uid != os.getuid()
            or attrs.st_mode & 0o077
            or not 1 <= attrs.st_size <= 256
        ):
            raise ValueError("broker_private_credential_permissions")
        return item.read(257)


def _read_credential(path: Path) -> str:
    """The provider credential: one printable ASCII token, with no whitespace."""
    raw = _read_private(path)
    if not all(0x21 <= byte <= 0x7E for byte in raw):
        # Never echo the file: it holds the credential.
        raise ValueError("broker_credential_not_a_token")
    return raw.decode("ascii")


class FixtureCredentialBroker:
    def __init__(
        self,
        *,
        credential: str,
        key: bytes,
        supervisor_uid: int,
        account: Account,
        project: str,
        relay: Path,
        ca: Path,
    ):
        if not credential.startswith("qa-synthetic-") or not account.run:
            raise ValueError("synthetic_credential_required")
        if supervisor_uid <= 0:
            raise ValueError("broker_supervisor_must_be_unprivileged")
        self._credential = credential
        self._key = key
        self._supervisor_uid = supervisor_uid
        self._account = account
        self._project = project
        self._relay = relay
        self._tls = ssl.create_default_context(cafile=ca)
        self._busy = False

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        # Reject excess concurrent or pipelined work. There is one authorized Cart attempt.
        if self._busy:
            writer.close()
            return
        self._busy = True
        try:
            async with asyncio.timeout(BROKER_EXCHANGE_SECONDS):
                exchange = SignedExchange(self._key, self._supervisor_uid)
                await exchange.challenge(reader, writer)
                request = exchange.verify_request(await _read_frame(reader))
                scope = UsageScope(**cast(dict[str, Any], request.scope))
                rates = OpenAIModel.rate_card
                if (
                    (scope.tenant, scope.job, scope.run)
                    != (self._account.tenant, self._account.job, self._account.run)
                    or scope.attempt != 1
                    or scope.project != self._project
                    or (scope.provider, scope.model, scope.rate_version)
                    != (rates.provider, rates.model, rates.version)
                ):
                    return
                payload = chat_payload(request.system, request.history, request.tools)
                if self._credential in str(payload):
                    return
                transport = httpx.AsyncHTTPTransport(
                    uds=str(self._relay), verify=self._tls, retries=0
                )
                async with (
                    httpx.AsyncClient(
                        timeout=PROVIDER_REQUEST_SECONDS,
                        follow_redirects=False,
                        trust_env=False,
                        transport=transport,
                    ) as client,
                    client.stream(
                        "POST",
                        FIXTURE_ENDPOINT,
                        json=payload,
                        headers={
                            "Authorization": f"Bearer {self._credential}",
                            "X-Client-Request-Id": scope.reservation,
                        },
                    ) as response,
                ):
                    body = bytearray()
                    async for chunk in response.aiter_bytes(chunk_size=8192):
                        body.extend(chunk)
                        if len(body) > 65536:
                            return
                    evidence = httpx.Response(
                        response.status_code,
                        headers=response.headers.raw,
                        content=bytes(body),
                        request=response.request,
                    )
                    receipt, tag = attest_completion(
                        evidence, scope=scope, endpoint=FIXTURE_ENDPOINT, key=self._key
                    )
                    call: ModelCall | None
                    try:
                        call = decode_model_reply(body)
                    except HarnessError:
                        call = None
                    if call is not None and self._credential in call.model_dump_json():
                        call = None
                    await exchange.reply(writer, call, receipt, tag)
        except (
            TimeoutError,
            ValueError,
            TypeError,
            RuntimeError,
            OSError,
            httpx.HTTPError,
            HarnessError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
        ):
            # A closed channel yields a retained hold. Never send raw exceptions to the supervisor.
            pass
        finally:
            self._busy = False
            writer.close()


def _systemd_listener() -> socket.socket:
    if (
        os.environ.pop("LISTEN_PID", None) != str(os.getpid())
        or os.environ.pop("LISTEN_FDS", None) != "1"
    ):
        raise ValueError("broker_socket_activation_required")
    listener = socket.socket(fileno=3)
    if (
        listener.family != socket.AF_UNIX
        or listener.type != socket.SOCK_STREAM
        or not listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
    ):
        listener.close()
        raise ValueError("invalid_broker_listener")
    listener.set_inheritable(False)
    return listener


async def _run(args: argparse.Namespace) -> None:
    broker = FixtureCredentialBroker(
        key=_read_private(args.key),
        credential=_read_credential(args.credential),
        supervisor_uid=args.supervisor_uid,
        account=Account(args.tenant, args.job, args.run),
        project=args.project,
        relay=args.relay,
        ca=args.ca,
    )
    with _systemd_listener() as listener:
        server = await asyncio.start_unix_server(
            broker.handle, sock=listener, limit=MAX_BROKER_FRAME
        )
        async with server:
            await server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--systemd-socket", action="store_true", required=True)
    for name in ("key", "credential", "relay", "ca"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    for name in ("tenant", "job", "run", "project"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--supervisor-uid", type=int, required=True)
    asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    main()
