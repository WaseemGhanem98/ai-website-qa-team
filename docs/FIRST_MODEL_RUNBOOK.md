# First real-model experiment runbook

**Status: blocked for live execution.** This is a one-job smoke test for the real provider boundary. It is separate from the single-versus-multi study and grants no authorization to spend or send data to a provider.

## Scope to approve

| Setting | Proposed value |
|---|---|
| Benchmark | One public synthetic localhost shop, one fresh Cart job, one known quantity-total defect. Keep the seed and oracle implementation on the trusted side. Give the agent the generic Cart objective and public named controls. |
| Agent | One team-built agent, one attempt, concurrency 1, 60-second job timeout, no retry or resume. Four model turns and three model-selected browser actions. The verifier uses its own fresh context and artifact root. |
| Browser | One exact loopback shop origin, shop admin reachable only by the trusted verifier, sandboxed Chromium, existing gateway allowlist and denials. Use at most 60 gateway operations with 5 seconds per action and an empty secret map for Cart. |
| Provider | OpenAI Chat Completions, `gpt-5.4-mini-2026-03-17`, default service tier, reasoning `none`, function tools, maximum 512 completion tokens, `store=false`, no redirects or automatic retries. |
| Budget | Job and run cap each **1,610,240 micro-USD ($1.61024)**, with at most four requests. The adapter reserves 402,560 micro-USD per request from 400,000 input tokens at 1 micro-USD/token plus 512 output tokens at 5 micro-USD/token. Uncertain charges continue to count until reconciled. |

The cap is an application-side authorization ceiling under the cited rate card and token limits. It is not a billing guarantee if the provider returns anomalous usage or changes prices. The [official model page](https://developers.openai.com/api/docs/models/gpt-5.4-mini) lists $0.75 input and $4.50 output per million standard tokens. The ledger rounds upward, treats input as uncached, and stores token counts and priced usage. Reconfirm the snapshot, token bounds and applicable published rates at approval time.

## Required approvals and implementation gates

1. See the [instructor approval record](INSTRUCTOR_APPROVAL.md) for the workload and updated spec, which records deterministic independent verification. Record Waseem's explicit authorization for this provider, model, exact run and maximum spend. Obtain Elad's sign-off on the target/reset scope, evidence policy and report wording. A report claiming bug-level attribution requires the separate joint decision in [the attribution proposal](ATTRIBUTION_PROPOSAL.md).
2. Add an operator-only launch path for this one job. The current API registers the deterministic worker. `ProcessWorker` can stop a trusted child and filter its environment, but it has no team-harness factory or provider credential path. Keep `OPENAI_API_KEY` out of child configuration, request files, artifacts and tool inputs. Prefer a trusted provider broker that alone holds the key and is allowed to reach the provider. Use the tested attempt-bound ledger mode on the same SQLite database. It validates the owner and current lease and persists an uncertain hold before the mocked HTTP transport. The operator-only launch and broker still need to enforce this mode. Reconcile uncertain reservations using actual usage evidence before opening any replacement budget.
3. Prove containment offline on the exact launch path. Split the browser/detector and trusted verifier/provider into separately scoped processes. Restrict browser egress to the shop origin at the OS boundary. Keep filesystem, direct network, benchmark admin/reset, oracle code, private manifests, signing key and arbitrary tools unavailable to the detector. Prefer a minimal detector filesystem and verify it cannot read a synthetic canary in the evaluator environment. The generic process supervisor shares the host identity and filesystem today. Its environment filter is insufficient for these controls.
4. Repeat the mock-transport smoke against that launch path, including cap exhaustion, malformed/provider failure, cancellation and timeout, denied egress and secret access, and result publication from a stale attempt. Check the detector cannot write trusted verifier outputs. Freeze code, shop, scope, pricing and configuration fingerprints and label this a public engineering smoke test.

## Offline readiness check

```bash
uv sync --frozen --python 3.12
uv run playwright install chromium
uv run pytest -q tests/harnesses/test_first_model_smoke.py
uv run python -m scripts.demo_pipeline
```

The new test uses the actual adapter with an in-memory HTTP transport and a synthetic key. The success case uses sandboxed Chromium on loopback, asserts the durable hold at every outbound mock request, and checks usage settlement and signed reporting. The low-budget case produces zero provider-transport calls. This test composes the worker in process, under both the default and opt-in Cart replay policies. The existing supervisor cancellation and recovery tests run a different, trusted fixture. Provider compatibility, live billing and the isolated combined path remain unverified.

## Execution and acceptance after approval

With the launch path in place and offline checks green, provision a fresh job/run account and artifact roots. Supply the approved credential only to the trusted provider side through operator-controlled secret injection. Run the one approved job and stop at its configured bounds. Retain the job and attempt IDs, sanitized action log and screenshot hashes, signed verdict, report, count of requests, provider usage and pricing version, settled cost and any uncertain amount. Record a miss or inconclusive outcome as such. Stop on scope denial, leaked canary, unexplained usage, stale publication or budget anomaly. Any further run requires its own approval. A successful smoke establishes connectivity and workflow only. Under the current verifier, describe the report as journey-level reproduction.
