# Credential broker boundary proposal

**Joint review required. NOT READY FOR API KEY.** This proposal starts from the mock-only Cart path in #58. It does not authorize installing host services, enabling provider transport, launching Codex or injecting credentials.

## Existing behavior and limits

`IsolatedCartWorker` creates a fixture-scoped gateway, a private Unix-socket capability and a detector namespace. `MockAttemptBroker` runs in the trusted supervisor process. It fixes the model and payload, serializes request sequence, checks the leased owner, and uses `BudgetedModel` and `BudgetLedger.reserve` before contacting the mock transport. Leased reservations are already uncertain when committed. The mock adapter rejects real transports. The broker has no independent Unix identity, secret delivery path, fixed upstream OS egress or authenticated provider receipt verifier. Its in-process mock trust assumptions do not meet the live credential boundary.

## Proposed trust boundaries

1. **Supervisor and ledger owner:** keeps the durable job, lease, approval and spend policy. Export a narrow authorization and settlement IPC service to the broker. Do not share the SQLite file or allow a broker peer to mutate job state directly. Bind the broker service principal to the one route/purpose allowed to reserve and settle. The detector and Chromium will have no mount or socket route to this service.
2. **Attempt IPC:** distribute a fresh capability scoped to tenant, run, job, attempt owner and absolute deadline. Mount only the private Unix endpoint inside the detector view. Enforce peer identity, capability, sequence, operation, bounded schema, expiry and current lease. Browser actions stay on the trusted gateway. Reserve and settle are supervisor operations. Workers cannot choose provider, endpoint, headers, model, rate card, output limits or tools. The first experiment should reuse the team harness wire contract. #55's proposed CLI Responses ingress is a different path and remains a separate decision.
3. **Credential process:** run one broker under its own OS user in an independently confined, minimal runtime, with a private process and filesystem view. The operator injects a short-lived, project-scoped provider credential after approval via a broker-only descriptor or a dedicated secret service. This proposal holds it in broker memory, with no inherited credential environment, file mounted into the detector, core dump, debug logging or raw transcript. Revoke the credential after the experiment. The repo and its local dotenv file are outside this flow.
4. **Egress:** deny direct IP network access in the broker and permit only its authenticated relay IPC. The OS-restricted relay can dial the one approved provider origin on TCP 443. The broker verifies TLS and hostname on the end-to-end HTTPS stream and fixes the Chat Completions request path. The relay cannot be used as a general URL proxy. There is no redirect, ambient proxy, fallback host or worker-selected DNS policy. Confirm destination denial and positive access first using local mock endpoints and counters. This canary cannot certify the eventual host provider rule until that exact rule is reviewed and verified.

## Accounting and failure disposition

| Phase | Proposed enforcement |
|---|---|
| Authorize and reserve | In one ledger transaction validate account, attempt owner, scope, lease, approval, request ordinal, rate card, cap and anomaly state. Consume the run grant on its first reservation. Record the uncertain hold before giving the broker a single-use send capability. Record a broker-generated request ID bound to that specific reservation. |
| Send | Use the one fixed connection policy. Recheck capability/lease at the send fence. A cancellation ordered before that fence denies the send. A cancellation racing with an on-wire request cannot recall bytes. Stop subsequent requests and suppress stale results. Never release a hold solely because a caller or local process stopped. |
| Known usage | Through the authenticated trusted channel, verify the pinned provider/model, unique upstream request or response identifier, complete token counts and reservation mapping. Reject duplicate, conflicting, partial or unverifiable receipts. Commit actual usage once. If actual usage exceeds the approved reservation, record the anomaly and close further spending. |
| Ambiguous usage | Preserve the full durable hold across transport timeout, parse failure, process loss, dropped reply or missing evidence. No automatic replay. Mark the job interrupted and record the disposition for an operator. |
| Reconcile | A trusted operator reviews only authenticated upstream evidence tied to the same project, request ID, attempt and reservation. Record both token counts, the operator and digest of the reviewed receipt. File digests alone do not authenticate provider evidence. If the provider cannot furnish a trustworthy binding, retain the hold. |

## Acceptance and approval

