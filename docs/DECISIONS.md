# Architectural decisions

- ADR-001 (2026-11-21): Python 3.12/FastAPI + SQLite + Playwright. Small local slice is easier to test than a distributed framework. One dispatcher only; migrations/leases deferred.
- ADR-002: Deterministic workers first. No paid APIs, no production harness claim. Real harnesses must implement the same versioned task/result boundary later.
- ADR-003: Local numeric-loopback fixture only. External-site support requires a separate security implementation and validation. Consent boolean is not proof of ownership.
- ADR-004: Restart-from-step-one resume with preserved job ID/attempt artifacts, not browser/model checkpoint recovery. Instructor interpretation remains pending.
- ADR-005: Candidate results never claim independent verification. Add a separate actor/context and fan-in gate before publishing verified bugs.
- ADR-006: Do not copy Studio 6 source yet. Reuse design patterns with attribution; avoid research-specific dependencies and historical rate cards.
- ADR-007: Private academic repo without a license for now. Both authors must decide redistribution terms before granting a license or making graded work public.
- ADR-008: Feature branches and explicit PR merges into protected `main`. The initial protection required one approving review and current checks. Waseem removed the repository-wide approval requirement for the offline consolidation and kept current CI checks mandatory. Joint review still applies to shared security and architecture decisions.
- ADR-009: Defer Next.js, Docker Compose, distributed queues and empty future modules. Two local processes deliver the first slice with less complexity and preserve sandboxed Chromium.
- ADR-010 (2026-11-21): The browser gateway never returns a raw 3xx to Chromium. A fulfilled redirect is followed without routing the next hop, which an experiment confirmed. Document redirects become a refresh page that starts a new, routed navigation. Subresource redirects are refused. Blocked document requests get a 204 so the page stays put.
- ADR-011 (2026-11-21): One journey per job. Multi-journey runs use `Store.fan_out`. Verification runs as a service beside the dispatcher, writing one report per (job, attempt) into its own table. In the API it does not reset the target, because a global reset would disrupt detector jobs running at the same time. It relies on a fresh browser context per oracle instead. Offline evaluation, which runs trials one at a time, still resets. Targets with global server state need a different isolation approach.
