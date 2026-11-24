# #6: Process supervision, parallel dispatch and recovery

Read [README.md](README.md) first. It has the rules, the branch to start from and the open decisions.

## Goal (from the issue)

> Start/monitor/kill/resume proven under worker crash and hang; attempts are bounded; no duplicate side effects or silent stranded jobs.

The issue also asks for "meaningful specialist fan-out/fan-in".

## What exists (at `389bff7`)

Most of this issue landed in #16. `docs/WORKER_LIFECYCLE.md` describes it.

- **`src/control_plane/process_worker.py`: `ProcessWorker`.** One POSIX child per attempt. Cancel sends SIGTERM to the process group, waits 250 ms, then sends SIGKILL. On Linux the child gets a parent-death signal.
- **`src/control_plane/store.py`.** Attempts with an owner token and an expiring lease, renewed every third of the TTL. Terminal writes are lease-fenced. On startup and during operation, stale RUNNING attempts are reaped as inconclusive, never as completed. A started attempt is resumed only when it is retry-safe and its stop is confirmed.
- **`Store.fan_out(requests)` and `Store.collect(batch_id)`.** Enqueue 1–100 independent jobs as a batch and read back their outcomes with attempt history. Internal Python only, with no API and no specialist policy. Tests are in `tests/control_plane/test_lifecycle.py`.
- **`QA_CONCURRENCY`** (1–32) registers that many worker lanes in `create_app`.

## Start here

**Read first:** `docs/WORKER_LIFECYCLE.md`, `src/control_plane/engine.py`, `src/control_plane/store.py`, `src/control_plane/attempts.py`, `src/control_plane/process_worker.py`, `tests/control_plane/test_lifecycle.py`.

**Interfaces you'll use:**

```python
# src/control_plane/engine.py
plane = ControlPlane(store, concurrency=1..32, lease_seconds=5.0)
plane.register(worker); await plane.run(); await plane.cancel(job_id); await plane.resume(job_id)

# src/control_plane/store.py
store.fan_out(requests: Sequence[JobRequest], *, retry_safe=False) -> Batch   # 1-100 jobs
store.collect(batch_id) -> Batch       # outcomes + attempt history; .done when all terminal
store.watch(job_id) -> TaskRecord

# src/control_plane/attempts.py
Outcome, TaskRecord, Batch

# src/control_plane/process_worker.py
ProcessWorker(name, *, factory="module:function", config={"origin": ..., "artifacts": ...}, artifacts=Path)
```

**Focused tests:**

```bash
uv run pytest -q tests/control_plane tests/api
```

**Pitfalls:**
- Lease timing tests are sensitive to slow CI. Reproduce CI-only races in a CPU-limited container (`--cpus 0.5`, `HANDOFF_TO_WASEEM.md` section 5) before raising timeouts.
- The shop's `baseline_factory` is `benchmark.shop.detector:baseline_factory`. Pass `config={"origin": <shop url>, "artifacts": <root>}`.
- `IsolatedCartWorker` subclasses `ProcessWorker` and refuses any resume (`isolated_mock_retry_disabled`). Keep that when changing the base class.

## What's left

- [ ] **A specialist policy on top of `fan_out`.** The multi-worker arms in #10 need it. A coordinator takes one authorized target and its journeys, fans out one job per journey or specialist, collects them, and returns one combined result. That result must keep each specialist's findings and attempt provenance, because the verifier checks evidence per attempt. Write the test first: three journeys fan out to three lanes and are collected together. One specialist that crashes leaves the others' findings intact and shows up as a failure, not as a clean pass.
- [ ] **Crash and hang under the real shop.** The lifecycle tests use fixture workers. Add one integration test with the shop's `baseline_factory` through `ProcessWorker`:
  - a child that hangs past its deadline is killed, and the job is not marked completed;
  - after a supervisor restart, the job is reaped as inconclusive with its evidence references intact.
- [ ] **Bounded attempts in the API.** Confirm, with a test, that the public resume path can't push a job past a maximum attempt count. Add the cap if it's missing.
- [ ] **Doc refresh.** `WORKER_LIFECYCLE.md` says it is based on `24e312e` and that #15 "was open at implementation time". Update it to the current base and say where `IsolatedCartWorker` (#42) subclasses `ProcessWorker`.

## Don't

- Don't auto-replay a started attempt. The no-retry default exists because browser actions can't be undone (`WORKER_LIFECYCLE.md`, "Retry decisions").
- Don't put the verifier under the supervisor. `VerificationService` is a separate asyncio task by design (ADR-011).

## Done means

The specialist fan-out and collect works with real `ProcessWorker` lanes. Crash, hang and restart are proven on the shop. The four checks pass with red and green runs logged.
