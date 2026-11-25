# Budget and escalation boundary

Issue #7 is stacked on PR #15. It adds SQLite policy services and a model decorator. The public API and Elad's code are unchanged.

- A trusted caller provisions an immutable integer micro-USD cap for a tenant/job and optionally a shared tenant/evaluation run. Reservations check both in one write transaction. Retry attempts reuse the same job cap.
- A reservation holds capacity. It may only be released before the caller marks the request as possibly sent. The decorator records that transition before provider I/O. An uncertain reservation survives cancellation, transport failure and restart. A trusted caller can settle it with actual usage against the stored rate card. If the actual amount exceeds the hold, the charge is retained and the affected job and run stop authorizing new requests. Previously sent requests may still settle.
- In the opt-in attempt-bound mock path, the budget decorator uses the queue and ledger in the same database. The transaction checks the running job, current attempt, lease owner and expiry before opening an uncertain hold with the attempt number. An operator-only credential broker still needs to require this mode.
- The priced harness requires a budget decorator bound to its job. The existing per-attempt check also applies. The adapter records the configured provider, model, rate-card version, rates and returned token counts. Its conservative charge is an estimate under the approved rate card, not a provider invoice. No automatic adjustment or lease-based release exists.
- Approval scope binds tenant, job, worker, attempt, action, resource and amount. A trusted decision can approve or deny. An approved entry can be consumed once, before expiry, for that exact scope. Cancellation revokes unused grants and blocks new requests for that exact attempt. Consumption before cancellation cannot undo an external action. Approval grants do not bypass budget or gateway policy.

## Proposed operator API for joint review

| Operation | Request and response |
|---|---|
| List pending | `GET /operator/approvals`. Tenant from the authenticated session. Return approval ID, job, worker, attempt, action, resource, amount and expiry. |
| Decide | `POST /operator/approvals/{id}/decision` with `{"decision":"approved"}` or `{"decision":"denied"}`. Tenant and actor come from the authenticated session. Return current status, 404 for unknown or out-of-tenant IDs, or 409 for expired or already-decided records. |
| Audit | `GET /operator/approvals/{id}/history` with the same tenant/role checks. Return ordered event, actor and timestamp entries. |

The SQLite methods are available to trusted service code. The implementation and remaining web trust questions are recorded below.

## Issue #7 operator integration for joint review

A trusted Python host can opt in by passing `operator_tokens: Mapping[str, OperatorIdentity]` to `create_app`. Unconfigured apps have no operator routes. Provision a distinct high-entropy opaque token per operator identity. The server map supplies the tenant and actor. Requests cannot supply either field. Use a loopback listener with forwarded-header rewriting disabled. Keep credentials on the trusted server side and out of browser JavaScript and logs. The public web tier still has no escalation integration.

| Method and path | Request and successful response |
|---|---|
| `GET /operator/approvals` | Bearer authorization. Returns pending grants for that identity's tenant, each with `id`, `scope`, `state` and `expires_at`. |
| `POST /operator/approvals/{id}/decision` | Same authorization with body `{"decision":"approved"}` or `{"decision":"denied"}`. Returns the updated grant. |
| `GET /operator/approvals/{id}/history` | Same authorization. Returns ordered `event`, `actor`, and `utc_epoch` entries. |

Missing or unknown credentials return 401. Non-loopback callers and requester self-approval return 403. Unknown or foreign-tenant grants return 404. Repeated decisions, expiry, and inactive attempts return 409 with `already_decided`, `expired`, or `attempt_inactive`. Tenant ownership for these routes comes from the trusted grant record. Existing job routes and the web tier's separately stored job ownership mapping remain outside this API change.

Queue cancellation marks unused grants revoked in the same SQLite transaction, including legacy grants without live-attempt enforcement. Consumed grants and cost holds retain their audit and accounting records. Run `uv run --offline --no-sync python -m scripts.demo_escalation` for the scripted zero-cost worker demonstration. It performs a local marker action only after consuming an approved grant. Denied and expired cases leave the marker absent. Web session delegation, CSRF integration and per-job operator access need Elad's joint review.
