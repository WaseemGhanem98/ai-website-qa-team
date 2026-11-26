# Architecture

## System and communication

```mermaid
flowchart TD
  UI[Authenticated local web] --> API[Loopback FastAPI]
  API --> CP[Control Plane]
  CP --> Q[(SQLite jobs and leased attempts)]
  CP --> L[Supervised process workers]
  L --> D[Scripted shop detector]
  D --> G[Scoped Browser Gateway]
  G --> W[Local synthetic shop]
  D --> A[Attempt evidence]
  A --> V[Independent verifier in a fresh browser context]
  V --> R[Signed gate and report]
  R --> API
  CP --> C[Cost Ledger and scoped operator approvals]
  E[Offline evaluation] --> CP
```

FastAPI validates the configured loopback benchmark and persists the job. One supervisor runs a configurable number of dispatch lanes. The Store atomically claims each job and records its attempt. The supported shop configuration registers the deterministic baseline, with the scripted team harness available as an explicit offline opt-in. Internal specialist dispatch is bounded at three workers. Evaluation keeps assigned denominators, completed-only metrics and missing usage separate.

The shop verifier runs beside the dispatcher and independently checks candidates in a fresh browser context. The signed gate determines report findings. The web uses the report's availability to display verification progress. Its raw request endpoint retains the worker lifecycle state. The original Login fixture returns execution evidence only.

The isolated mock comparison has an additional Linux namespace boundary and a leased, mock-only broker. The fake executable is a separate demonstration fixture. The project has no approved live run. See [boundary of trust](BOUNDARY_OF_TRUST.md) and [first-model readiness](FIRST_MODEL_LAUNCH_READINESS.md).

## Worker contract

`src/harnesses/base.py` defines async `start(task: Job) -> Result`, `status(job_id) -> str`, `cancel(job_id) -> None`, `resume(job_id) -> None`, and stable `name`. Generic in-process workers remain supported with cooperative cancellation. The process adapter invokes the same contract inside a supervised child and escalates cancellation to OS signals. SQLite is authoritative for job/attempt status. Process-local status is advisory.

An explicit resume restarts the journey from step one under the same job ID with a new attempt number and artifact directory. Once a job has started, resume requires a trusted retry-safe designation and a recorded stop for the prior attempt. Browser sessions and model conversations are ephemeral. The same worker contract supports the offline Cart comparison. The proposed production transport remains subject to joint approval.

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

The raw API's COMPLETED state means the current lease holder recorded a validated result. A lost or timed-out attempt is inconclusive. The independent report is a separate verification outcome.

## Persistence and limits

The supervisor renews active leases and detects stale attempts at startup and while running. The current attempt number, ownership token and an unexpired lease fence terminal writes. Stale attempts are quarantined, and untouched queued work remains eligible after restart. SQLite transactions prevent duplicate claims and overwrite by stale workers. External side effects cannot be rolled back by SQLite. Job-specific idempotency or confirmed safe replay remains a prerequisite for future automatic retries.

Run one supervisor per database. The concurrency cap applies to that supervisor. The supported deterministic subprocesses run trusted local code under the service identity. The exercised Linux mock path adds filesystem and network isolation. Whole-launch resource control, live provider confinement and authenticated charge reconciliation remain unverified. The web tier checks tenant ownership; the raw API still relies on its loopback deployment.
