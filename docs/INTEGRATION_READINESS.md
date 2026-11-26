# Integration readiness

This is a controlled localhost demo candidate. The public API defaults to the deterministic Login fixture or the no-cost shop baseline. The integration test injects two scripted TeamAgentWorkers, their job and run budgets, and the existing sandboxed Playwright gateway. They run Search and Cart concurrently, persist unverified V2 findings and usage, and pass the findings to the independent verification service. The production harness adapter remains a test-double boundary.

## Source provenance and composition

Base: `24e312e93b9f431b96241620e1c2b82c20ae58fe` (`origin/main` when fetched). Every row is an applied base-to-head delta, in order. No PR merge commit or preview tree was imported. The preview head is absent from the candidate's ancestry.

| PR | Actual base snapshot | Source PR head | Candidate replay |
|---|---|---|---|
| 17 | main `24e312e` | `d353ff2` | `c0c4cdf` |
| 15 | main `24e312e` | `e214780` | `efd681e` |
| 16 | main `24e312e` | `0c3b525` | `b7de1d6` |
| 18 | main `24e312e` | `15793ea` | `e15df8c` |
| 19 | #18 `15793ea` | `7392880` | `98d8365` |
| 20 | #19 `7392880` | `131c812` | `cfc69db` |
| 21 | #20 `131c812` | `ac63767` | `00f7aa3` |
| 22 | main `24e312e` | `15aed36` | `7d883b9` |
| 23 | #18 `15793ea` | `38e2c1e` | `a196934` |
| 24 | #21 `ac63767` | `4bacb9a` | `4ebe59f` |
| 28 | main `24e312e` | `f30d34a` | `6cbefa0` |
| 26 | #25 `fbc5543`, diff base only | `401f5ef` | `e4b66e9` |
| 27 | #26 `401f5ef` | `4c783a9` | `b1d1627` |
| 29 | #15 `e214780` | `205f0f2` | `014efe3` |
| 30 | #27 `4c783a9` | `6a6b055` | `4fb471a` |
| 31 | #15 `e214780` | `bbdb921` | `5a4aab9` |

Source patches applied cleanly with three-way context. Independently appended development episodes overlapped, so new entries were appended in replay order to retain both authors' records. #26 provides the minimal V2 API, baseline and verification-service delta over the old preview. The separate, test-only correction described by `fbc5543` was reapplied on this branch after reproducing the failure. No ambiguous business-logic conflict was resolved by picking a side. Source changes beyond replay are listed below. Python 3.12 is the CI target. Local validation used 3.12.12. The frozen lock carries Playwright 1.65.2, FastAPI 0.165.0 and httpx 0.28.1. No security or test configuration was relaxed.

At review time, all source PR heads #15–#31 showed passing checks. #15 and #16 showed approved. #30 had an unresolved automated finding on absent usage receipts. This branch fixes it without editing #30. Other source approvals do not apply automatically to this candidate.

## Integration corrections and evidence

| Boundary | Reproduction and correction |
|---|---|
| Resume #15 + #16 | The existing combined test failed at `retry_not_authorized`. The synthetic job now explicitly opts into retry. Production defaults and stop-confirmation requirements are unchanged. |
| Finding references and files | The V1 Worker bridge had no scoped evidence projection. V2 gateway mode retains the decorated reference in the Finding and uses actual attempt-owned paths for screenshot and agent trace. Foreign attempt, missing screenshot, changed bytes and outward trace symlink tests reject publication. Projection preserves usage and leaves the finding unverified. |
| Verification inputs | Malformed JSON escaped candidate rejection, while an outward log symlink and an inverted range were accepted. The candidate and verifier now share a bounded, attempt-owned log reader with record identity checks. Candidate ingestion validates the screenshot record, range, identity and digest. **Joint review requested** for changes in Elad-owned candidate and verifier modules. |
| Signed gate | A valid verdict was applied twice when two candidates shared one job/attempt/finding identity. The gate rejects all ambiguous duplicates while retaining original signature checks. **Joint review requested** for the Elad-owned gate change. |
| Popup pre-fetch boundary | The full suite and narrowed loopback fixture recorded a popup request reaching the same-origin canary before Playwright announced its page. The gateway now denies unknown or non-managed page requests before fetch and waits for scheduled popup closes at the action boundary. The test retains zero WebSocket hits, denial checks and the one-page assertion, and adds zero popup endpoint hits. **Joint review requested** for the Elad-owned gateway edit. |
| Spend guard | A direct OpenAI adapter call reached mock transport without the ledger. It now requires a single-use authorization scoped to that adapter and asyncio task after durable reservation. Mock billed usage is settled before the result publishes. Unknown usage after failure, timeout or termination remains uncertain. |
| Approval revocation | The policy service's original contract did not bind consent to a running job. The live-attempt requirement is persisted on each approval. Decision and consumption check the same SQLite job and lease transactionally, including after restart with default service settings. Inactive attempts are rejected and their unused grants are revoked. HTTP routes, tenant-to-job authorization and real action consumers are still disabled. |
| Evaluation receipts | Executor exceptions incorrectly counted as observed zero usage. They now increment missing usage. The original scoring and strict attribution xfail are preserved. |

