# First-model launch readiness

**NOT READY FOR API KEY.** The offline Cart launch exercises a frozen run approval and the existing signed replay gate. Live transport remains disabled because the intended host has no verified provider-only egress relay, separately confined credential broker, or configured resource controls for the whole launch. Provider usage evidence cannot yet be authenticated or reconciled automatically. No credential injection or live execution command is available on consolidated `main`. [PR #67](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/67) merged the offline application and did not authorize a live run.

This status is about the isolated production launch. A separate local demonstration path, `./start.sh --ai-model` ([ADR-012](DECISIONS.md)), calls the real provider from the operator's own machine with a capped budget ledger. It has none of the isolation above and does not change this status.

The [exact-host preflight](EXACT_HOST_LIVE_PREFLIGHT.md) records the current Ubuntu resource and sandbox evidence, including why the 128-task proposal needs revision.

## Source review and integration

| PR | Verified source head | Treatment |
|---|---|---|
| #32 | `ba817832548107a7e9c81646ab9b40c5ec36d8d1` | Already in the candidate ancestry. |
| #40 | `e662b676d305fcb87332f42863a63d31d3275738` | Already in ancestry. Elad's comment confirms the proxy-header defense and reviews evidence binding. The assertion contract ownership question needs joint review. |
| #41 | `db4db21969d23c6680c97d93cf5dc99a708addcc` | Replayed `3deab5e` and `2a7ff59` over the #42-based branch. Kept rejected evidence distinct from a successful negative reproduction in the wording. Unknown reasons and gate mismatches stay under “Not verified.” |
| #42 | `d210a4f538cd378c6adeb31310c57ca75d3b4f43` | Candidate base. Elad reproduced missing unrouted-denial logs in isolated Chromium while observing zero endpoint hits. The audit limitation is documented, and the isolated canaries run against the existing fixtures. Chromium now keeps its private temporary home until teardown. |
| #43 | `7a83b702bdc5990a92e82642ba1cab743e076c40` | Replayed `5f4c9c4`, `9b5361a` and `7a83b70` from #32. Updated Waseem's worker, ledger and escalation rows. |

#41's base advanced to `3a7971827df9713ea12e35266469f8173b5aad31` after #40. That #38 delta adds a real-server forwarded-header regression and shares the same protections with the normal entry point. It was applied once. #39's newer `68ea434` only brings the #38 ancestry forward, so no duplicate delta was applied. #25 and previously incorporated historical source patches remain excluded. Source CI was checked before integration. Elad's comments on #40 and #42 identify review scope and carry no approval. The wording, browser lifecycle, audit trade-off, approval and accounting changes require joint review.

## Offline enforcement and remaining gates

| Area | Status | Evidence or remaining gate |
|---|---|---|
| Control Plane | PASS | One authorized Cart job, at most one attempt, lease-fenced terminal writes and no isolated-worker resume. |
| Broker authorization | PASS | Private Unix capability, sequence, exact scope and live lease. An optional trusted offline grant freezes run, provider, model, rate card, token ceilings, timeout, cap and request count. The first hold consumes the grant in the same SQLite transaction. Later holds check its expiry and same scope, and cannot use a second grant for the attempt. |
| Credential handling | BLOCKED | Mock launch requires an explicit synthetic credential and ignores ambient credentials. Detector and Chromium canaries passed. Live key injection into a separately confined broker remains unimplemented. |
| Network isolation | BLOCKED | Local detector and Cart Chromium isolation passed with real namespace and listener checks. The developer host showed only a down loopback device and no routes in a fresh namespace. No provider-only relay was provisioned or verified. |
| Filesystem isolation | PASS | The mock detector receives a projected read-only runtime, an 8 MiB scratch, and one socket. Tests could neither read other-job and hidden files nor write the verifier report. |
| Process isolation | BLOCKED | Linux namespaces, process-tree cleanup, per-process address-space and descriptor limits, disabled core dumps and scratch cap passed locally. The inspected cgroup exposes delegated writable memory/PID settings, with no subtree controllers enabled and no CPU controller exposed there. The launch has no dedicated configured and tested aggregate limits. |
| Budget enforcement | PASS | Job/run caps, transactional attempt/approval fencing, hold before each mock call, maximum four turns, actual mock usage settlement and no unsafe retries. Invalid scope, exhausted cap or expiry produces no transport call. |
| Uncertain-charge reconciliation | BLOCKED | Missing, duplicate or partial usage and interrupted calls retain the hold. The trusted offline reconciliation method accepts complete scoped usage and logs actor plus receipt SHA-256. Live receipt identity and usage provenance are not yet validated. |
| Browser restrictions | PASS | Native sandbox, separate Cart Chromium network namespace, scoped gateway and zero unauthorized fixture hits. The OS namespace drops unrouted traffic before it reaches the host sink. The default verifier browser still uses the existing gateway controls. |
| Independent verification | PASS | Opt-in Cart replay publishes through the signed gate, with a verified quantity-total case, a clean rejection and rejection when only an unrelated discount defect is seeded. The historical strict expected failure remains. |
| Human approval | REQUIRES HUMAN APPROVAL | Waseem must authorize one exact provider, model, budget, benchmark and run after technical gates. Elad's sign-off is required on the joint changes. Trusted Python supplies the offline actor identity. There is no authenticated live approval or key-entry interface. |
| Instructor scope | PASS | The recorded workload and spec approvals cover the controlled local benchmark. Paid execution and any change in course scope require their own authorization. |
| Local-host validation | PASS | Ubuntu 24.04.3, Linux 7.0.0-43-generic, bubblewrap 0.9.0, CPython 3.12.12 and Playwright 1.65.2. These results cover the isolated mock configuration only. |
| CI and integration tests | PASS | The PR validation section records exact local and hosted runs. Hosted namespace skips do not establish isolation. |

## Proposed configuration and execution

The reviewed profile is one localhost Cart job, concurrency one, one attempt, at most 60 seconds, and up to four Chat Completions requests. The pinned candidate model is `gpt-5.4-mini-2026-03-17`, with up to 400,000 input tokens and 512 output tokens reserved per request. The conservative rate card remains **1 micro-USD/input token and 5 micro-USD/output token**, so a request can hold **402,560 micro-USD** and the proposed job and run ceiling is **1,610,240 micro-USD** each. Reconfirm the price, model availability, output semantics and token limits before approving the run. These are pinned design assumptions, not a newly verified provider price. The ceiling controls local authorization. An anomalous observed charge remains countable and freezes further spend.

Run the exact offline acceptance path with a frozen Python 3.12 environment and installed Chromium:

```bash
uv run --offline --no-sync pytest -q -ra tests/control_plane/test_first_model_policy.py tests/control_plane/test_mock_broker.py tests/integration/test_isolated_mock_broker.py
uv run --offline --no-sync pytest -q tests/integration/test_documented_quickstart.py tests/frontend/test_web.py tests/verification/test_verifier.py
```

For a future live command, first provision a separately authorized broker identity and an OS-constrained egress relay. Keep the broker in a network namespace without ambient IP routes. Mount only its authenticated relay socket. Enforce the fixed OpenAI upstream destination at the relay and verify TLS against the expected hostname at the broker. Prove with local canary counters that direct sockets, alternate destinations, and credential access from other actors remain denied. Have the host operator configure a dedicated delegated cgroup v2 subtree for this launch and validate tree-level PID, memory and CPU limits. The inspected subtree exposes memory and PID settings, with no CPU controller. Confirm the isolated verifier/browser launch and the treatment of dropped-network audit events. No privileged changes were made here.

After those controls and exact-host tests pass, review a separate change that connects the existing OpenAI wire adapter to that fail-closed transport, requires the durable run grant, and exposes an operator-only command. Inject a credential using a broker-only secret service or inherited descriptor after approval. Keep it out of shell arguments, shared environment, SQLite, web forms and artifacts. Never share the credential in chat. The current constructor rejects non-mock transports.

For emergency stop, cancel through the trusted Control Plane with `await plane.cancel(job_id)`, close the broker socket, and stop the dedicated launch service and its cgroup. Deny new requests, preserve already authorized uncertain holds and forbid retry. Stop immediately for any scope violation, unexpected network hit, canary or credential leak, unexplained usage, repeated or stale requests, ledger/approval mismatch or uncaught verification failure. Preserve the approval and attempt IDs, request count, each hold and usage record, any reconciliation actor and receipt digest, target and code hashes, sanitized evidence and signed report. A future reconciler must authenticate provider evidence and match it to the exact request before recording complete usage. Partial evidence leaves the full hold counted.
