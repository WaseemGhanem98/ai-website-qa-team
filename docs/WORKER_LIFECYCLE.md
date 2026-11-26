# Worker lifecycle, parallel dispatch and recovery

Issue #6 extends the single-host supervisor on the #44 integration baseline. The default worker contract and independent verifier remain in place. Its Worker adapter can use the same scheduler once reviewed and merged. A subprocess integration for either AI harness needs a trusted factory that binds its gateway and configuration. Joint Contract V2 decisions and paid execution remain separate.

## Operations

| Operation | Behavior |
|---|---|
| Start | Claim the oldest pending job under a SQLite write lock and insert an attempt with a worker name, sequence number, ownership token, start time, and expiring lease. Run one job per registered worker instance, up to the supervisor limit. |
| Watch | Existing GET status remains available. `Store.watch(job_id)` returns a consistent snapshot with all recorded attempts, UTC epoch timestamps, ownership and terminal result references. |
| Cancel / kill | Persist cancellation before signalling. In-process Workers receive coroutine cancellation. The subprocess adapter sends SIGTERM to the child process group, waits 250 ms, then sends SIGKILL to a still-running group and reaps the direct child. Cancellation during process creation waits for any started child to be stopped. |
| Timeout | The attempt deadline is monotonic. A result arriving after the deadline is discarded. Process shutdown may take the termination grace period plus OS scheduling/reaping time. A cooperative worker can delay cleanup if it ignores cancellation. |
| Resume | A never-started cancellation may be requeued. A started attempt may be requeued only with trusted retry-safe configuration and recorded stop confirmation. Resume keeps the job ID, increments the attempt number when claimed and starts a fresh process or context. |
| Failure | A worker exception, nonzero child exit or invalid result fails its attempt with a safe error code. Other lanes continue. A shared storage failure stops the supervisor and API health reports 503 once the supervisor has stopped. |
| Restart | Renew active leases every third of the lease TTL. Reap stale RUNNING attempts on startup and during operation. Records missing a lease after a schema upgrade are also quarantined. A lost attempt is inconclusive, never completed. An already-recorded cancellation remains cancelled and stays blocked from replay if stop is unconfirmed. Untouched queued jobs remain eligible. |

The default API starts one supervisor and one POSIX child per attempt. `QA_CONCURRENCY` defaults to 1 and accepts 1–32. Register additional trusted worker instances to use parallel lanes. The default lease TTL is five seconds. Coordination uses a wall clock for persisted leases and a monotonic clock for in-process deadlines. Use a stable host clock and local SQLite storage. A second accidental dispatcher still cannot claim the same attempt, but its slots are independent of the first supervisor. Distributed locking, global quotas and cross-host scheduling are outside this implementation.

On Linux, the direct worker installs a parent-death SIGKILL and checks its parent identity before invoking the factory. A detached descendant may survive abrupt parent death or escape a process group. Other POSIX platforms do not get the Linux parent-death signal. Completed or failed child exit confirms the direct child was reaped. It does not establish that remote side effects or arbitrary descendants are gone. Lease expiry never acts as stop confirmation. Operators must investigate quarantined effects and arrange safe remediation before submitting equivalent work.

## Coordination and provenance

`Store.fan_out(requests)` transactionally enqueues a group of 1–100 independent V1 jobs. `Store.collect(batch_id)` returns their latest outcomes with full available attempt history, including success, failure, cancellation, and inconclusive timeout or lease loss. Incomplete snapshots distinguish pending from running work. Collection is internal Python functionality. It neither verifies bugs nor adds a public API or a specialist policy.

Terminal writes check current job state, attempt number, token and lease in the same transaction. A result that loses a race to cancellation cannot overwrite it. A current stop confirmation can still be recorded for a cancelled attempt. Stale or repeated terminal writes cannot publish an older result. Existing pre-migration jobs are preserved. Attempts that predate the migration have no historical attempt rows.

For the process adapter, the parent validates the V1 result and requires existing artifact files under the assigned job and attempt directory. It stores those references with the attempt. The generic in-process adapter trusts its Worker for opaque artifact references and binds them to the record that returned them. File hashing, evidence immutability and publication access controls are separate work. The child receives a small allowlist of environment variables, and stdout/stderr are discarded. Registered factories are trusted code under the host service identity. This process boundary controls lifecycle and contains ordinary worker failures. OS egress protection, privileges and resource isolation still require a deployment boundary.

## Retry decisions

The queue does not replay a started attempt automatically. A lease records exclusive ownership of the *result*, while browser actions can occur before a process dies or a transaction commits. Exactly-once external effects would require an idempotency or reconciliation contract with the target. Retry safety defaults to false and cannot come from candidate output or public request fields. The current API marks the fixed synthetic Login exercise safe to replay after confirmed stop. An unknown stop always blocks resume, even on a job tagged safe.

Rejected alternatives were using only asyncio cancellation for hard termination, automatically requeuing expired leases, and persisting and killing old PIDs after restart. Those approaches would leave uncooperative code running, risk duplicate effects, or risk signalling a reused PID. The local supervisor needs no new service or shared V2 change. Provider-specific checkpointing, durable cost settlement and production harness factory integration are follow-up work.

## Specialist batches

Trusted code calls `ControlPlane.submit_specialists(request, journeys)` with one exact loopback origin and one to three distinct journeys. It enqueues non-retryable child jobs in one transaction using the existing batch store. Existing worker lanes enforce concurrency. `Store.collect(batch.id)` returns each child's outcome, result and attempt history independently, including failed and inconclusive children. Evidence remains associated with the child job and attempt.

A job can consume at most two started attempts. Only an explicitly safe, confirmed-stopped prior attempt can be resumed. Legacy rows already queued at the cap are marked failed and skipped. The isolated mock Cart worker subclasses `ProcessWorker` and prohibits resume altogether. Batch routing remains internal pending shared API review.
