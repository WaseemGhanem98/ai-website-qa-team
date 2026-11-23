# Architecture

## System and communication

```mermaid
flowchart TD
  UI[Web frontend — planned] --> API[FastAPI — implemented locally]
  API --> CP[Control plane — leased dispatch]
  CP --> Q[(SQLite queue and job state)]
  CP --> LM[Lifecycle manager — supervised POSIX children]
  LM --> T[Team harness adapter — integration pending]
  LM --> P[Production harness adapter — planned]
  LM --> D[Deterministic Login worker — implemented]
  T --> G[Browser gateway — implemented, not yet wired to workers]
  P --> G
  D --> G
  G --> W[Authorized target / local benchmark: Login fixture and shop with 12 seeded defects]
  D --> A[Local artifacts — implemented]
  T --> A
  P --> A
  A --> V[Independent verifier — implemented, not wired]
  V --> R[Report fan-in gate — implemented, not wired]
  CP --> C[Shared cost ledger — planned]
  CP --> H[Human escalation — planned]
  E[Evaluation runner — planned] --> API
```

FastAPI validates the local benchmark scope and persists PENDING jobs. One supervisor runs a configurable number of dispatch lanes, with one active attempt per registered worker instance. SQLite uses a write transaction to claim each job and insert its attempt record. The Login worker runs in a fresh POSIX process per attempt. Its scoped browser behavior and structured V1 result stay the same. See [worker lifecycle](WORKER_LIFECYCLE.md) for the scheduling, recovery and safety guarantees.

Internal batch fan-out commits independent jobs together. Fan-in reads a consistent snapshot of their outcomes and attempt evidence. Independent verification, specialist selection, reporting and the shared cost ledger remain separate work.

## Worker contract

`src/harnesses/base.py` defines async `start(task: Job) -> Result`, `status(job_id) -> str`, `cancel(job_id) -> None`, `resume(job_id) -> None`, and stable `name`. Generic in-process workers remain supported with cooperative cancellation. The process adapter invokes the same contract inside a supervised child and escalates cancellation to OS signals. SQLite is authoritative for job/attempt status. Process-local status is advisory.

An explicit resume restarts the journey from step one under the same job ID with a new attempt number and artifact directory. Once a job has started, resume requires a trusted retry-safe designation and a recorded stop for the prior attempt. Browser sessions and model conversations are ephemeral. The proposed V2 usage and gateway contracts are unaffected. Team and production harness integration depend on Issues #3 and #5.

## State machine and lifecycle

```mermaid
stateDiagram-v2
  [*] --> PENDING
  PENDING --> RUNNING: transactional claim
  PENDING --> CANCELLED: human cancel
  RUNNING --> COMPLETED: validated result persisted
  RUNNING --> FAILED: worker error or expired lease
  RUNNING --> TIMED_OUT: deadline
  RUNNING --> CANCELLED: cancel or orderly dispatcher shutdown
  FAILED --> PENDING: explicit safe resume after confirmed stop
  TIMED_OUT --> PENDING: explicit safe resume after confirmed stop
  CANCELLED --> PENDING: resume if safe and stopped, or never started
```

COMPLETED means that a validated result was recorded by the current lease holder. A lost or timed-out attempt is inconclusive. Batch collection does not independently verify findings.

## Persistence and limits

The supervisor renews active leases and detects stale attempts at startup and while running. The current attempt number, ownership token and an unexpired lease fence terminal writes. Stale attempts are quarantined, and untouched queued work remains eligible after restart. SQLite transactions prevent duplicate claims and overwrite by stale workers. External side effects cannot be rolled back by SQLite. Job-specific idempotency or confirmed safe replay remains a prerequisite for future automatic retries.

Run one supervisor per database. The concurrency cap applies to that supervisor. Supervised children run trusted local code under the service identity. Stronger isolation, checkpoint recovery, cross-process quotas, tenant access control and durable cost settlement remain planned.
