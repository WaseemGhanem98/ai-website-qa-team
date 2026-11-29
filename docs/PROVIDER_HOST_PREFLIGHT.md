# Ubuntu broker and relay acceptance

This is the **synthetic-only** administrator bundle for the intended Ubuntu host. It has no provider destination or real credential. The units are staged for this test and are left disabled at boot. The existing offline app uses different ports and services.

The system manager creates two non-login identities. Only the broker UID owns the Unix socket and receives the systemd credential. The broker can create only Unix sockets and runs in its own network namespace. The relay UID has no credential access and the installed systemd proxy has a single numeric target. The lifecycle-bound nftables policy denies all other local IP traffic from that UID, including TCP to a different port on the same address, UDP, and IPv6. Other UIDs keep the existing firewall behavior. The policy unit is the only new component with `CAP_NET_ADMIN`. The nftables transaction creates the dedicated table exclusively and fails if it already exists. Stopping the test policy removes that dedicated table. A privileged administrator should review the source before staging the copied files.

## Exact requested administrator scope

Run from the reviewed checkout. These commands require one approval covering the two service users, four systemd units, one dedicated nftables table, and their cleanup. Use a scratch VM or the intended Ubuntu host under the administrator's supervision. This procedure does not enable the units at boot.

```bash
set -eu
for account in qa-provider-broker qa-provider-relay; do
  if getent passwd "$account" || getent group "$account"; then
    printf 'Existing identity: %s\n' "$account" >&2
    exit 1
  fi
done
sudo test ! -e /opt/qa-provider-preflight
for unit in ops/provider-preflight/*.service ops/provider-preflight/*.socket; do
  sudo test ! -e "/etc/systemd/system/${unit##*/}"
done
qa_tables="$(sudo nft list tables)"
if printf '%s\n' "$qa_tables" | grep -Fxq 'table inet qa_provider_preflight'; then
  printf '%s\n' 'Unexpected preflight firewall table' >&2
  exit 1
fi
sudo useradd --system --no-create-home --shell /usr/sbin/nologin --user-group qa-provider-broker
sudo useradd --system --no-create-home --shell /usr/sbin/nologin --user-group qa-provider-relay

qa_stage="$(mktemp -d /tmp/qa-provider-host.XXXXXX)"
uv run --offline --no-sync --no-env-file python -m scripts.provider_host_fixture policy "$(id -u qa-provider-relay)" > "$qa_stage/relay.nft"
sudo install -d -m 0755 /opt/qa-provider-preflight
sudo install -m 0644 "$qa_stage/relay.nft" /opt/qa-provider-preflight/relay.nft
sudo nft --check --file /opt/qa-provider-preflight/relay.nft
sudo install -m 0644 ops/provider-preflight/broker_canary.py /opt/qa-provider-preflight/broker_canary.py
sudo install -m 0644 ops/provider-preflight/*.service ops/provider-preflight/*.socket /etc/systemd/system/
sudo systemctl daemon-reload

uv run --offline --no-sync --no-env-file python -m scripts.provider_host_fixture serve "$qa_stage" > "$qa_stage/fixture.log" 2>&1 &
qa_fixture_pid=$!
for i in $(seq 1 50); do
  if grep -q '^fixture-ready$' "$qa_stage/fixture.log"; then break; fi
  kill -0 "$qa_fixture_pid"
  sleep 0.1
done
grep -q '^fixture-ready$' "$qa_stage/fixture.log"
sudo install -m 0644 "$qa_stage/fixture.pem" /opt/qa-provider-preflight/fixture-ca.pem
sudo install -m 0600 "$qa_stage/fixture-token" /opt/qa-provider-preflight/fixture-token
sudo systemctl start qa-provider-preflight.socket
sudo systemctl start qa-broker-preflight.service
sudo journalctl --no-pager -u qa-broker-preflight.service -n 20
sudo runuser -u qa-provider-relay -- test ! -r /opt/qa-provider-preflight/fixture-token
sudo runuser -u qa-provider-relay -- test ! -w /run/qa-provider-preflight/relay.sock

python3 -I - <<'PY'
import socket
socket.create_connection(("127.0.0.1", 19444), 3).close()
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
    probe.sendto(b"fixture", ("127.0.0.1", 19444))
PY
sudo runuser -u qa-provider-relay -- /usr/bin/env -i /usr/bin/python3 -I - <<'PY'
import socket
with socket.socket(socket.AF_UNIX) as peer:
    try:
        peer.connect("/run/qa-provider-preflight/relay.sock")
    except PermissionError:
        pass
    else:
        raise SystemExit("relay UID reached the broker-only socket")
with socket.create_connection(("127.0.0.1", 19443), 3):
    pass
try:
    with socket.create_connection(("127.0.0.1", 19444), 3):
        raise SystemExit("denied destination reached")
except OSError:
    pass
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
    try:
        probe.sendto(b"fixture", ("127.0.0.1", 19444))
    except OSError:
        pass
PY
sleep 0.2
test "$(grep -c '^authenticated-tls-fixture$' "$qa_stage/fixture.log")" -eq 1
test "$(grep -c '^allowed-port-hit$' "$qa_stage/fixture.log")" -eq 2
test "$(grep -c '^denied-port-hit$' "$qa_stage/fixture.log")" -eq 1
test "$(grep -c '^denied-udp-hit$' "$qa_stage/fixture.log")" -eq 1
sudo nft list table inet qa_provider_preflight
```

