# Architecture

## System and communication

```mermaid
flowchart TD
  UI[Web frontend — planned] --> API[FastAPI — implemented locally]
  API --> CP[Control plane — basic implementation]
  CP --> Q[(SQLite queue and job state)]
  CP --> LM[Lifecycle manager — local asyncio subset]
  LM --> T[Team harness adapter — planned]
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

FastAPI accepts validated jobs and commits PENDING state. A lifespan-owned serial dispatcher transactionally claims one job and selects its registered worker. The worker receives an immutable typed job snapshot and returns a validated Result. SQLite stores outcome, artifact references, safe error code, timestamped transition trace and attempt number. Local PNG/ZIP files are outside Git. Polling endpoints expose status/results; artifact HTTP serving and authorization are deliberately not implemented. No frontend exists yet.

Future workers communicate only through scoped task/tool/result contracts, never by sharing arbitrary filesystem access. The coordinator plans Login/Search/Cart specialists in parallel, gathers candidate findings, sends reproduction tasks to an independent verifier, then publishes only verified findings. A separate reporter formats gate output without changing verdicts. State/events and artifact IDs connect stages; durable queue/leases replace in-process supervision when needed.

## Worker contract

`src/harnesses/base.py` defines async `start(task: Job) -> Result`, `status(job_id) -> str`, `cancel(job_id) -> None`, `resume(job_id) -> None`, and stable `name`. Engine cancellation cancels the attempt coroutine; the browser closes in a finally block. Current status is process-local adapter status; SQLite is authoritative for persisted execution state. Registration is in-memory at application startup. A deterministic worker proves contract wiring but is not the team-built finished AI harness.

Resume means an explicit retry from journey step 1, with the same job ID and a new attempt number/artifact directory on dispatch. It reloads the original request from SQLite, clears current result/error and preserves prior transition events. It does not restore browser sessions, model conversations or an instruction pointer. Retry is not automatic; operator uses resume. Old artifacts remain under prior attempt paths. Detailed attempt-result history, backoff and retry budgets remain planned.

A real adapter must normalize vendor process IDs, structured results, model usage, cancellation acknowledgements and checkpoint capability into versioned contracts. Proposed production candidate: Codex CLI, isolated without host credentials; confirm course acceptance and sandbox/tool restrictions before implementation. No SDK/CLI harness is integrated or exercised yet. Provider API calls alone do not demonstrate two harness types.

## State machine and lifecycle

```mermaid
stateDiagram-v2
  [*] --> PENDING
  PENDING --> RUNNING: transactional claim
  PENDING --> CANCELLED: human cancel
  RUNNING --> COMPLETED: validated result persisted
  RUNNING --> FAILED: worker or result error
  RUNNING --> TIMED_OUT: deadline
  RUNNING --> CANCELLED: cancel or orderly dispatcher shutdown
  FAILED --> PENDING: explicit resume
  TIMED_OUT --> PENDING: explicit resume
  CANCELLED --> PENDING: explicit resume
```

COMPLETED means execution complete, not independently verified bugs. `asyncio.wait_for` is cooperative cancellation, not an OS kill guarantee; arbitrary hung/native workers need process-level terminate/kill supervision. Future states include WAITING_FOR_HUMAN and VERIFYING; denial/expiry leads to cancellation, verification failure to unresolved candidate or bounded retry. These are not current enum states. Current worker failures persist a generic safe code; richer structured reason categories are planned.

## Persistence and limits

SQLite uses short connections, explicit transactions and `BEGIN IMMEDIATE` claims. Pending jobs and completed results survive reopening the database. Only one dispatcher/API process is supported, with serial execution. Registration and active task handles do not survive process death. Unexpected death can strand RUNNING rows; no automatic crash recovery, lease expiry, exactly-once side effects or production durability is claimed. Operator must investigate interrupted attempts before any requeue tooling is added. No database migrations, distributed dispatch, backpressure quota, artifact lifecycle service, auth or tenant isolation exists yet.

Implemented modules: API, models/store/engine, worker Protocol, deterministic Login adapter and benchmark. Planned modules: `src/verification`, `src/reporting`, `src/evaluation`, frontend and real harness adapters (directories will be added when implemented). Blocked by policy decisions: external target support and paid experiments; needs instructor approval: workload and harness interpretations. See ROADMAP for owners/dependencies.
