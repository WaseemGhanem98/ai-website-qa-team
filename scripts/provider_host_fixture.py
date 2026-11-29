"""Stage and exercise only the local, synthetic provider-host acceptance lease."""

import argparse
import os
import secrets
import selectors
import socket
import ssl
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from scripts.offline_broker_boundary import _make_certificate
from src.control_plane.provider_relay import FIXTURE_HOST, FIXTURE_PORT, fixture_relay_policy

_DENIED_PORT = 19444


def _serve_denied(tcp: socket.socket, udp: socket.socket) -> None:
    with selectors.DefaultSelector() as selector:
        selector.register(tcp, selectors.EVENT_READ, "tcp")
        selector.register(udp, selectors.EVENT_READ, "udp")
        while ready := selector.select(timeout=180):
            for key, _ in ready:
                if key.data == "tcp":
                    tcp.accept()[0].close()
                    print("denied-port-hit", flush=True)
                else:
                    udp.recvfrom(64)
                    print("denied-udp-hit", flush=True)


def _serve(directory: Path) -> None:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    cert, key = _make_certificate(directory, "fixture", "broker-fixture.invalid")
    context.load_cert_chain(cert, key)
    marker = secrets.token_hex(24).encode("ascii")
    token_fd = os.open(directory / "fixture-token", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(token_fd, "wb") as token:
        token.write(marker)
    with (
        socket.socket() as allowed,
        socket.socket() as denied,
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as denied_udp,
        ThreadPoolExecutor(1) as pool,
    ):
        for listener, port in ((allowed, FIXTURE_PORT), (denied, _DENIED_PORT)):
            listener.bind((FIXTURE_HOST, port))
            listener.listen()
            listener.settimeout(180)
        denied_udp.bind((FIXTURE_HOST, _DENIED_PORT))
        probe = pool.submit(_serve_denied, denied, denied_udp)
        print("fixture-ready", flush=True)
        while not probe.done():
            conn, _ = allowed.accept()
            with conn:
                conn.settimeout(3)
                print("allowed-port-hit", flush=True)
                try:
                    with context.wrap_socket(conn, server_side=True) as tls:
                        with tls.makefile("rb") as stream:
                            if stream.readline(64) == b"qa-fixture:" + marker + b"\n":
                                tls.sendall(b"qa-fixture-ok\n")
                                print("authenticated-tls-fixture", flush=True)
                except (ssl.SSLError, TimeoutError):
                    continue


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="mode", required=True)
    policy = sub.add_parser("policy")
    policy.add_argument("uid", type=int)
    serve = sub.add_parser("serve")
    serve.add_argument("directory", type=Path)
    args = parser.parse_args()
    if args.mode == "policy":
        print(fixture_relay_policy(args.uid), end="")
    else:
        _serve(args.directory)


if __name__ == "__main__":
    main()