Require a distinct broker UID, the authenticated TLS marker, a positive deny-listener baseline, zero additional denied TCP hits, and a reject counter for the relay probes. The allowed service port must count only the TLS case and the direct allowed control. Save sanitized counters and exit status. A failure ends the rehearsal and preserves the existing offline app.

## Cleanup

After evidence collection, or from the same shell after a failed step, stop the fixture units and remove only the assets created for this rehearsal. Do not remove pre-existing users or rules.

```bash
sudo systemctl stop qa-broker-preflight.service qa-provider-preflight.socket qa-provider-preflight.service
sudo systemctl stop qa-provider-preflight-policy.service
qa_tables="$(sudo nft list tables)"
if printf '%s\n' "$qa_tables" | grep -Fxq 'table inet qa_provider_preflight'; then
  printf '%s\n' 'Unexpected preflight firewall table' >&2
  exit 1
fi
sudo rm -f /etc/systemd/system/qa-broker-preflight.service \
  /etc/systemd/system/qa-provider-preflight.socket \
  /etc/systemd/system/qa-provider-preflight.service \
  /etc/systemd/system/qa-provider-preflight-policy.service
sudo systemctl daemon-reload
sudo rm -f /opt/qa-provider-preflight/{relay.nft,broker_canary.py,fixture-ca.pem,fixture-token}
sudo rmdir /opt/qa-provider-preflight
sudo userdel qa-provider-broker
sudo userdel qa-provider-relay
if [ -n "${qa_fixture_pid:-}" ]; then kill "$qa_fixture_pid" 2>/dev/null || true; fi
```

## Next security gates

After the synthetic administrator trial, review a separately staged production relay pinned to one verified provider address and TCP 443. The broker must verify the approved hostname independently over end-to-end TLS. A provider address change fails closed pending review and an explicit policy update. Give broker and supervisor only the key used to authenticate a request-level usage receipt, distinct from the provider credential delivered exclusively to the broker. The receipt attests the trusted broker's authenticated upstream response. It is not provider invoice evidence. Reserve before upstream activity, verify the receipt against the expected reservation and project, and retain the full hold on ambiguity. Wire those controls into the isolated Cart supervisor before asking to approve any exact paid experiment. The [Cart experiment profile](FIRST_MODEL_EXPERIMENT_PROPOSAL.md) remains gated.
