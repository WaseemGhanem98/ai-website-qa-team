# Product Requirements Document

Status: proposed product; local foundation implemented. Workload approved by the instructor on 2026-11-22 (see INSTRUCTOR_APPROVAL); the updated spec was approved at office hours on 2026-11-23 (docs/spec/). Aligning this PRD with that spec is pending. Owner: TischTeam.

## Executive summary and problem

Website owners need repeatable journey testing with useful evidence rather than speculative AI bug lists. AI Website QA Team will let an authorized user submit a scoped website and Login, Search or Shopping Cart objectives, observe agent execution, and receive independently reproduced findings. The academic contribution is an L4 meta-harness controlling finished workers from two harness types, rather than merely prompting several agents.

## Users and stories

Primary users are small web application teams and QA engineers with staging environments. An external class reviewer should eventually run the product without developer intervention. A developer wants to replay a failed login with screenshots; a QA engineer wants to compare parallel coverage against a single worker; an operator wants to stop a worker or approve an escalation before a consequential action.

## Goals and non-goals

Goals: trustworthy evidence, bounded autonomy, controlled comparison, usable reports and explicit uncertainty. Non-goals: exhaustive website coverage, penetration testing, CAPTCHA/MFA bypass, real purchases, arbitrary third-party browsing, production credentials, guaranteed discovery, mobile/native apps, or self-authorizing agents. Multi-agent superiority is a hypothesis, not a product claim.

## Core workflow

User authenticates (planned), proves/attests authorization and chooses a scoped staging origin; selects journeys and bounds; submits a job; sees queued/running/escalated status; can cancel; receives an execution report with passed checks, verified bugs, unresolved candidates and infrastructure failures separated. A verifier uses a clean context to reproduce each candidate before the final bug list. Uncertain/unsafe cases escalate to a human; no response means pause or terminate, not approval.

## Functional requirements

| ID | Requirement | Acceptance evidence | Status |
|---|---|---|---|
| FR-01 | Accept authorized scoped jobs with schema validation | Invalid targets/consent rejected | Local only implemented |
| FR-02 | Persist and dispatch queued jobs atomically | FIFO claim and reopened DB tests | Implemented |
| FR-03 | Register workers and manage start/status/cancel/resume | Lifecycle contract and timeout tests | Basic local implementation |
| FR-04 | Support team-built and production harnesses | Same task contract exercised by both | Planned; instructor confirmation |
| FR-05 | Run Login, Search and Cart journeys | Healthy and defective oracles per journey | Login implemented; others planned |
| FR-06 | Capture screenshots, action traces and reproduction steps | Artifact files tied to attempt | Local Login implemented |
| FR-07 | Independently verify at fan-in | Separate actor/context rejects unreproduced claims | Verifier and signed-verdict gate implemented and tested against the shop; not yet wired into the control plane |
| FR-08 | Generate evidence-linked severity reports | JSON and UI distinguish verified/candidate/failure | Structured report and Markdown rendering implemented; UI planned |
| FR-09 | Reserve and reconcile aggregate worker cost | Concurrent requests cannot overspend | Planned; current worker records zero |
| FR-10 | Human escalation and approval | Durable request, response, expiry and audit trail | Planned |
| FR-11 | Parallel specialist pipeline with arbitration | Multiple workers, clean verifier and fan-in gate | Planned |
| FR-12 | Compare single/multi and repeated reliability | Reproducible evaluation export | Planned |
| FR-13 | Maintain shared artifacts/state with access control | Attempt provenance and isolation tests | Local references implemented; access control planned |

## Journey and browser requirements

Login: valid credentials reach authenticated state, invalid credentials fail safely, logout clears session (latter cases planned). Search: known query, empty/no-result queries and result navigation. Cart: add/remove, quantities, persisted state and totals; never submit a payment. Each journey needs an explicit expected-behavior oracle and clean/seeded-defect variants. Current Login fixture is a synthetic client-side behavior test, not real authentication coverage.

Use Playwright isolated contexts, stable locators, bounded action/navigation waits, sandboxed Chromium and restricted tool actions. Credentials should be injected by a gateway without entering model context. Evidence must record job/attempt/worker, expected/observed state, sanitized steps, screenshots, trace references and timestamps. Capture failures are infrastructure failures rather than bugs. Reporter must not upgrade candidates to verified findings.

## Non-functional requirements

NFR-01: Fail closed on out-of-scope actions; enforce network policy below the model. NFR-02: A completed run has schema-valid results and attributable evidence. NFR-03: Queue transitions and cost reservations are transactional. NFR-04: Bound wall-clock time, actions, concurrency, artifact volume and spend; final thresholds established in evaluation. NFR-05: Reproducible setup and offline unit tests in CI. NFR-06: Authenticated access, tenant separation, retention/deletion and secret redaction before external release. NFR-07: Report task completion and failure rates with denominators, including unsuccessful runs. No availability or latency SLA is claimed yet.

## Security and acceptance

Page text and worker output cannot modify system policy, target scope, secrets, budgets or verification verdicts. Human approval is required for sensitive actions beyond predefined test mutations. See SECURITY and BOUNDARY_OF_TRUST.

MVP acceptance: an outside user can run approved staging journeys end to end, observe/cancel jobs, receive independently reproduced findings with evidence, and understand limitations. Both harnesses, bounded costs, escalation, single/multi comparison and repeated/adversarial evaluations must pass agreed criteria. Iteration 1 acceptance is narrower: real local login browser execution, persistent queue, API and automated tests. It does not establish product MVP completion.

Future: accessibility checks, authenticated staging vaults, richer journey editor, cross-browser checks, scheduled regression runs and integrations. Known limits: dynamic selectors, non-deterministic apps, anti-bot/MFA flows, incomplete oracles, flaky infrastructure, privacy in screenshots and model variation. Arbitrary websites cannot be promised safe or reliable support.
