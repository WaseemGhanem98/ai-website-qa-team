import socket
import ssl
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

import pytest

from scripts.offline_broker_boundary import _make_certificate
from src.control_plane.provider_relay import fixture_relay_command, fixture_relay_policy

PROXYD = Path("/usr/lib/systemd/systemd-socket-proxyd")
ACTIVATE = Path("/usr/bin/systemd-socket-activate")


def test_fixture_policy_denies_every_other_destination_for_the_relay_uid():
    policy = fixture_relay_policy(64055)
    assert policy.splitlines() == [
        "table inet qa_provider_preflight {",
        "  chain output {",
        "    type filter hook output priority filter; policy accept;",
        "    meta skuid 64055 ip daddr 127.0.0.1 tcp dport 19443 counter accept",
        "    meta skuid 64055 counter reject",
        "  }",
        "}",
    ]
    for uid in (0, -1, True, "1000; flush ruleset"):
        with pytest.raises(ValueError, match="invalid_relay_uid"):
            fixture_relay_policy(uid)


@pytest.mark.skipif(not (PROXYD.exists() and ACTIVATE.exists()), reason="systemd relay unavailable")
def test_fixed_relay_splices_tls_and_other_listener_receives_no_traffic():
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
                    body = secure.recv(32)
                    secure.sendall(b"fixture usage")
                    return body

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
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                conn.settimeout(3)
                conn.connect(str(endpoint))
                client_tls = ssl.create_default_context(cafile=cert)
                with client_tls.wrap_socket(
                    conn, server_hostname="broker-fixture.invalid"
                ) as secure:
                    secure.sendall(b"fixture request")
                    assert secure.recv(32) == b"fixture usage"
            assert received.result(timeout=1) == b"fixture request"
            denied.setblocking(False)
            with pytest.raises(BlockingIOError):
                denied.accept()
        finally:
            relay.terminate()
            relay.wait(timeout=5)
