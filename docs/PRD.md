# Product Requirements Document

Status: proposed product; local foundation implemented. Workload approved by the instructor on 2026-11-22 (see INSTRUCTOR_APPROVAL); the updated spec was approved at office hours on 2026-11-23 (docs/spec/). Aligning this PRD with that spec is pending. Owner: TischTeam.

## Executive summary and problem

Website owners need repeatable journey testing with useful evidence rather than speculative AI bug lists. AI Website QA Team will let an authorized user submit a scoped website and Login, Search or Shopping Cart objectives, observe agent execution, and receive independently reproduced findings. The academic contribution is an L4 meta-harness controlling finished workers from two harness types, rather than merely prompting several agents.

## Users and stories

Primary users are small web application teams and QA engineers with staging environments. An external class reviewer should eventually run the product without developer intervention. A developer wants to replay a failed login with screenshots; a QA engineer wants to compare parallel coverage against a single worker; an operator wants to stop a worker or approve an escalation before a consequential action.

## Goals and non-goals

Goals: trustworthy evidence, bounded autonomy, controlled comparison, usable reports and explicit uncertainty. Non-goals: exhaustive website coverage, penetration testing, CAPTCHA/MFA bypass, real purchases, arbitrary third-party browsing, production credentials, guaranteed discovery, mobile/native apps, or self-authorizing agents. Multi-agent superiority is a hypothesis, not a product claim.

## Core workflow

In the current offline workflow, a user signs in to the web tier, attests authorization for the operator-configured loopback benchmark, selects a journey and submits a job. The intended staging workflow adds scoped origin selection and configurable bounds. The user can view job status and cancel a running job. The report separates passed checks, verified bugs, unresolved candidates and infrastructure failures. The verifier uses a fresh browser context to check candidates before the verified findings list. The intended escalation policy pauses or terminates uncertain or unsafe work until an operator approves it.

## Functional requirements

| ID | Requirement | Acceptance evidence | Status |
|---|---|---|---|
| FR-01 | Accept authorized scoped jobs with schema validation | Invalid targets/consent rejected | Local only implemented |
| FR-02 | Persist and dispatch queued jobs atomically | FIFO claim and reopened DB tests | Implemented |
| FR-03 | Register workers and manage start/status/cancel/resume | Lifecycle contract and timeout tests | Basic local implementation |
| FR-04 | Support team-built and production harnesses | Same task contract exercised by both | Planned; instructor confirmation |
| FR-05 | Run Login, Search and Cart journeys | Healthy and defective oracles per journey | Implemented in the shop benchmark: 12 seeded defects across the three journeys, one oracle each (`test_clean_shop_passes_every_oracle`, `test_each_defect_fails_its_own_oracle`). Search result navigation has no oracle yet |
| FR-06 | Capture screenshots, action traces and reproduction steps | Artifact files tied to attempt | Implemented in the browser gateway for every journey: action and network logs, screenshots and traces carry job and attempt (`test_screenshot_evidence_carries_attempt_provenance`, `test_actions_are_logged_with_ids_and_secret_never_leaks`) |
| FR-07 | Independently verify at fan-in | Separate actor/context rejects unreproduced claims | Implemented: a fresh-context verifier and a signed-verdict gate, run by the API's `VerificationService` beside the dispatcher (`tests/api/test_verification_service.py`, `test_false_claim_is_rejected`). Credit is journey-level by default; its known limit is the strict expected failure `test_unrelated_claim_is_not_credited_with_another_defect`. Replay-bound credit is an opt-in Cart pilot (`tests/verification/test_replay_assertion.py`). The default credit basis and how far the verifier is isolated from the API process (ADR-011) are open joint decisions |
| FR-08 | Generate evidence-linked severity reports | JSON and UI distinguish verified/candidate/failure | Implemented: structured report, Markdown and the web job page. Verified findings come first, claims the verifier rejected are shown apart from undecided ones, and evidence is served only when its hash matches (`test_shop_journey_shows_the_verified_report`, `test_rejected_claims_are_shown_apart_from_findings_and_undecided_claims`, `test_evidence_reader_serves_only_hashed_screenshots_inside_its_root`) |
| FR-09 | Reserve and reconcile aggregate worker cost | Concurrent holds and settled usage stay within admission ceilings | Deep Scan uses a durable shared scan cap and a separate total cap across scans. Mocked provider and cap mutation tests passed |
| FR-10 | Human escalation and approval | Durable request, response, expiry and audit trail | Planned |
| FR-11 | Run specialist and redundant agents with arbitration | Independent verified reports from overlapping workers | Swarm runs distinct journeys. Three-agent Deep Scan runs one journey and consolidates replay-verified findings with attribution. Deep Scan has offline acceptance evidence and awaits paid validation |
| FR-12 | Compare single/multi and repeated reliability | Product comparison and controlled evaluation have separate evidence | The dashboard compares same-journey Solo and Deep Scan runs on the same target. Formal reliability follows the existing preregistrations |
| FR-13 | Maintain shared artifacts/state with access control | Attempt provenance and isolation tests | Implemented for the web tier: each job's artifacts are served only to its tenant, and other tenants get 404 (`test_tenants_cannot_see_or_touch_each_others_jobs`). The API's job routes have no authentication and must be served on loopback as documented; its opt-in operator routes take per-operator bearer tokens. Retention and deletion are planned |

