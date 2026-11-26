# #7: Cost reservations and human escalation

Read [README.md](README.md) first. It has the rules, the branch to start from and the open decisions.

## Goal (from the issue)

> Concurrent requests/retries cannot oversubscribe; uncertain charges survive restart; denial/expiry blocks the exact action.

#9's acceptance also needs this: Elad's web tier must show escalations and test "approval expiry" end to end. **Elad's escalation views are blocked on the API routes below.**

## What exists (at `389bff7`)

- **`src/control_plane/budget.py`: `BudgetLedger`.**
  - `reserve` → `mark_sent` → `settle`, or `release` before sending;
  - uncertain holds that survive restart;
  - `reconcile` with an actor and a receipt digest;
  - job and run caps checked in one write transaction;
  - an overrun freezes further spend.

  It is attempt-fenced against the queue's lease when attempt binding is on.
- **`src/control_plane/escalation.py`: `Escalations`.**
  - `ApprovalScope(tenant, job, worker, attempt, action, resource, amount_microusd)`;
  - `request(scope, ttl_seconds)`, `list_pending(tenant=)`, `decide(key, tenant=, actor=, decision=)`, `consume(key, scope)` (single use, exact scope, before expiry), `cancel_attempt(scope)` and `history(key, tenant=)`.
- **`src/control_plane/model_run.py`.** `ModelRunPolicy` and `ModelRunApproval`, which freeze one run's provider, model, rate card, ceilings and request count (#44).
- **`docs/BUDGET_AND_ESCALATION.md`.** Includes a **proposed operator API**:
  - `GET /operator/approvals`;
  - `POST /operator/approvals/{id}/decision`;
  - `GET /operator/approvals/{id}/history`.

  Tenant and actor come from the session. Unknown or out-of-tenant IDs get 404; expired or already-decided ones get 409.
- **What is not wired:**
  - `src/api/app.py` has no approval routes;
  - `ControlPlane.cancel` (`src/control_plane/engine.py`) doesn't call `Escalations.cancel_attempt`, so cancelling a job doesn't revoke its unused grants (the doc says so too);
  - the public API never constructs a ledger.

## Start here

**Read first:** `docs/BUDGET_AND_ESCALATION.md`, `src/control_plane/escalation.py`, `src/control_plane/budget.py`, `src/control_plane/engine.py` (`cancel`), `src/api/app.py`, `frontend/web/client.py` (how the web tier calls the API today).

**Interfaces you'll use:**

```python
# src/control_plane/escalation.py
scope = ApprovalScope(tenant, job, worker, attempt, action, resource, amount_microusd)
esc = Escalations(path, require_live_attempt=False)
key = esc.request(scope, ttl_seconds=...)
esc.list_pending(tenant=...) -> list[Approval]          # Approval(id, scope, state, expires_at)
esc.decide(key, tenant=..., actor=..., decision="approved" | "denied")
esc.consume(key, scope)                                  # once, exact scope, before expiry
esc.cancel_attempt(scope) -> int                         # revokes unused grants for the attempt
esc.history(key, tenant=...) -> list[ApprovalEvent]      # (event, actor, utc_epoch)

# src/api/app.py
create_app(db_path, *, auto_dispatch=True, benchmark_url=None, artifacts=None,
           concurrency=None, benchmark=None)
```

API tests use `with TestClient(create_app(str(tmp_path / "api.sqlite3"), auto_dispatch=False)) as client:` (`tests/api/test_api.py`).

**What the web tier will need from your routes** (Elad builds the pages):
- pending approvals for one tenant, with action, resource, amount and expiry as a UTC epoch;
- approve and deny that return the new state;
- history.

