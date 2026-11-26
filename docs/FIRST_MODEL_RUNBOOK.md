# First real-model experiment runbook

**Status: NOT READY FOR API KEY.** See [First-model launch readiness](FIRST_MODEL_LAUNCH_READINESS.md) for the current decision and host evidence. This is a one-job smoke test for the real provider boundary. It is separate from the single-versus-multi study and grants no authorization to spend or send data to a provider.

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
2. Use the tested [isolated mock execution](ISOLATED_MOCK_EXECUTION.md) as the starting point for the operator-only live launch. The public API still registers deterministic workers, and the adapter rejects real transports. Scope the live broker's credential source and egress separately before changing that restriction.
3. Validate containment on the exact launch host. Repeat the detector and Chromium namespace, filesystem, network, termination and credential tests. Establish resource ceilings and the verifier's production isolation. Keep every uncertain reservation counted until reconciled against trusted usage.
4. Record the frozen benchmark, gateway, provider, pricing, attribution and run configuration. Retain the one-attempt scope and signed evidence path.

## Offline readiness check

Run the [isolated mock reproduction](ISOLATED_MOCK_EXECUTION.md#reproduce-offline) using the locked Python dependencies and installed Chromium. The actual Control Plane launches the namespaced detector, directs calls through an attempt-bound broker and publishes the replay-bound Cart result through the independent signed gate. Live provider compatibility, live billing and production deployment isolation remain unverified.

## Execution and acceptance after approval

With the launch path in place and offline checks green, provision a fresh job/run account and artifact roots. Supply the approved credential only to the trusted provider side through operator-controlled secret injection. Run the one approved job and stop at its configured bounds. Retain the job and attempt IDs, sanitized action log and screenshot hashes, signed verdict, report, count of requests, provider usage and pricing version, settled cost and any uncertain amount. Record a miss or inconclusive outcome as such. Stop on scope denial, leaked canary, unexplained usage, stale publication or budget anomaly. Any further run requires its own approval. A successful smoke establishes connectivity and workflow only. Under the current verifier, describe the report as journey-level reproduction.
