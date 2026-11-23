# Boundary-of-trust card

**Initial proposed policy — pending validation.** This card is not a security certification.

| Boundary | Trusted authority | Untrusted input | Enforcement / current status |
|---|---|---|---|
| User → API | Operator-approved test scope | Target URL, objectives, consent claims | Typed request and exact local origin implemented; ownership proof/auth planned |
| Control plane → worker | Immutable scope, resource budget and task contract | Worker suggestions/output | Schema and timeout implemented; capability tokens/process isolation planned |
| Web → agent | System policy stays outside page content | DOM, text, screenshots, instructions on pages | Current deterministic worker follows no page instructions; AI injection defense untested |
| Worker → tools | Browser gateway action allowlist | Model tool arguments | `src/browser/gateway.py`: typed actions, per-request origin/path/method policy, per-hop redirect checks, download/WebSocket/popup denial, destructive-control block, secret refs. Not yet used by the Login worker or harnesses. OS egress planned |
| Detector → verifier | Independent oracle and reproduction policy | Candidate claim and proposed steps | `src/verification`: evidence hash/provenance checks, reset, fresh-context replay and oracles, HMAC-signed verdicts, gate publishes only signed `reproduced`. Claims are labeled untrusted in reports. Control-plane wiring planned |
| Provider → ledger | Approved rate card and aggregate cap | Usage/failure claims | No providers integrated; current zero-cost field only |
| Human → escalation | Named authorized approver and scoped decision | Requested action and rationale | Durable approval/expiry not implemented |
| Artifacts → reader | Job/attempt ownership and retention policy | Page content, screenshots, traces | Local ignored files; access control/redaction planned |

Assets: staging credentials, API keys, budget, benchmark ground truth, reports and user data. Prohibited authority transfers: a page cannot expand origin scope; a worker cannot approve its own finding or spending; a reporter cannot override a verification verdict; a model cannot grant human approval. Hidden evaluation labels cannot enter test workers' context.

Current blast radius: one local benchmark, one dispatcher and a local artifact directory. API must stay loopback-only. There are no production accounts, provider keys or real purchases. Residual risks: artifact leakage, malicious code in a replaced local benchmark, absent OS egress restrictions, missing auth, native process hangs and untested AI defenses.

Validation evidence required: blocked private/metadata/redirect/DNS requests, prompt injection failures, synthetic secret canaries, denied destructive actions, concurrent budget enforcement, verifier independence and explicit human approval expiry. Owner: both leads; review again before external-target support. Validation results and exceptions must be linked here, including failures.