## Journey and browser requirements

Login: valid credentials reach authenticated state, invalid credentials fail safely, logout clears session. Search: known query, case-insensitive match, empty and no-result queries; result navigation is not yet covered. Cart: add/remove, quantities, persisted state, totals and a single discount; checkout never purchases (`test_checkout_never_purchases`). Each journey needs an explicit expected-behavior oracle and clean/seeded-defect variants. The shop's login uses server-side sessions with synthetic accounts. The original `demo_website` Login fixture is a client-side behavior test, not real authentication coverage.

Use Playwright isolated contexts, stable locators, bounded action/navigation waits, sandboxed Chromium and restricted tool actions. Credentials should be injected by a gateway without entering model context. Evidence must record job/attempt/worker, expected/observed state, sanitized steps, screenshots, trace references and timestamps. Capture failures are infrastructure failures rather than bugs. Reporter must not upgrade candidates to verified findings.

## Non-functional requirements

NFR-01: Fail closed on out-of-scope actions; enforce network policy below the model. NFR-02: A completed run has schema-valid results and attributable evidence. NFR-03: Queue transitions and cost reservations are transactional. NFR-04: Bound wall-clock time, actions, concurrency, artifact volume and spend; final thresholds established in evaluation. NFR-05: Reproducible setup and offline unit tests in CI. NFR-06: Authenticated access, tenant separation, retention/deletion and secret redaction before external release. NFR-07: Report task completion and failure rates with denominators, including unsuccessful runs. No availability or latency SLA is claimed yet.

## Security and acceptance

Page text and worker output cannot modify system policy, target scope, secrets, budgets or verification verdicts. Human approval is required for sensitive actions beyond predefined test mutations. See SECURITY and BOUNDARY_OF_TRUST.

MVP acceptance: an outside user can run approved staging journeys end to end, observe/cancel jobs, receive independently reproduced findings with evidence, and understand limitations. Both harnesses, bounded costs, escalation, single/multi comparison and repeated/adversarial evaluations must pass agreed criteria. Iteration 1 acceptance is narrower: real local login browser execution, persistent queue, API and automated tests. It does not establish product MVP completion.

Future: accessibility checks, authenticated staging vaults, richer journey editor, cross-browser checks, scheduled regression runs and integrations. Known limits: dynamic selectors, non-deterministic apps, anti-bot/MFA flows, incomplete oracles, flaky infrastructure, privacy in screenshots and model variation. Arbitrary websites cannot be promised safe or reliable support.