Trust checks exercised by the existing suite include prompt injection against constrained browser controls, redirect scope, secret redaction, forged verdicts, screenshot mutation, hidden-manifest placement/imports, tenant isolation and CSRF. The process tests cover concurrent claims, cancellation, timeout, Linux supervisor death, stale attempt fencing and unsafe retry denial. The new real-browser integration pins a parallel Search/Cart flow through ledger, worker, independent verifier, signed gate and durable report rows. Unit, mock-provider and real-browser coverage are distinct.

## Limits that matter for release

- Loopback and trusted fixture workers only. The Playwright sandbox remains enabled. Browser routing is an application control. Host filesystem/network separation and full descendant containment are incomplete. The process worker and verifier share a trusted OS identity and artifact store. Integrity checks assume a trusted writer. A host process that can alter both the log and the artifact is outside the demonstrated trust boundary.
- SQLite leases protect result publication. They do not guarantee exactly-once external actions. Uncertain attempts are quarantined. The demo's safe retry choice applies to the synthetic benchmark.
- Verdicts are signed and checked against candidate identity, including attempt. The report database is trusted storage. The current verifier may credit a vague or unrelated claim for a different seeded defect in the same journey. The fixed vague control and the strict xfail reproduce this. Recall and precision describe journey-oracle credit for observed trials. Runtime, completion and reliability characterize the offline harness/test environment. No bug-level or real-model performance follows from these numbers.
- The current OpenAI callable and priced AgentHarness path are guarded. No real provider was invoked. Production harness transport, cross-process provider wiring, crash reconciliation, authenticated approval routing and tenant identity binding remain pending. The injected team worker is an offline test and demonstration path. The default API does not start model-backed jobs.
- The evaluation runner retains the existing scorer and keeps the manifest on the evaluator side. Trusted Python callbacks share a process in tests. Isolation of a future real detector from the hidden files and oracle modules still needs verification.

## Demo and future incorporation

Use `uv sync --frozen --python 3.12` and `uv run playwright install chromium`. Run `uv run python -m scripts.demo_pipeline` for the existing no-cost seeded/clean report demo. Run `uv run pytest -q tests/integration/test_release_pipeline.py tests/evaluation/test_vague_control.py` for the parallel scripted and attribution controls. For the web demo follow the loopback shop/API/web commands in HANDOFF_TO_WASEEM, with synthetic accounts.

Review order: #17/#28, #15/#16 with the test-only resume opt-in in the second change, #18, #19, #20, #21, #23, #24 and #22. Then review #26, #27, #29, #30, #31 and the integration-only corrections. #25 is never merged. **Recommended incorporation, after explicit approval:** review all these deltas in this one candidate, then incorporate this branch once. Do not also merge the already replayed PRs on top. If the team chooses individual PRs instead, use that dependency order with reviewed merge commits, move #26 to the accepted component base without importing #25, and carry only the integration corrections in a follow-up.

Elad and Waseem should approve V2 evidence and usage projection, the gateway, verifier and gate hardening edits, and operator authentication and tenant binding. The instructor, provider and explicit budget approvals remain prerequisites for a live production harness. Agree on candidate-to-oracle attribution before freezing scientific claims.
