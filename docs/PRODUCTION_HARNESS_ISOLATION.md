# Issue #5 production harness isolation proposal

**Fake-only design approved on 2026-11-29; live use still gated.** See the decision record at the end. The provider-neutral `ProductionWorker` and its trusted `BackendSession` test doubles exist. The real Codex CLI transport and the proposed fake-binary conformance transport are pending review of this boundary. The instructor record accepts the Codex CLI direction under the course defaults. It does not authorize credentials, spending, or host access.

## Process and filesystem

Use a fresh Linux user, PID, mount and network namespace per attempt. Build on the existing `ProcessWorker` shutdown path, the isolated Cart detector's process limits, and its fail-closed host probe. The host supervisor chooses a pinned, read-only executable and configuration. Mount only that executable, audited loader/runtime files, a read-only fixture-only directory, a bounded private scratch, and individually scoped IPC sockets. Use a private empty HOME. Exclude the developer checkout, host HOME, credential directories, package caches, manifest, oracles, supervisor database, signing keys, verifier output and other attempts' files. Strip all ambient configuration and inherited descriptors except fixed IPC. Demonstrate the real runtime layout on the intended Linux host. Existing bubblewrap settings fail closed when runtime mounts or namespace capabilities are missing.

## Authority and transport

- Present only fixed benchmark capabilities through the gateway. Model-visible tools are bounded `observe` and `activate` with trusted named controls. Validate each action at the host gateway, independently of any CLI tool setting. Shell, file writes, arbitrary MCP, external search and direct network access have no authority or host channels. Treat any such event as a violation and stop the attempt.
- Use a private endpoint bound to the current job, attempt and owner lease. The supervisor owns the authorization, timeout, number of attempts and evidence. Resolve evidence tokens through the existing attempt-bound trusted callback. The process cannot choose an artifact path or publish a verdict.
- A production launch requires approved provider authorization, a separately confined credential broker and fixed-destination OS egress. Keep the credential out of the child environment, config, request and transcript. Retain an uncertain hold after interrupted or ambiguous requests. Reconcile it with authenticated provider evidence. The current candidate is **NOT READY FOR API KEY**.
- Confirm hard stop by reaping the child and checking that the isolated process tree is gone. Use SIGTERM, a bounded grace period and SIGKILL on the isolated tree. Never use the runner's result as proof of termination. Keep an expired lease inconclusive and forbid an unsafe replay.

## Offline conformance after joint approval

Use an authored fake binary only. Exercise a minimal documented JSONL subset through the existing `BackendSession` boundary and reject unknown event types. Bound bytes, line size and event count. Sanitize diagnostics and persist only approved session identifiers, cancellation acknowledgement, usage provenance and resolved evidence. Test successful completion, malformed JSON, unsupported shell/file events, an uncooperative process, timeout, stale attempt, unknown usage and a synthetic environment canary. Mutation-check the event allowlist. Compare both harnesses on one public Cart job under the same `Job` and `Result` contracts, with a real replay verifier and signed gate.

The review must agree on the process image, relevant Codex capability settings and out-of-process enforcement, gateway API, evidence/usage contract, and kill acknowledgement. The fake transport must rely on those boundaries even though its test executable makes no model calls.

## Proposed first host and pin

Use the same developer workstation that validated the isolated Cart mock, subject to Waseem confirming it as the execution host. This is Ubuntu 24.04.3 x86_64, kernel 7.0.0-43-generic and bubblewrap 0.9.0. The installed CLI reported 0.171.0. Only `--version`, `--help` and `exec --help` were invoked with a synthetic home. The current tool sandbox sees cgroup v2 mounted read-only. The earlier #44 host probe reached delegated memory and PID controls, with no configured per-run subtree or usable CPU controller there. Require a dedicated delegated PID, memory and CPU subtree, then repeat the canary tests under the actual service identity. ARM64 and namespace-skipping runners do not qualify. The host is a proposal and still needs joint confirmation.

## Attempt-local Responses ingress

Proposed wire endpoint: `POST http://127.0.0.1:17771/v1/responses`, bound **inside the attempt's private network namespace**. A small trusted ingress in that namespace would forward only this request to a private Unix socket whose peer and attempt capability the broker authenticates. The ingress gets no upstream credential. The namespace would have a loopback interface and no veth, default route or DNS path. The child receives only a short-lived, attempt-scoped ingress token. A separately confined broker would own the upstream key and a fixed-destination egress channel, check the lease and run grant on every request, reserve durably, enforce the operator's model/request/token/spend bounds and settle only complete authenticated usage. It must reject redirects, non-Responses routes, hosted search, managed tools, unknown fields, cross-attempt tokens and duplicates. SSE termination without verified usage retains the hold. Restart never resends an ambiguous request.

Proposed Codex config in supervisor-owned, read-only, per-attempt `CODEX_HOME`:

```toml
model_provider = "qa_broker"
approval_policy = "never"
sandbox_mode = "read-only"
web_search = "disabled"

[features]
shell_tool = false
shell_snapshot = false
view_image = false

[model_providers.qa_broker]
name = "Attempt-local QA broker"
base_url = "http://127.0.0.1:17771/v1"
env_key = "QA_ATTEMPT_BEARER"
requires_openai_auth = false
wire_api = "responses"
supports_websockets = false
request_max_retries = 0
stream_max_retries = 0
```

