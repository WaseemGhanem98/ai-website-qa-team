"""Measure a candidate broker namespace using synthetic bytes and loopback fixtures only."""

import hashlib
import json
import os
import secrets
import socket
import struct
import subprocess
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
_CHILD = """
import hashlib
import json
import os
import socket
import sys

destinations, private_path = json.loads(sys.argv[1])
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
with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
    client.connect("/fixture/relay.sock")
    client.sendall(hashlib.sha256(secret).digest())
print(json.dumps([os.stat("/proc/self/ns/net").st_ino, os.stat("/proc/self/ns/user").st_ino]))
"""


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
        unix = sockets.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET))
        unix.bind(str(ipc / "relay.sock"))
        unix.listen(1)
        unix.settimeout(2)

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
                json.dumps((destinations, str(private))),
            ],
            input=secret,
            capture_output=True,
            env={},
            timeout=12,
            check=False,
        )
        confined_hits = _hits(listeners)
        if confined_hits:
            raise RuntimeError(f"confined_ip_hits:{confined_hits}")
        if result.returncode != 0:
            raise RuntimeError(f"broker_namespace_exit:{result.returncode}")

        with unix.accept()[0] as peer:
            peer.settimeout(2)
            size = struct.calcsize("3i")
            _, uid, _ = struct.unpack(
                "3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, size)
            )
            if peer.recv(33) != hashlib.sha256(secret).digest():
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
            "different_network_namespace": different_net,
            "different_user_namespace": different_user,
            "host_uid_from_unix_peer": uid,
            "launcher_uid": os.getuid(),
        }


if __name__ == "__main__":
    print(json.dumps(probe(), sort_keys=True))
