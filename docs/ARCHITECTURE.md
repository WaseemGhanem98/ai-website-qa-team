# Architecture

## System and communication

Teal parts hold authority: they schedule, spend, check and publish. Purple workers only propose. Gray parts are interfaces, the target and the provider.

```mermaid
flowchart TB
  web["Operator web<br/>signed-in tenant"] --> api["Loopback FastAPI<br/>validates, persists"]

  subgraph CP["Control plane (L4): owns scheduling, spend and authority"]
    sup["Supervisor<br/>claims, leases, deadlines"]
    store[("Job store<br/>SQLite, fenced attempts")]
    ledger["Budget ledger<br/>holds against job and run caps"]
    appr["Approvals<br/>scoped human sign-off"]
    broker["Key broker<br/>only holder of the key"]
    sup -->|"claims, fences writes"| store
    sup -->|"caps"| ledger
    ledger -->|"over budget or scope"| appr
    ledger -->|"approves each hold"| broker
  end

  subgraph WK["Workers: propose, never decide"]
    scripted["Scripted detector<br/>baseline, knows answers"]
    team["AI model team<br/>1 to 7 specialists, gpt-5.4-mini"]
    codex["Codex CLI 0.153.0<br/>bubblewrap, no network, no key"]
  end

  api --> sup
  sup --> scripted
  sup -->|"one journey per specialist"| team
  sup --> codex
  broker -.->|"per-attempt bearer"| codex
  broker -.->|"live broker with --isolated (E4)"| team
  broker <-->|"HTTPS, metered"| openai[("OpenAI Responses API")]
  team -->|"observe, activate, report"| bgw["Scoped browser gateway<br/>loopback only, named controls"]
  scripted --> bgw
  codex --> bgw
  bgw --> shop["Loopback shop<br/>seeded or clean"]
  bgw -->|"recorded evidence"| ver["Independent verifier<br/>fresh browser replay"]
  ver --> gate["Signed gate<br/>exact assertion match"]
  gate --> rep["Report in the operator web<br/>verified findings only"]

  classDef auth fill:#E1F5EE,stroke:#0F6E56,color:#04342C
  classDef prop fill:#EEEDFE,stroke:#534AB7,color:#26215C
  classDef ext fill:#F1EFE8,stroke:#5F5E5A,color:#2C2C2A
  class sup,store,ledger,broker,appr,bgw,ver,gate auth
  class scripted,team,codex prop
  class web,api,openai,shop,rep ext
  style CP fill:none,stroke:#1D9E75,stroke-dasharray:5 4
  style WK fill:none,stroke:#7F77DD,stroke-dasharray:5 4
```

How a job moves through it:

1. **Submit.** An operator submits a job. The API accepts only the loopback benchmark and stores it as PENDING.
2. **Claim.** The supervisor claims it in one SQLite transaction and opens a leased attempt. A run splits into specialists, one journey each (Login, Search, Cart).
3. **Budget.** Before any paid call, the ledger reserves a hold against the job cap and the run cap. On the Codex and isolated Cart paths the hold is bound to the live attempt. On the isolated evaluation path (`--isolated`) the run's ledger is a separate file, so the broker checks the lease itself before and after each call (ADR-013). Anything over budget or out of scope escalates to a human.
4. **Propose.** A worker explores: the scripted detector, the AI model team or the Codex CLI. All three share one contract, and none has authority.
5. **Act.** Every page action goes through the scoped browser gateway: loopback only, named controls, secrets by reference. Each action is recorded as evidence.
6. **Think.** Codex reaches the model only through the key broker, with a per-attempt bearer. The isolated Cart path uses the same pattern with a mock-only broker. The model study worker reads the key itself unless run with `--isolated` (Round 3 task E4, Linux only). Then each journey's detector runs under bubblewrap with no key, and a live broker in the supervisor reserves each call before sending it.
7. **Record.** The worker reports. The lease and deadline are checked again before the result is written, so a stale attempt can't overwrite it.
8. **Verify.** The independent verifier replays the recorded actions in a fresh browser context and probes the assertion the worker committed to.
9. **Publish.** Only a verified finding passes the signed gate into the report.

The Codex worker's own wiring is in [CODEX_CLI_HARNESS.md](CODEX_CLI_HARNESS.md).

FastAPI validates the configured loopback benchmark and persists the job. One supervisor runs a configurable number of dispatch lanes. The Store atomically claims each job and records its attempt. The supported shop configuration registers the deterministic baseline, with the scripted team harness available as an explicit offline opt-in. Internal specialist dispatch is bounded at three workers. Evaluation keeps assigned denominators, completed-only metrics and missing usage separate.

The shop verifier runs beside the dispatcher and independently checks candidates in a fresh browser context. The signed gate determines report findings. The web uses the report's availability to display verification progress. Its raw request endpoint retains the worker lifecycle state. The original Login fixture returns execution evidence only.

The isolated mock comparison has an additional Linux namespace boundary and a leased, mock-only broker. The fake executable is a separate demonstration fixture. Live runs so far: the two model studies on gpt-5.4-mini ([MODEL_EVALUATION.md](MODEL_EVALUATION.md), [MODEL_EVALUATION_WIDE.md](MODEL_EVALUATION_WIDE.md)) and ten Codex CLI runs ([CODEX_CLI_HARNESS.md](CODEX_CLI_HARNESS.md)), each on Elad's approval of provider, model and budget. See [boundary of trust](BOUNDARY_OF_TRUST.md) and [first-model readiness](FIRST_MODEL_LAUNCH_READINESS.md).

## Deep Scan product runtime

Deep Scan is a separately enabled loopback mode. The signed-in web tier uses a server-only bearer
credential and sends the authenticated user's tenant. The API stores that tenant with the scan
when it atomically queues the three copies of the selected journey. The scan's routes check that
ownership on reads and cancellation. The legacy dispatcher and Swarm's distinct-journey policy
continue on the original queue.

A separate product database holds scan jobs, attempt leases, budget reservations and reports.
The runtime admits one three-agent detection batch at a time. Explorer, Challenger and Inspector
each run in a bubblewrap detector with a per-attempt broker socket. Their product-only objectives
give them different priorities on the same journey. The supervisor stores the perspective version
at launch, and earlier scans keep neutral labels in history. The trusted supervisor owns the
OpenAI credential and creates a fresh model history and sandboxed Chromium session per attempt.
The benchmark's sign-in and cart state are cookie-scoped. Verification also starts a fresh
browser context and avoids the benchmark-wide admin reset. Five and seven require capacity,
isolation and budget validation before they can be offered.

The broker reserves before provider I/O in the same SQLite database as the attempt lease. The
reservation transaction checks the shared scan cap and a separate operator-configured cap across
all Deep Scans in that database. In-flight and uncertain charges consume budget until settled or
reconciled. Cancelling a scan fences all pending and running jobs in one transaction, then
interrupts the active workers. Their earlier charges and uncertainty remain visible.

The Independent Verifier uses assertion replay and a signed gate on each candidate. The
consolidation key uses the verified journey and oracle, assertion property and operands, and
the expected and observed replay values. Every reporting agent retains its own detector and
verifier evidence references. One replay-confirmed candidate is sufficient for a finding.
The product database and artifacts belong in a separate state directory from any study run.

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
