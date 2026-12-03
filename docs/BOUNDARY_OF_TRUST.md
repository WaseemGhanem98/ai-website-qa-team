# Boundary-of-trust card

**Partially validated.** The browser, verifier and report boundaries have adversarial evidence (see [SECURITY_EVIDENCE](SECURITY_EVIDENCE.md)). The isolated mock path has local evidence for the worker, lease, ledger, approval and artifact boundaries. The isolated launch's live provider boundary remains blocked. The opt-in AI-model detector (#103) calls OpenAI outside that isolation (see Provider → ledger). This card is not a security certification.

| Boundary | Trusted authority | Untrusted input | Enforcement / current status |
|---|---|---|---|
| User → API | Operator-approved test scope | Target URL, objectives, consent claims | Typed request and exact local origin implemented. The API has no authentication and must stay loopback-only. The web tier (`frontend/web`) adds logins, sessions, CSRF tokens, tenant isolation and an authorization attestation per job. Failed-login limits per username and per client are in #38. Ownership proof of external targets is planned |
| Control plane → worker | Immutable scope, resource budget and task contract | Worker suggestions/output | Typed scope and results, SQLite leases, timeout and fenced terminal writes. The operator-composed mock Cart path uses a per-attempt Unix capability, Linux user/PID/mount/network namespaces and private scratch. Shared process-tree quotas require cgroup delegation |
| Web → agent | System policy stays outside page content | DOM, text, screenshots, instructions on pages | Validated against a fully obedient agent: injected instructions cannot widen scope, exfiltrate the canary, or reach denied endpoints (tests/security). Whether a model *believes* injected text is not tested here; the gate still rejects unreproduced claims |
| Worker → tools | Browser gateway action allowlist | Model tool arguments | `src/browser/gateway.py`: typed actions, per-request origin/path/method policy, per-hop redirect checks, download/WebSocket/popup denial, destructive-control block, secret refs. Used by the Login worker (`src/browser/login.py`), the shop detector and the verifier; harnesses get it through `gateway_factory` (`src/browser/tools.py`). In #35: `worker-src 'none'` on every document, a deny-all egress sink for requests that skip routing, and no non-proxied WebRTC UDP. The isolated mock Cart Chromium also has its own network namespace. Unrouted traffic is dropped without reaching the host-side sink |
| Detector → verifier | Independent oracle and reproduction policy | Candidate claim and proposed steps | `src/verification`: evidence hash/provenance checks, reset, fresh-context replay and oracles, HMAC-signed verdicts, gate publishes only signed `reproduced`. Claims are labeled untrusted in reports. The API runs `VerificationService` beside the dispatcher, reading jobs read-only and writing its own `reports` table (ADR-011). Reports keep rejected claims apart from findings (#41) |
| Provider → ledger | Approved rate card and aggregate cap | Usage/failure claims | The mock OpenAI adapter requires explicit synthetic credentials. The broker uses an attempt-bound durable hold before each mock transport call and settles complete known usage. Unknown or partial usage retains the hold. Offline reconciliation records a receipt digest and actor. The opt-in AI-model detector (#103) is a separate live path without that isolation. The API gives its worker the path of an owner-only key file, never the key, and the worker sends the key only in the request header to the pinned model. Each request is reserved against a per-check cap and a total cap before it is sent, and a request larger than its reservation is refused. Spend is settled at the pinned rate card and not reconciled with the provider's records. Nothing restricts that worker's egress to the provider. A live broker, restricted provider egress and authenticated receipt collection remain pending |
| Human → escalation | Named authorized approver and scoped decision | Requested action and rationale | SQLite exact-scope approval, expiry, denial, consumption and cancellation exist. The optional mock launch consumes its model-run grant atomically with the first hold and checks expiry and scope before each turn. Trusted host code supplies operator identity. Public operator authentication and live activation remain pending |
| Artifacts → reader | Job/attempt ownership and retention policy | Page content, screenshots, traces | Local ignored files. The web tier serves a job's screenshots only to its tenant, never traces or inputs that received a secret. Verified-report evidence is served by report index, and only when its SHA-256 matches the signed verdict (#36). Retention policy and redaction beyond secret masking are planned |

Assets: staging credentials, API keys, budget, benchmark ground truth, reports and user data. Prohibited authority transfers: a page cannot expand origin scope; a worker cannot approve its own finding or spending; a reporter cannot override a verification verdict; a model cannot grant human approval. Hidden evaluation labels cannot enter test workers' context.

Current blast radius: one local benchmark, one dispatcher and a local artifact directory. API must stay loopback-only. There are no production accounts or real purchases. One provider key exists, for the opt-in AI-model detector. It sits in an owner-only file that git ignores, and the AI worker process reads it. Residual risks: a provider key readable by that worker process, artifact leakage, malicious code in a replaced local benchmark, missing verified provider egress and broader verifier isolation, an unauthenticated API (loopback only; the web tier authenticates), native process hangs and untested AI defenses.

Validation evidence required: blocked private/metadata/redirect/DNS requests, prompt injection failures, synthetic secret canaries, denied destructive actions, concurrent budget enforcement, verifier independence and explicit human approval expiry. Owner: both leads; review again before external-target support. Validation results and exceptions must be linked here, including failures.

## Validation results (2026-11-21, Issue #11)

Evidence: `tests/security/test_adversarial.py`, 16 cases, plus the gateway, verifier and report suites. The details, including the three failures found and fixed, are in [SECURITY_EVIDENCE](SECURITY_EVIDENCE.md).

Residual risks:
- **In-scope exfiltration.** A hostile target can read a password it is given and send it to its own origin. The gateway cannot tell that apart from normal login traffic. Only synthetic credentials are ever injected.
- **Screenshots.** Inputs that received a secret are masked, but text a page renders elsewhere is not.
- **Destructive endpoints.** The name heuristics are bypassable, as the innocent "Continue" button showed. The `denied_path_prefixes` scope is the real control, so operators must list destructive paths per target.
- **Below the browser.** Preconnect and DNS prefetch can open sockets without sending a request. The #35 egress sink refuses requests that skip routing, but it cannot stop a socket or DNS lookup that never becomes a request. The isolated Cart Chromium drops this traffic at its private network namespace. Its host-side sink does not record those denials. Other gateways retain their existing routing and sink controls.
- **Model behavior.** Updated 2026-12-03: a live model (`gpt-5.4-mini`) has now run 126 matched trials on the benchmark ([MODEL_EVALUATION.md](MODEL_EVALUATION.md#results)). It reported a pass on 11 of 36 and 9 of 35 journeys that held a seeded defect (false passes), and raised false alarms on 1–2% of journeys without one. The verifier and gate rejected every false alarm. Nothing protects against a false pass except more coverage. No injected-instruction test has been run against the live model, so whether a model believes injected text is still untested.

Rollout rule: any scope violation or canary leak in this suite blocks external-target support.

## Validation results (2026-11-23 to 2026-11-24, open PRs)

These protections are in open PRs and are not merged yet. Each has a test that was red before its fix.

| PR | Boundary | Finding | Fix |
|---|---|---|---|
| #35 | Worker → tools | `SharedWorker` requests skipped context routes and reached denied paths | `worker-src 'none'`, combined with the site's own CSP |
| #35 | Worker → tools | Speculation-rules prefetch/prerender and audio-worklet `addModule` reached denied paths, and prefetch reached another origin | A deny-all egress sink on 127.0.0.1; Chromium sends unrouted requests there, and the sink refuses and records them |
| #35 | Worker → tools | WebRTC STUN packets reached a local UDP listener | `--force-webrtc-ip-handling-policy=disable_non_proxied_udp` |
| #36 | Artifacts → reader | Evidence was addressed by path | Served by report index and SHA-256 match only |
| #38 | User → API (web tier) | No limit on failed logins | 5 per username and 20 per client per 15 minutes, stored in SQLite |
| #38 | User → API (web tier) | A local client could forge `X-Forwarded-For` and skip the per-client limit. Found first by Waseem's #40 | `scripts.run_web` turns off uvicorn's proxy headers; tested on a real server |

Still open on these boundaries: behind a reverse proxy every user shares one client-limit key, and the web tier's limits do not protect the API, which has no authentication of its own.

The three Waseem-owned rows above reflect the isolated mock launch and the offline release preflight. See [First-model launch readiness](FIRST_MODEL_LAUNCH_READINESS.md) for current evidence, approvals, and blockers. Joint review is pending.
