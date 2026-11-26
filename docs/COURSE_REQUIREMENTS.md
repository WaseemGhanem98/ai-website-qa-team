# Course requirements traceability

Source: user-supplied final-project requirements on 2026-11-21. The workload and updated-spec approvals are recorded in [Instructor approval](INSTRUCTOR_APPROVAL.md).

| Requirement / rubric | Current evidence | Remaining work / owner |
|---|---|---|
| Functional correctness (40) | API, queue, Login worker and integration tests | Three journeys and full product / both |
| L4 manages finished agents | Worker contract only | Real team and production workers / Waseem |
| Two harness types | Neither real harness integrated | Integrate and demonstrate both / Waseem |
| Dispatch and queue | SQLite transactional FIFO | Multi-task scheduling, quotas / Waseem |
| Start/monitor/kill/resume | Coroutine start, state, cancel, deadline and restart retry | OS supervision, checkpoints, monitoring / Waseem |
| Shared state/artifacts | SQLite and attempt PNG/ZIP paths | Access control, history, retention / both |
| Independent fan-in verification | Fresh-context verifier, signed verdicts and enforced gate with tests for false claims, contamination and tampered evidence | Wire into the control plane pipeline / Waseem with Elad |
| Cost ledger | Zero-cost deterministic result field only | Durable reservations, reconciliation, failure costs / Waseem |
| Human escalation | Not implemented | Durable approval/expiry interface / both |
| Meaningful coordination | Serial foundation only | Specialist pipeline + arbitration / Waseem |
| Single vs multi measurements | Plan only | Matched trials, analysis / Waseem |
| Reliability (20) | Deterministic regression tests | Repeated trials, fault injection and failures / Waseem |
| Security/safety (15) | Fixed local target, restricted requests, sandbox, safe errors | Adversarial tests, egress, secrets, tenant isolation / both |
| Architecture (15) | Contracts and documented state machine | Implement lifecycle, gate and cost boundaries / both |
| Honest assessment (10) | Explicit limitations and agent log | Final evidence-linked retrospective / both |
| Coding-agent development | Current specification/change/test episode | Actual human review/corrections and subsequent episodes / both |
| Boundary-of-trust card | Initial proposed card | Validate with adversarial evidence / both |
| Individual reflection | Prompts in TEAM_RESPONSIBILITIES | Each member writes their own reflection / each |
| Outside-class usable product | Local developer runnable slice | Authenticated UI, onboarding and external-user demo / Elad |
| Alternative workload approval | Workload approved on 2026-11-22; updated spec approved at office hours on 2026-11-23 (INSTRUCTOR_APPROVAL, docs/spec/) | Align PRD with the approved spec; submission due 2026-12-11, no required format / both |

Milestone 1 status is recorded in HANDOFF. Do not equate a green foundation test suite with the final L4 rubric being satisfied.