The web tier already handles login, sessions, CSRF and per-tenant job ownership (it answers 404 for another tenant's job). Its API client sends JSON with no auth header today, so whatever you choose for API trust, Elad adds it to `frontend/web/client.py`.

**Focused tests:**

```bash
uv run pytest -q tests/control_plane tests/api tests/harnesses
```

**Pitfalls:**
- `ApprovalScope` validates every field as an identifier and rejects attempt 0 (`invalid_attempt`).
- Approval state lives in its own tables (`approvals`, `approval_events`, `approval_cancelled_attempts`). If it shares the queue's SQLite file, use the same transaction helper (`policy_db.transaction`) so attempt fencing stays atomic.
- Expiry is checked against `time()`. Don't sleep in tests: patch the clock the way `tests/control_plane/test_governance.py::test_approval_scope_deny_expiry_and_cancel_survive_restart` does (`monkeypatch.setattr("src.control_plane.escalation.time", ...)`).

## Round 2 (2026-11-25): continue on #54

Work on [#54](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/54), branch `milestone/07-operator-escalation`, from `a8cb961`. The Round 1 tasks it finished are ticked below. Elad reviewed it at `a8cb961`. The review is a comment on the PR, and the confirmed findings are the tasks here. Use the gstack loop for each task (README, "Test-first with gstack"), and record in the dev log which skill ran.

- [ ] **Fix: a legacy grant can still be used after its attempt ends (confirmed).** Cancellation revokes legacy grants (`require_live_attempt=False`), but a timeout, failure or completion doesn't. So a worker that timed out because it ignored the stop could still spend an approved grant. It was already true on #44. Reproduction (`PYTHONPATH=.`):

  ```python
  store = Store(db)
  job = store.create(JobRequest(target_url="http://127.0.0.1:8001", authorized=True))
  _, attempt = store.claim_attempt("w", lease_seconds=60)
  esc = Escalations(store.path, require_live_attempt=False)
  scope = ApprovalScope("t", job.id, "w", attempt.number, "fixture", "r", 0)
  key = esc.request(scope, ttl_seconds=60)
  esc.decide(key, tenant="t", actor="op", decision="approved")
  store.finish(attempt, State.TIMED_OUT, error="timeout")
  esc.consume(key, scope)  # succeeds; it should raise approval_unavailable
  ```

  Test first: parametrize over timed out, failed and completed. Then revoke unused grants in the same transaction as every terminal write of a running attempt, not only on cancel. The alternative is to document legacy mode as cancel-only, which is weaker. Mutation check: remove the revoke, and the test must fail.
- [ ] **Post the route shape for Elad (Round 1, task 3, still open).** Put the exact request and response JSON for each operator route on the PR, plus how tenant and actor are passed.
- [ ] **Review Elad's web views, [#57](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/57), into this branch (joint, README decision 9).** They build on his delegation proposal:
  - each web operator has their own bearer token, held server-side (`scripts.run_web --operators PATH`), so the audit actor is the real person;
  - only the listed users may decide, and everyone else gets 404;
  - the web tier's CSRF token covers the decision POST.

  The tests run your real `create_app(operator_tokens=...)` on a loopback server. Comment on #57 if the delegation should change. Waseem decides whether it merges. Don't edit `frontend/`. Send a PR into Elad's branch instead.
- [ ] **A route that returns a token's own identity (test first).** Add `GET /operator/identity`, returning the tenant and actor for the bearer. The web tier checks tenants only on the pending records a token can see, so a token mapped to the wrong tenant shows up only once that tenant has a pending request. With this route it can refuse at login. Test: each configured token gets its own identity, and an unknown token gets 401.
- [ ] **Operator tokens for the served API.** The module-level `app = create_app()` reads no operator tokens, so `uvicorn src.api.app:app` has no approval routes, and a live demo needs a Python host. Add an opt-in file, for example `QA_OPERATOR_TOKENS=PATH` holding JSON `{"token": {"tenant": ..., "actor": ...}}` and kept outside the repository. Test first: unset means no routes, an invalid file fails at startup, and the file's contents never show up in logs.
- [ ] **The conflict with #53 in `src/api/app.py`.** See the #3 brief, Round 2.
- [ ] **Nits.**
  - Keep the layering one-way: `store.py` now imports `escalation`. A revocation hook on `Store` would remove that.
  - Add a comment that `removeprefix("Bearer ")` is case-sensitive on purpose.

## Round 1 tasks (written at `389bff7`)

- [x] **Cancel revokes grants.** Done in #54. Elad's mutation check confirmed it. Other terminal states are in Round 2. Test first: request an approval for a running job's attempt, cancel the job through `ControlPlane.cancel`, and assert `consume` now raises and `history` shows the revocation. Then wire `cancel_attempt` into the cancel path. Mutation check: remove the call and the test must fail.
- [x] **Operator routes in `src/api/app.py`,** Done in #54 (`src/api/operator.py`, a bearer-to-tenant and actor map). matching the proposal in `BUDGET_AND_ESCALATION.md`. Tests first, with `TestClient`:
  - list pending for one tenant only;
  - approve and deny;
  - 404 for another tenant's ID;
  - 409 on a second decision and on an expired one;
  - history ordered with actor and time.

  Tenant and actor are request fields the **web tier** supplies. The API has no user authentication of its own today, and the web tier owns login, sessions and CSRF (`frontend/web/app.py`). So decide, and write down in the PR, how the API trusts the web tier. One option is a shared operator token read from an environment variable and compared in constant time, with the API bound to loopback. This is an API schema and security change, so it needs Elad's review.
- [ ] **Hand the shape to Elad.** Still open. Moved to Round 2. Once the routes exist, post on the PR:
  - the exact request and response JSON;
  - how tenant and actor are passed;
  - how the web tier should authenticate.

  Elad builds the web views (list pending, approve and deny buttons, expiry shown) and the end-to-end expiry test in `tests/frontend/`. Don't edit `frontend/`.
- [x] **One escalation the demo can show.** Done in #54 (`python -m scripts.demo_escalation`). #12 needs "one human escalation" shown live. Use a scripted, zero-cost worker that requests approval before a named action, so the demo doesn't depend on a model run. Make it a test in `tests/control_plane/`: the worker blocks until approval, proceeds on approve, and stops on deny or expiry.

## Don't

- Don't let any approval bypass the ledger or the gateway. `BUDGET_AND_ESCALATION.md` already states this. Keep a test for it.
- Don't add a key-entry or credential field to any route.

## Done means

Cancel revokes grants. The operator routes exist with tenant, 404 and 409 behavior tested. Elad has the shape he needs. The four checks pass with red and green runs and the mutation check logged.
