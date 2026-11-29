"""Build a single-destination relay policy for reviewable host provisioning."""

from ipaddress import IPv4Address

PROXYD = "/usr/lib/systemd/systemd-socket-proxyd"
FIXTURE_HOST = "127.0.0.1"
FIXTURE_PORT = 19443


def fixture_relay_command(port: int) -> list[str]:
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("invalid_relay_port")
    return [
        PROXYD,
        "--connections-max=1",
        "--exit-idle-time=10s",
        f"{FIXTURE_HOST}:{port}",
    ]


def fixture_relay_policy(uid: int) -> str:
    return _policy(uid, IPv4Address(FIXTURE_HOST), FIXTURE_PORT)


def provider_relay_policy(uid: int, reviewed_address: str) -> str:
    """Render policy for one operator-pinned IPv4 address and HTTPS port."""
    address = IPv4Address(reviewed_address)
    if not address.is_global or address.is_multicast or address.is_reserved:
        raise ValueError("nonpublic_provider_address")
    return _policy(uid, address, 443)


def _policy(uid: int, address: IPv4Address, port: int) -> str:
    if type(uid) is not int or not 1 <= uid < 4294967295:
        raise ValueError("invalid_relay_uid")
    return (
        "create table inet qa_provider_preflight\n"
        "add chain inet qa_provider_preflight output "
        "{ type filter hook output priority filter; policy accept; }\n"
        f"add rule inet qa_provider_preflight output meta skuid {uid} "
        f"ip daddr {address} tcp dport {port} counter accept\n"
        f"add rule inet qa_provider_preflight output meta skuid {uid} counter reject\n"
    )
