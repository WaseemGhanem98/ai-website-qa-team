# Phased roadmap

Ownership is proposed, not acceptance. Dates should be agreed against the actual course deadline. Each phase is a GitHub milestone.

| Phase | Deliverables | Dependencies | Acceptance criteria | Owner |
|---|---|---|---|---|
| 1 Foundation and architecture | Private repo/access, PRD/contracts, Studio 6 analysis, API/queue and Login slice | GitHub access; instructor decision tracked separately | First-milestone checklist in HANDOFF, CI, reviewable PR | Waseem; Elad reviews |
| 2 Controlled benchmark | Search/Cart, healthy and seeded defects, reset mechanism, hidden manifest isolation | 1; approved evaluation design | Deterministic tests distinguish each defect and clean control, manifest unavailable to workers | Elad |
| 3 Worker/browser integration | Finished team runtime and production adapter, scoped browser action gateway | 1, controlled fixture; harness interpretation confirmed | Both adapters execute same contract, cancel/status tests, no paid unit tests | Waseem adapters; Elad gateway |
| 4 Full Control Plane | Multi-task fan-out, process supervision, leases/checkpoints, aggregate ledger, durable escalation | 3 | Start/monitor/kill/resume, cost/race/failure tests, bounded retry and approvals | Waseem |
| 5 Verification and reports | Independent reproducer, gate, candidate/verified separation, evidence reports | 2–4 | Fresh actor/context accepts true defect, rejects false claim; no gate bypass | Elad; Waseem gate integration |
| 6 User-facing interface | Next.js UI, authenticated job creation/progress/report and onboarding | Stable 4–5 API; auth/security design | Outside-class user completes controlled workflow without developer assistance | Elad |
| 7 Evaluation/adversarial testing | Matched single/multi repeated runs, fault/injection/exfiltration tests, measured analysis | 2–6; approved paid budget if needed | Frozen benchmark, full denominators, failure receipts, trust-card validation | Waseem evaluation; Elad oracles/security |
| 8 Demonstration/submission | Demo rehearsal, honest limitations, individual reflections and course mapping | 7; instructor approval resolved | Reproducible demo, both harnesses, measurement report, human correction evidence | Shared |

Integration contracts should be agreed before simultaneous work across ownership boundaries. Keep each PR limited to its own acceptance criteria. Do not advance to paid or external-site experiments merely because local tests pass.
