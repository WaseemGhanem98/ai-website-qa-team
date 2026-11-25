# Issue #5 production harness isolation proposal

**Joint decision pending.** The provider-neutral `ProductionWorker` and its trusted `BackendSession` test doubles exist. The real Codex CLI transport and the proposed fake-binary conformance transport are pending review of this boundary. The instructor record accepts the Codex CLI direction under the course defaults. It does not authorize credentials, spending, or host access.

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
