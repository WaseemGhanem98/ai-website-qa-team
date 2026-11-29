"""Run under the dedicated fixture broker UID and send only a synthetic marker."""

import os
import pwd
import socket
import ssl
from pathlib import Path

RELAY = "/run/qa-provider-preflight/relay.sock"
CA = "/opt/qa-provider-preflight/fixture-ca.pem"
FIXTURE_NAME = "broker-fixture.invalid"


def main() -> None:
    uid = pwd.getpwnam("qa-provider-broker").pw_uid
    relay_uid = pwd.getpwnam("qa-provider-relay").pw_uid
    if os.getuid() != uid or not uid or uid == relay_uid:
        raise RuntimeError("broker_fixture_identity_mismatch")
    if Path(RELAY).stat().st_uid != uid:
        raise RuntimeError("broker_fixture_socket_owner_mismatch")
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            candidate = socket.socket(family)
        except OSError:
            continue
        candidate.close()
        raise RuntimeError("broker_direct_ip_socket_available")
    credential = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "fixture-token"
    marker = credential.read_bytes()
    if len(marker) != 48:
        raise RuntimeError("broker_fixture_credential_invalid")
    context = ssl.create_default_context(cafile=CA)
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(3)
        client.connect(RELAY)
        with context.wrap_socket(client, server_hostname=FIXTURE_NAME) as tls:
            tls.sendall(b"qa-fixture:" + marker + b"\n")
            with tls.makefile("rb") as response:
                if response.readline(64) != b"qa-fixture-ok\n":
                    raise RuntimeError("broker_fixture_tls_reply_mismatch")
    print(f"Broker fixture TLS verified for dedicated UID {uid}")


if __name__ == "__main__":
    main()
