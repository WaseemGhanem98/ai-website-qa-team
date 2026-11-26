# Production harness preparation

Issue #5 remains open. The instructor has not approved a production harness. This branch adds a provider-neutral V1 Worker adapter for trusted test doubles. It registers no provider or command. The backend receives a job ID, attempt, approved journey and deadline. It receives no target URL, credentials, filesystem handle, browser, shell or network tool. A strict completion can carry a session ID, candidate outcome, evidence token and usage. The worker resolves the token through a trusted attempt-bound evidence callback and rejects verified claims, unknown evidence, malformed receipts and nonzero V1 cost.

Cancellation is cooperative at this interface. Timeout and cancellation unwind the backend context manager. A future process transport must confirm termination and propagate it through #16. Resume is a fresh attempt. The receipt is process-local, limited to the last completed session per job. Persisting external session IDs, charge reconciliation and termination acknowledgements belongs in the reviewed live transport.

## Codex CLI decision

Codex CLI remains a candidate. Its documented noninteractive mode supports structured output and usage events. The same event stream can include commands, file operations, searches and MCP calls. The documented default read-only sandbox is not enough to establish a gateway-only worker. Trusted project MCP servers can execute outside that process sandbox. Do not invoke the CLI using the current repository, home directory, credentials or process wrapper. [Codex noninteractive documentation](https://learn.chatgpt.com/docs/non-interactive-mode)

A future adapter needs a jointly approved isolation design. The viable direction is an isolated runtime with a minimal fixture-only working directory, no host mounts or credential files, disabled general-purpose tools, and allowlisted gateway/provider channels. A trusted broker must scope every browser operation, retain authoritative evidence and reserve spend before the request. The transport must verify hard termination and report uncertain charges even if the backend disappears. If the CLI cannot meet those constraints, evaluate another instructor-approved harness with constrained tool registration.

Before live work, confirm the course interpretation in the [instructor approval record](INSTRUCTOR_APPROVAL.md), obtain explicit provider, model and budget authorization, complete isolation review, and agree on V2 evidence and usage projection with Elad. Keep the mock path and its contract tests as independent evidence.
