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

## Round 2 (2026-11-25): continue on #51

Work on [#51](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/51), branch `milestone/06-specialist-supervision`, from `6576c3e`. The Round 1 tasks it finished are ticked below. Elad reviewed it at `6576c3e`. The review is a comment on the PR, and the confirmed findings are the tasks here. Use the gstack loop for each task (README, "Test-first with gstack"), and record in the dev log which skill ran.

- [ ] **Copy the request with `model_copy`.** `submit_specialists` copies `JobRequest` fields by hand, so a field added later would be silently dropped. Test first: iterate `JobRequest.model_fields` and assert every field except `journey` reaches each specialist request. It may pass today. Keep it anyway, because it guards future fields. Then switch to `request.model_copy(update={"journey": journey})`.
- [ ] **Specialist batches for widths 5 and 7.** This is blocked on the width rule (#10 brief, Round 2, and README decision 8). Don't widen `submit_specialists` past three journeys until that's agreed.
- [ ] **Optional: a faster hang test.** The hang case adds about 8 s to the suite. Shorten its deadline only if the test still proves the kill.

Not needed now: `MAX_ATTEMPTS = 2` is a module constant. Make it a `Store` parameter only if #10 needs a different cap per arm.

## Round 1 tasks (written at `389bff7`)

- [x] **A specialist policy on top of `fan_out`.** Done in #51 (`submit_specialists`, one to three journeys). Widths 5 and 7 are in Round 2. The multi-worker arms in #10 need it. A coordinator takes one authorized target and its journeys, fans out one job per journey or specialist, collects them, and returns one combined result. That result must keep each specialist's findings and attempt provenance, because the verifier checks evidence per attempt. Write the test first: three journeys fan out to three lanes and are collected together. One specialist that crashes leaves the others' findings intact and shows up as a failure, not as a clean pass.
- [x] **Crash and hang under the real shop.** Done in #51. The lifecycle tests use fixture workers. Add one integration test with the shop's `baseline_factory` through `ProcessWorker`:
  - a child that hangs past its deadline is killed, and the job is not marked completed;
  - after a supervisor restart, the job is reaped as inconclusive with its evidence references intact.
- [x] **Bounded attempts in the API.** Done in #51 (`MAX_ATTEMPTS = 2`). Elad's mutation check confirmed it. Confirm, with a test, that the public resume path can't push a job past a maximum attempt count. Add the cap if it's missing.
- [x] **Doc refresh.** Done in #51. `WORKER_LIFECYCLE.md` says it is based on `24e312e` and that #15 "was open at implementation time". Update it to the current base and say where `IsolatedCartWorker` (#42) subclasses `ProcessWorker`.

## Don't

- Don't auto-replay a started attempt. The no-retry default exists because browser actions can't be undone (`WORKER_LIFECYCLE.md`, "Retry decisions").
- Don't put the verifier under the supervisor. `VerificationService` is a separate asyncio task by design (ADR-011).

## Done means

The specialist fan-out and collect works with real `ProcessWorker` lanes. Crash, hang and restart are proven on the shop. The four checks pass with red and green runs logged.
