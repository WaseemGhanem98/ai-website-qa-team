import json
import socket
import ssl
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

import httpx
import pytest

from scripts.offline_broker_boundary import _make_certificate
from src.control_plane.provider_relay import fixture_relay_command, fixture_relay_policy
from src.control_plane.usage_receipt import UsageScope
from src.harnesses.openai_receipt import attest_completion
from tests.control_plane.test_provider_usage_receipt import held  # noqa: F401

PROXYD = Path("/usr/lib/systemd/systemd-socket-proxyd")
ACTIVATE = Path("/usr/bin/systemd-socket-activate")


def test_fixture_policy_denies_every_other_destination_for_the_relay_uid():
    policy = fixture_relay_policy(64055)
    assert policy.splitlines() == [
        "create table inet qa_provider_preflight",
        "add chain inet qa_provider_preflight output "
        "{ type filter hook output priority filter; policy accept; }",
        "add rule inet qa_provider_preflight output meta skuid 64055 "
        "ip daddr 127.0.0.1 tcp dport 19443 counter accept",
        "add rule inet qa_provider_preflight output meta skuid 64055 counter reject",
    ]
    for uid in (0, -1, True, "1000; flush ruleset"):
        with pytest.raises(ValueError, match="invalid_relay_uid"):
            fixture_relay_policy(uid)


@pytest.mark.skipif(not (PROXYD.exists() and ACTIVATE.exists()), reason="systemd relay unavailable")
def test_fixed_relay_settles_tls_usage_and_preserves_other_holds(held):  # noqa: F811
    ledger, account, expected, other = held
    with (
        TemporaryDirectory(prefix="qa-relay-") as scratch,
        socket.socket() as allowed,
        socket.socket() as denied,
        ThreadPoolExecutor(max_workers=1) as server,
    ):
        root = Path(scratch)
        cert, key = _make_certificate(root, "relay", "broker-fixture.invalid")
        server_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server_tls.load_cert_chain(cert, key)
        for listener in (allowed, denied):
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(4)
        endpoint = root / "relay.sock"

        def respond():
            with allowed.accept()[0] as incoming:
                with server_tls.wrap_socket(incoming, server_side=True) as secure:
                    with secure.makefile("rb") as request:
                        assert request.readline(128) == b"POST /v1/chat/completions HTTP/1.1\r\n"
                        headers = {}
                        while (line := request.readline(512)) != b"\r\n":
                            name, value = line.decode("ascii").split(":", 1)
                            headers[name.lower()] = value.strip()
                        assert headers["x-client-request-id"] == expected.reservation
                        assert json.loads(request.read(int(headers["content-length"]))) == {
                            "model": expected.model
                        }
                        body = b'{"model":"synthetic","usage":{"prompt_tokens":4,"completion_tokens":2}}'
                        secure.sendall(
                            b"HTTP/1.1 200 OK\r\nx-request-id: req-fixture\r\n"
                            + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                            + body
                        )

        received = server.submit(respond)
        relay = subprocess.Popen(
            [
                str(ACTIVATE),
                "--listen",
                str(endpoint),
                *fixture_relay_command(allowed.getsockname()[1]),
            ],
            env={},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = monotonic() + 3
            while not endpoint.exists():
                if relay.poll() is not None or monotonic() > deadline:
                    pytest.fail("fixed relay listener did not start")
                sleep(0.01)
            endpoint_url = "https://broker-fixture.invalid/v1/chat/completions"
            context = ssl.create_default_context(cafile=cert)
            transport = httpx.HTTPTransport(uds=str(endpoint), verify=context, retries=0)
            with httpx.Client(
                transport=transport, trust_env=False, follow_redirects=False
            ) as client:
                response = client.post(
                    endpoint_url,
                    json={"model": expected.model},
                    headers={"X-Client-Request-Id": expected.reservation},
                )
            received.result(timeout=1)
            identity = asdict(expected)
            for field in ("upstream_id", "input_tokens", "output_tokens"):
                identity.pop(field)
            signing_key = b"temporary-synthetic-relay-attestation"
            receipt, tag = attest_completion(
                response, scope=UsageScope(**identity), endpoint=endpoint_url, key=signing_key
            )
            assert (
                ledger.settle_broker_receipt(
                    expected.reservation,
                    receipt,
                    tag=tag,
                    key=signing_key,
                    project=expected.project,
                )
                == 10
            )
            assert ledger.state(other) == "uncertain"
            assert ledger.totals(account) == (55, 55)
            denied.setblocking(False)
            with pytest.raises(BlockingIOError):
                denied.accept()
        finally:
            relay.terminate()
            relay.wait(timeout=5)
