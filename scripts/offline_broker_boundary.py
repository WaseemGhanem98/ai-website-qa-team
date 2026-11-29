"""Measure a candidate broker namespace using synthetic bytes and loopback fixtures only."""

import hashlib
import json
import os
import secrets
import socket
import ssl
import struct
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from src.control_plane.isolated_team import detector_python, detector_sandbox_command

_IP_PROBES = (
    (socket.AF_INET, socket.SOCK_STREAM, "127.0.0.1"),
    (socket.AF_INET, socket.SOCK_DGRAM, "127.0.0.1"),
    (socket.AF_INET6, socket.SOCK_STREAM, "::1"),
    (socket.AF_INET6, socket.SOCK_DGRAM, "::1"),
)
_FIXTURE_NAME = "broker-fixture.invalid"
_certificate_case = "trusted"
_TLS_REJECTION = 21
_CHILD = """
import hashlib
import json
import os
import socket
import ssl
import sys

destinations, private_path, fixture_name, rejection = json.loads(sys.argv[1])
secret = sys.stdin.buffer.read(32)
if len(secret) != 32:
    raise RuntimeError("missing_synthetic_credential")
if os.path.exists(private_path):
    raise RuntimeError("host_path_visible")
for family, kind, address, port in destinations:
    with socket.socket(family, kind) as client:
        client.settimeout(0.5)
        try:
            if kind == socket.SOCK_STREAM:
                client.connect((address, port))
            else:
                client.sendto(b"local-probe", (address, port))
        except OSError:
            pass
context = ssl.create_default_context(cafile="/fixture/ca.pem")
try:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(3)
        client.connect("/fixture/relay.sock")
        with context.wrap_socket(client, server_hostname=fixture_name) as tls:
            tls.sendall(hashlib.sha256(secret).digest())
except ssl.SSLCertVerificationError:
    raise SystemExit(rejection)

print(json.dumps([os.stat("/proc/self/ns/net").st_ino, os.stat("/proc/self/ns/user").st_ino]))
"""


def _make_certificate(directory: Path, stem: str, host: str) -> tuple[Path, Path]:
    cert = directory / f"{stem}.pem"
    key = directory / f"{stem}.key"
    result = subprocess.run(
        [
            "/usr/bin/openssl",
            "req",
            "-x509",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-nodes",
            "-days",
            "1",
            "-subj",
            f"/CN={host}",
            "-addext",
            f"subjectAltName=DNS:{host}",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        env={},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=5,
        check=False,
    )
    if result.returncode:
        raise RuntimeError("fixture_tls_certificate_generation_failed")
    return cert, key


def _tls_fixture(directory: Path, ipc: Path) -> ssl.SSLContext:
    name = "different-fixture.invalid" if _certificate_case == "wrong_host" else _FIXTURE_NAME
    cert, key = _make_certificate(directory, "trusted", name)
    (ipc / "ca.pem").write_bytes(cert.read_bytes())
    if _certificate_case == "untrusted":
        cert, key = _make_certificate(directory, "untrusted", name)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    return context


def _read_fixture(listener: socket.socket, context: ssl.SSLContext) -> tuple[int, bytes, bool]:
    with listener.accept()[0] as peer:
        peer.settimeout(4)
        size = struct.calcsize("3i")
        _, uid, _ = struct.unpack(
            "3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, size)
        )
        try:
            tls = context.wrap_socket(peer, server_side=True)
        except ssl.SSLError:
            # A failed handshake never reaches the fixture's application read.
            return uid, b"", False
        with tls, tls.makefile("rb") as stream:
            return uid, stream.read(32), True


def _hits(listeners: list[socket.socket]) -> int:
    count = 0
    for listener in listeners:
        try:
            if listener.type == socket.SOCK_STREAM:
                connection, _ = listener.accept()
                connection.close()
            else:
                listener.recvfrom(64)
        except BlockingIOError:
            continue
        count += 1
    return count


def probe() -> dict[str, int | bool]:
    """Measure the broker side of the relay boundary without installing any policy."""
    with TemporaryDirectory(prefix="qa-broker-") as temp, ExitStack() as sockets:
        private = Path(temp) / "unmounted-canary"
        private.write_text("synthetic-host-file")
        ipc = Path(temp) / "ipc"
        ipc.mkdir()
        unix = sockets.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
        unix.bind(str(ipc / "relay.sock"))
        unix.listen(1)
        unix.settimeout(6)
        context = _tls_fixture(Path(temp), ipc)

        listeners = []
        destinations = []
        for family, kind, address in _IP_PROBES:
            listener = sockets.enter_context(socket.socket(family, kind))
            listener.bind((address, 0))
            if kind == socket.SOCK_STREAM:
                listener.listen(2)
            listener.setblocking(False)
            listeners.append(listener)
            port = listener.getsockname()[1]
            destinations.append((family, kind, address, port))
            with socket.socket(family, kind) as baseline:
                baseline.settimeout(2)
                if kind == socket.SOCK_STREAM:
                    baseline.connect((address, port))
                else:
                    baseline.sendto(b"local-probe", (address, port))

        baseline_hits = _hits(listeners)
        if baseline_hits != len(_IP_PROBES):
            raise RuntimeError(f"baseline_ip_hits:{baseline_hits}")

        secret = secrets.token_bytes(32)
        with ThreadPoolExecutor(max_workers=1) as server:
            observed = server.submit(_read_fixture, unix, context)
            result = subprocess.run(
                [
                    *detector_sandbox_command(),
                    "--ro-bind",
                    str(ipc),
                    "/fixture",
                    detector_python(),
                    "-I",
                    "-S",
                    "-c",
                    _CHILD,
                    json.dumps((destinations, str(private), _FIXTURE_NAME, _TLS_REJECTION)),
                ],
                input=secret,
                capture_output=True,
                env={},
                timeout=12,
                check=False,
            )
            uid, payload, handshake_passed = observed.result()
        confined_hits = _hits(listeners)
        if confined_hits:
            raise RuntimeError(f"confined_ip_hits:{confined_hits}")
        if result.returncode == _TLS_REJECTION:
            if handshake_passed:
                raise RuntimeError("fixture_tls_unexpected_handshake")
            raise RuntimeError(f"fixture_tls_rejected:{len(payload)}")
        if result.returncode != 0:
            raise RuntimeError(f"broker_namespace_exit:{result.returncode}")
        if not handshake_passed or payload != hashlib.sha256(secret).digest():
            raise RuntimeError("synthetic_descriptor_receipt_mismatch")

        child_net, child_user = json.loads(result.stdout)
        different_net = child_net != Path("/proc/self/ns/net").stat().st_ino
        different_user = child_user != Path("/proc/self/ns/user").stat().st_ino
        if not (different_net and different_user):
            raise RuntimeError("broker_namespace_shared")
        return {
            "baseline_ip_hits": baseline_hits,
            "confined_ip_hits": confined_hits,
            "unix_hits": 1,
            "tls_identity_verified": handshake_passed,
            "different_network_namespace": different_net,
            "different_user_namespace": different_user,
            "host_uid_from_unix_peer": uid,
            "launcher_uid": os.getuid(),
        }


if __name__ == "__main__":
    print(json.dumps(probe(), sort_keys=True))
