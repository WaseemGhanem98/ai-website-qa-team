# Web UI and operator approvals

**Goal.** An authenticated, configured operator can independently review and decide an active tenant-scoped request. The browser gets a session and CSRF token. The web server owns its short-scope API bearer. The API records the actual actor. Elad owns `frontend/web/`, `scripts/run_web.py`, and its tests. API authentication and delegation constitute a **Joint Decision**.

**Starting branch.** Work from #57 `web/operator-approvals` at `019fcdff` with #54 `46eaf46` composed locally for testing. Its current GitHub base is #54's branch; GitHub reports overlapping changes against the updated base. The Round 2 integration draft contains #54 but excludes #57. Preserve #53 and #54's separate `create_app` opt-ins.

| State | Evidence |
|---|---|
| **Done and verified** | #54 enforces bearer identity, loopback peers, active attempts, expiry and atomic terminal revocation. Existing web jobs and screenshots are tenant-scoped. |
| **Implemented but awaiting integration/review** | #57 has operator-only list, decision/history, CSRF and server-side per-operator tokens. Its 15 localhost tests passed previously against the updated #54 API. |
| **Confirmed missing or failing** | Inspection confirms #57 infers identity from the pending list. An empty list supplies no tenant evidence, and the implementation never checks a same-tenant actor mismatch. The client has no explicit loopback-only credential origin, proxy isolation or redirect denial. |
| **Blocked by a joint decision** | Mapping the current web login to API tenant and audit actor, policy for file provisioning and rotation, and final approval of the frontend contract. |

## Source and checks

- `frontend/web/app.py` `_approval_routes`, `_operator_tokens`; `frontend/web/client.py` `ControlPlaneClient._call`, `pending_approvals`, `decide`, `approval_history`; `scripts/run_web.py` `_operators`.
- `src/api/operator.py` `operator_routes`, `OperatorIdentity`; `src/api/operator_config.py` `load_operator_tokens`; `src/control_plane/escalation.py`; `docs/BUDGET_AND_ESCALATION.md` is the exact identity, decision and error schema.
- On composed source, `uv run pytest -q tests/frontend/test_operator_web.py tests/control_plane/test_operator_routes.py tests/control_plane/test_integrated_app_factory.py` (the factory test lives on the draft). In the draft alone, `uv run python -m scripts.demo_escalation` and run the control-plane tests.
- For the identity gap, add a failing in-process client fixture with zero pending records and a mismatched identity. Assert the web server refuses before calling history or decision. Cover wrong tenant, wrong actor within the same tenant, and unavailable identity. This is a defensive acceptance test with synthetic tokens and fixture responses.

## In order

1. Agree with Waseem on the canonical username-to-actor mapping. Add an API identity method, require both tenant and actor before every approval view or mutation, and keep authorization checks even with an empty queue. Retain CSRF and existing job-tenant checks.
2. Make only credentialed delegation use a configured, fixed loopback origin, with no ambient proxies and no redirects. Add local tests for sanitized errors, denied requests, and no bearer exposure. Verify regular, owner-only token file, duplicate rejection and sanitized startup; keep its content out of Git and browser pages.
3. Run the current source suite and a real loopback browser approval/denial/expiry demo once the source fixes are ready. Confirm incorrect session, expired request, terminal job, nonoperator and cross-tenant cases. Inspect the corresponding audit actor and ensure ledger holds are unaffected.
4. Ask both owners to review the delegation contract in #57 and technical evidence in #54. Use the CLI scripted escalation receipt for the presentation while browser approval is pending.

**Do not modify** Elad's branch without authorization, the signed verifier or the Control Plane ledger, raw job API scope, or the live-provider readiness switch. Keep host-private configuration and one credential per operator identity. No user-entered provider keys.

**Done means** a genuine browser workflow on the composed code succeeds for the designated operator and rejects each denied flow, with real API audit, zero credential leakage, and recorded joint approval.

**Focused agent task.** On an authorized review branch compose #57 and current #54 with source attribution. Start with defensive identity binding tests, run red/green plus mutation checks, then seek review for any shared API change.

## November 26 independent integration review

Candidate #66 keeps #57 separate while actor mapping and token rotation await a joint decision. The new `bound` check in `frontend/web/app.py:358` passed a real Chromium approval and denial flow with separate loopback API and Web servers. The draft's [review](../ELAD_OFFLINE_INTEGRATION_REVIEW.md) records the tested checkout and limits.

**Confirmed availability defect.** In #57 at `d36d170`, sign in as a synthetic configured operator, stop the loopback API and open Approvals. `frontend/web/client.py:83–87` lets transport exceptions escape, so the browser receives 500. With a disposable sanitized `ApiError` translation the reproduction instead returned the controlled 502. Elad owns the upstream fix. Test a connection failure and timeout for list, history and decisions. Verify the UI neither repeats a decision nor treats a lost response as approval. Jointly review the username/actor and rotation contract before integration.
