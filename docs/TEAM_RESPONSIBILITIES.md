# Team responsibilities

Proposed allocation from the project brief; neither a document nor an issue assignment proves that an owner accepted the work.

| Lead | Primary ownership | Responsibilities |
|---|---|---|
| Waseem Ghanem (`WaseemGhanem98`) | `src/control_plane/`, `src/harnesses/`, future `src/evaluation/`, `tests/control_plane/` | Architecture, orchestration/dispatch, worker lifecycle, team and production harnesses, cost ledger, system security, single/multi evaluation, reliability/failure experiments, final research analysis |
| Elad Hirsh (`Eladhirsh`) | `benchmark/`, `src/browser/`, future `src/verification/`, `src/reporting/`, `frontend/`, browser/integration tests | Demo website and defects, Playwright/action interface, expected-behavior oracles, independent verification, screenshots/traces, reports, frontend and end-to-end coverage |

Shared: requirements, API/contracts, integration tests, security review, documentation review, presentation and rehearsals. Waseem proposes backend schema changes in a contract PR; Elad reviews browser/verifier needs before implementation. Elad owns benchmark content and avoids control-plane edits unless agreed. Pair on integration fixes; do not silently edit each other's pending branch.

Elad’s write invitation was accepted during bootstrap: collaborator membership and write permission are confirmed, with no pending invitations. Waseem’s admin access is confirmed. Issues are assigned to both confirmed identities. Track issue dependencies and proposed owner separately from assignees.

Each member must personally write a final reflection: contributions with PR/evidence links, one agent failure, one actual human correction and its measured effect, tradeoffs, what they learned, and unresolved limitations. No individual reflections or human corrections have been fabricated by the coding agent. Reserve those records for the people who performed the review.
