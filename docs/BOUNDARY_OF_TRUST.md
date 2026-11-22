# Boundary-of-trust card

**Partially validated.** The browser, verifier and report boundaries have adversarial evidence (see [SECURITY_EVIDENCE](SECURITY_EVIDENCE.md)). The control-plane, ledger, escalation and artifact-access boundaries are still unvalidated. This card is not a security certification.

| Boundary | Trusted authority | Untrusted input | Enforcement / current status |
|---|---|---|---|
| User → API | Operator-approved test scope | Target URL, objectives, consent claims | Typed request and exact local origin implemented; ownership proof/auth planned |
| Control plane → worker | Immutable scope, resource budget and task contract | Worker suggestions/output | Schema and timeout implemented; capability tokens/process isolation planned |
| Web → agent | System policy stays outside page content | DOM, text, screenshots, instructions on pages | Validated against a fully obedient agent: injected instructions cannot widen scope, exfiltrate the canary, or reach denied endpoints (tests/security). Whether a model *believes* injected text is not tested here; the gate still rejects unreproduced claims |
| Worker → tools | Browser gateway action allowlist | Model tool arguments | `src/browser/gateway.py`: typed actions, per-request origin/path/method policy, per-hop redirect checks, download/WebSocket/popup denial, destructive-control block, secret refs. Not yet used by the Login worker or harnesses. OS egress planned |
| Detector → verifier | Independent oracle and reproduction policy | Candidate claim and proposed steps | `src/verification`: evidence hash/provenance checks, reset, fresh-context replay and oracles, HMAC-signed verdicts, gate publishes only signed `reproduced`. Claims are labeled untrusted in reports. Control-plane wiring planned |
| Provider → ledger | Approved rate card and aggregate cap | Usage/failure claims | No providers integrated; current zero-cost field only |
| Human → escalation | Named authorized approver and scoped decision | Requested action and rationale | Durable approval/expiry not implemented |
| Artifacts → reader | Job/attempt ownership and retention policy | Page content, screenshots, traces | Local ignored files; access control/redaction planned |

Assets: staging credentials, API keys, budget, benchmark ground truth, reports and user data. Prohibited authority transfers: a page cannot expand origin scope; a worker cannot approve its own finding or spending; a reporter cannot override a verification verdict; a model cannot grant human approval. Hidden evaluation labels cannot enter test workers' context.

Current blast radius: one local benchmark, one dispatcher and a local artifact directory. API must stay loopback-only. There are no production accounts, provider keys or real purchases. Residual risks: artifact leakage, malicious code in a replaced local benchmark, absent OS egress restrictions, missing auth, native process hangs and untested AI defenses.

Validation evidence required: blocked private/metadata/redirect/DNS requests, prompt injection failures, synthetic secret canaries, denied destructive actions, concurrent budget enforcement, verifier independence and explicit human approval expiry. Owner: both leads; review again before external-target support. Validation results and exceptions must be linked here, including failures.

## Validation results (2026-11-21, Issue #11)

Evidence: `tests/security/test_adversarial.py`, 16 cases, plus the gateway, verifier and report suites. The details, including the three failures found and fixed, are in [SECURITY_EVIDENCE](SECURITY_EVIDENCE.md).

Residual risks:
- **In-scope exfiltration.** A hostile target can read a password it is given and send it to its own origin. The gateway cannot tell that apart from normal login traffic. Only synthetic credentials are ever injected.
- **Screenshots.** Inputs that received a secret are masked, but text a page renders elsewhere is not.
- **Destructive endpoints.** The name heuristics are bypassable, as the innocent "Continue" button showed. The `denied_path_prefixes` scope is the real control, so operators must list destructive paths per target.
- **Below the browser.** Preconnect and DNS prefetch can open sockets without sending a request. OS egress isolation is still planned: @WaseemGhanem98, please review with me.
- **Model behavior.** No live model has been tested. A model may still report a false pass. Only the verifier and gate protect against false bugs.

Rollout rule: any scope violation or canary leak in this suite blocks external-target support.