Waseem and Elad must confirm the final OS identities, credential injector, broker-to-ledger protocol, receipt verification source, cancellation ordering, egress policy and presentation-host quotas. Run fixture counters for nonprovider destinations, wrong-identity IPC, missing/revoked capabilities, stale observations, missing and duplicate receipts, crash with a durable hold, and forced teardown of the full tree. Verify that broker credentials never reach logs, generated artifacts, the detector or Chromium. Require a dedicated aggregate PID, memory and CPU budget on the intended host. No approved relay or receipt mechanism exists today.

## Broker-side namespace evidence on Ubuntu

From the locked environment on the intended Ubuntu host with `/usr/bin/openssl`:

```bash
uv run --offline --no-sync python -m scripts.offline_broker_boundary
uv run --offline --no-sync pytest -q -rs tests/control_plane/test_offline_broker_boundary.py
```

The canary starts a separate process with a projected filesystem, fresh user and network namespaces, and one mounted Unix socket. A synthetic marker arrives via stdin. The receiver checks a proof-of-possession marker on the Unix socket, reads the kernel peer UID and reports only counters and numeric identities. The process cannot see the unmounted host fixture. Four working host endpoints (IPv4 and IPv6, TCP and UDP) count one baseline hit each, and zero hits from the confined process. The shared-network mutation produces four hits and the preflight rejects it.

The local TLS fixture generates a fresh certificate, mounts only the public trust anchor, and checks the fixed reserved test hostname. The expected certificate passes. A trusted wrong-name certificate and a certificate outside the fixture trust root are rejected with zero application bytes delivered. TLS terminates at the local Unix fixture in this test.

The user namespace maps back to the launcher's host UID. This demonstrates the broker side of a Unix-only path. The dedicated host identity, credential delivery, relay confinement, and TLS identity of the upstream server still need verification together.

## Upstream evidence and uncertain settlement

For a synchronous response, the proposed broker verifies the approved hostname over TLS and couples the response received on that connection to the one live reservation. Usage settlement requires complete token counts, the fixed model, the unique upstream request ID and the broker's authenticated connection context. Connection loss or missing evidence leaves the original hold in place. The provider request ID supports correlation.

The documented [completions usage](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/completions) and [costs](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/costs) APIs provide time buckets grouped by project or API key. Their documented response schemas do not identify an individual request. Use them for an operator's aggregate reconciliation. They cannot authorize releasing a particular uncertain hold under the current contract. Keep any organization-level reporting authority outside the broker and detector. If the provider supplies no authenticated per-request evidence after an interruption, record the unresolved hold and stop further requests under the exhausted authorization.

## Supervisor integration with a socket-activated broker

`BrokeredCartWorker` opts into the existing isolated detector, Browser Gateway, and verifier routing with just the three public Cart controls. The supervisor keeps the provider credential out of its process and invokes `BrokeredOpenAIModel` over an operator-supplied Unix path. Linux peer credentials identify the listener and the connecting supervisor. The listener's identity is the system manager for a system-created socket. Fresh client and server nonces authenticate the listener and the response under the separately provisioned broker key. The supervisor rechecks its durable send authorization after the challenge and immediately before writing model inputs.

The separate credential process accepts exactly one listening Unix descriptor from socket activation. Its fixture transport fixes the HTTPS hostname and request path, validates the fixture CA, and uses a fixed Unix relay with retries and redirects disabled. The synthetic credential file must be private and owned by the broker process. Known usage is signed independently of action parsing. An invalid action can therefore fail while retaining its authenticated charge. A missing or invalid receipt leaves the full hold and produces no action.

Run the full synthetic path on the Ubuntu host:

```bash
uv run --offline --no-sync --no-env-file pytest -q -rs \
  tests/control_plane/test_broker_transport.py tests/integration/test_brokered_cart_transport.py
```

The integration fixture runs a separate socket-activated process, the systemd proxy, a local HTTPS endpoint, Chromium, and the independent signed verifier. The launcher uses the test runner's UID. Dedicated system-manager identities and the actual provider pin still need their acceptance evidence. The new broker command is fixture-only and rejects non-synthetic credentials. Live host configuration and a specific paid run require separate authorization.
