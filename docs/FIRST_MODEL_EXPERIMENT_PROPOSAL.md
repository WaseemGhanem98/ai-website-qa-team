# Proposed first model experiment

**NOT READY FOR API KEY.** This is an exact candidate run profile for joint approval after the [release gates](FIRST_MODEL_LAUNCH_READINESS.md) and [credential broker boundary](CREDENTIAL_BROKER_PROPOSAL.md) are verified. No command here enables a real transport. The [synthetic Ubuntu administrator rehearsal](PROVIDER_HOST_PREFLIGHT.md) is the current host prerequisite for this profile.

| Item | Proposed frozen choice |
|---|---|
| Question | Can one independent team-built detector produce one reproducible quantity-total Cart claim under the fixed attempt and spend budget? A single run makes no comparative performance claim. |
| Harness | Existing isolated team Cart worker with the future separately confined broker. No Codex CLI. Control Plane owns the attempt and Gate owns publication. |
| Provider and model | OpenAI Chat Completions and the already-pinned candidate `gpt-5.4-mini-2026-03-17`. Availability, request schema and conservative rates must be revalidated by the operator before approving the exact run. |
| Target | One fresh local shop at `http://127.0.0.1:8001`, seeded with `cart.total_ignores_quantity`; admin reset remains on the trusted side. Rehearse a fresh clean counterpart with mocked transport. No extra live clean run in this grant. |
| Requests and spending | Concurrency one, one job, one attempt, at most four requests, at most 400,000 input and 512 output tokens reserved per request. Conservative assumed rates of 1 and 5 micro-USD/token give 402,560 micro-USD per request. Both job and run caps are 1,610,240 micro-USD (USD 1.61024). The cap controls local authorization. Count any overage and halt further spend. |
| Timing and resources | 60-second attempt, 15-second per-request cap, 90-second grant expiry from provisioning, no retries. The prior 128-task cgroup proposal failed Chromium under load on the intended host. See the [exact-host preflight](EXACT_HOST_LIVE_PREFLIGHT.md) for the offline scope trials. Freeze the tasks, memory and CPU ceilings only after validating the complete approved launch chain. Existing detector controls include 512 MiB address space, 64 descriptors, 8 MiB writable scratch and zero core dumps. |
| Allowed detector capabilities | `observe` and `activate` limited to `find_ceramic_mug`, `add_ceramic_mug`, and `set_mug_quantity_two`. The terminal report may cite only the public `cart.line_quantity_total` assertion. Current Cart mock permits the broader fixture control set. The narrower experiment policy must be reviewed and tested before approval. |
| Evidence | One job/attempt and policy IDs, sanitized action and gate receipts, candidate/evidence digest, verifier replay and signed assertion verdict, each durable hold and final usage or uncertain disposition. Protect screenshot tenant ownership and keep raw session artifacts outside Git. |

## Operator sequence and stop conditions

1. Agree on the exact candidate commit, host, model/rate assumptions, control allowlist and run profile. Verify both mandatory roles, broker-only credential injection, fixed egress, validated receipt association, cgroup enforcement and mock parity on the same host. Conduct the clean and seeded offline rehearsal first. Record explicit approval from both teammates and required spending authorization.
2. Provision only the one short-lived run approval and the specifically scoped broker credential through the approved broker-only channel. The operator verifies approval scope, fixed account, zero pre-existing ambiguous holds and the stop controls before the first request. No input from this checkout's dotenv file is part of provisioning.
3. Stop immediately for unexpected destination hits, scope or attribution mismatch, stale attempts, failed isolation or teardown, malformed/rejected evidence capture, missing or ambiguous usage, anomalous spend or any exposure canary. Stop at the first gate verdict or the timing/request/spend limit. Archive the signed outcome even if it was clean or inconclusive.
4. Revoke the run authorization and broker capability first. Terminate the worker/process tree with the supervisor's bounded stop and confirm reaping. Stop the broker and dedicated relay, revoke the credential, and remove private scratch after preserving the sanitized evidence. Keep uncertain holds intact through rollback or restart. Reconcile only after authenticated upstream evidence proves the exact reservation and counts. If that cannot be shown, freeze the hold. No automatic retries.

Offline command on the intended host:

```bash
uv run --offline --no-sync pytest -q -ra tests/control_plane/test_first_model_policy.py tests/control_plane/test_mock_broker.py tests/integration/test_isolated_mock_broker.py
uv run --offline --no-sync python -m scripts.demo_check --isolated
```

## Outcome classification and rehearsal record

The 60-second scope is one absolute monotonic deadline for the detector and its broker calls. A call is bounded by the lesser of its 15-second cap and the remaining attempt time. Revoke and terminate at the deadline. Gate replay and operator cleanup run under trusted, separately bounded work; they authorize no new model calls. The operator records both deadlines, the effective tree ceilings and the exact test host before approving this profile.

| Outcome | Observable result and required record |
|---|---|
| Success | The seeded run's published signed verdict independently verifies the exact Cart quantity-total assertion. The candidate, assertion, attempt, replay and evidence hashes agree. The gateway exposes only the named allowlist and the broker has no unauthorized destination hits. There are at most four durable request holds, with reconciled usage or a documented retained uncertain hold. Missing authenticated usage makes the run operationally incomplete even if a claim verifies. |
| Valid negative | No eligible claim was reproduced, or the detector produced a legitimate clean outcome. Record the verifier disposition and assign zero detection credit. Keep provider request and cost evidence. The separate clean fixture rehearsal must publish no verified finding. |
| Infrastructure or accounting failure | Lease loss, timeout, worker or broker failure, missing usage or unverifiable evidence makes the outcome inconclusive. Preserve the required holds, distinguish the failure from a clean result, retain sanitized diagnostics and do not retry under this approval. |
| Security failure | An isolation canary hit, credential exposure, scope or signed-evidence mismatch, unexpected spend, or unconfirmed process-tree termination triggers immediate revocation and quarantine. Keep evidence and contact the designated human operator. |

The current mock broker can reject final receipt creation after cancellation or lease expiry even if the worker received a completion acknowledgement while active. Gateway evidence from already performed actions remains scoped to that attempt, and only the Control Plane terminal-write fence authorizes publication. Use the mock rehearsal to verify that cancellation blocks subsequent actions without erasing settled usage. Actual credentials, live transport and automatic reconciliation remain outside this proposal.
