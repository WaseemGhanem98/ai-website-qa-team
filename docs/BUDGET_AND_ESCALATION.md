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

The SQLite methods are callable by trusted service code. There are no network approval routes yet. Before enabling a consumer, agree on authentication, operator role checks, CSRF, and binding the consume and revoke paths to live attempt identity. The running Control Plane does not yet call the approval store when it cancels a job. A policy consumer must not use this standalone service as proof that a job is still active. Joint review should establish the cancellation integration and how to reconcile an uncertain reservation when the provider has no final usage. The current Login V1 bridge still rejects nonzero-cost results.