The supervisor would set the approved model in this same file. Proposed invocation uses `codex --ask-for-approval never exec --sandbox read-only --strict-config --json --ephemeral --skip-git-repo-check -` with a fixed prompt on stdin and a fixture-only working directory. No user/project configuration or auth cache is mounted. The only MCP configuration would be a pinned stdio bridge for the namespaced gateway socket. Its tool list contains only `observe` and `activate`, and server and tool identities plus arguments must be checked by the host gateway. The options above are documented and the invocation flags appear in local help. Actual CLI request shape, capability list, supported streaming subset and zero-retry behavior must be validated before approval. The present mock broker handles a different adapter request shape, so it cannot serve this endpoint today. There is no claimed universal switch disabling every built-in file or patch tool. Read-only mounts, empty private home and scratch, bounded process tree and explicit gateway permissions remain the boundary.

[Codex configuration](https://developers.openai.com/codex/config-reference) · [CLI reference](https://developers.openai.com/codex/cli/reference) · [Non-interactive JSON events](https://developers.openai.com/codex/noninteractive)

## Violation disposition and conformance cases

Only version-pinned thread/turn lifecycle events, bounded agent messages, approved gateway MCP calls, and broker-correlated usage are candidates for acceptance. The fake-binary test will enumerate the accepted item and event shapes. Unknown items, duplicate/out-of-order terminal events and model-authored usage alone are insufficient for publication. Treat the following as supervisor failures and preserve the exact error code in the restricted attempt record.

| Observed violation | Attempt error |
|---|---|
| Command execution, shell session, or shell input | `cli_shell_denied` |
| File change, patch, tool-requested filesystem access, or image read | `cli_filesystem_denied` |
| MCP server, tool or arguments outside the pinned gateway capabilities, or any collaboration/tool delegation | `cli_tool_denied` |
| Built-in web search, non-broker network request observed by the enforcement boundary, or unexpected protocol route | `cli_network_denied` |
| Unknown event/item, malformed/oversized stream, or event order violation | `cli_protocol_denied` |

For each, revoke broker and gateway authority first, terminate and confirm reaping of the tree, and mark the attempt `FAILED` with its sanitized code where the lease permits. A kill that cannot be confirmed stays inconclusive and cannot be retried. Publish no successful detector result, finding or raw CLI payload. Keep only typed policy event, supervisor timestamp, attempt identity and cost disposition in trusted diagnostics. Network namespace denial blocks the packet even when it does not emit a JSON event. A detectable attempted unauthorized destination is a violation, and reliable out-of-process detection and attribution of attempts to connect must be tested locally before the live path can be approved. A zero-hit endpoint alone proves prevention, not audit completeness.

**Remaining decision.** Elad and Waseem must approve the per-attempt Responses ingress and MCP bridge, confirm the exact Linux host and delegated limits, and freeze the supported event schema. Implement the fake transport and same-Job conformance only after that approval. Live use separately requires the credential, egress, receipt provenance, isolation and exact-run approval gates.

## Approval checklist for a fake-only implementation

Both Waseem and Elad record approve, revise, or defer on #55 against its design SHA before starting the executable transport:

- Confirm the target Ubuntu, architecture, service identities, private runtime files, mount set and aggregate PID, CPU, memory and deadline policy.
- Approve the isolated Responses ingress and gateway bridge, their distinct peer identities and the exact named tools. Confirm external addresses have no available route.
- Freeze the fake event schema, version, limits, permitted events and exact fail-closed error categories. Shell, filesystem, search and unapproved MCP stay denied.
- Define cancellation ordering, hard-stop and descendant reaping evidence, unconfirmed teardown handling, and the conditions prohibiting resume.
- Agree on Cart Job/Result/evidence semantics, attempt-bound provenance, session/usage recording, and the independent replay and gate test that both harnesses must pass.

Existing in-process ProductionWorker tests cover validated receipts, scope, lifecycle, timing and cancellation suppression. They establish the adapter contract only. Fake-only approval does not authorize real credentials or egress.

## Decision record

On 2026-11-29, Elad recorded **approve, for a fake-only transport** on all five checklist items, against design SHA `efb1422` ([#55 comment](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/55#issuecomment-7268338674)). Waseem requested this review on #55 and was away that week. Elad decided the joint questions for the demo.

1. **Host and limits.** Approved: Ubuntu 24.04.3 x86_64, kernel 7.0.0-43-generic, bubblewrap 0.9.0. Waseem still has to confirm the host and show a dedicated delegated PID, CPU and memory subtree under the actual service identity.
2. **Ingress and bridge.** Approved: the attempt-local Responses ingress, the separate broker, and the pinned gateway MCP bridge exposing only `observe` and `activate`.
3. **Event schema.** Approved: the frozen fake schema, its bounds and refusal rules, and the five fail-closed error codes above.
4. **Cancellation.** Approved: authority is revoked first, then the tree is terminated and its reaping confirmed. An unconfirmed kill is inconclusive and never retried.
5. **Cart conformance.** Approved: the same Cart `Job` runs through both harnesses, with the real replay verifier and signed gate.

This permits implementing the fake binary and its offline conformance tests only. It does not authorize credentials, provider egress, host changes or a live run. Each of those keeps its own gate. The candidate remains **NOT READY FOR API KEY**.
