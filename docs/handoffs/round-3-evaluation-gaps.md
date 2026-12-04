# Round 3 (2026-12-04): close the evaluation's weak spots

Read [README.md](README.md) and [AGENTS.md](../../AGENTS.md) first.

**Split.** Elad decided on 2026-12-04 that his side does about 90% of this round and Waseem the last 10%. Waseem's part is the three tasks under "Waseem's tasks". Each one is small, sits in his own code and blocks nothing else. Everything under "Elad's side" is already being worked on: don't start it. Elad reviews and merges every PR, and nobody pushes to the other person's branch.

Give an agent one of Waseem's tasks like this:

```text
Read AGENTS.md, then docs/handoffs/round-3-evaluation-gaps.md. Do Waseem's task <n>, test-first, on a new branch from main. Record the red and green runs in docs/AGENT_DEVELOPMENT_LOG.md. Open one PR for Elad's review.
```

## Why this round

The two model studies ([MODEL_EVALUATION.md](../MODEL_EVALUATION.md), [MODEL_EVALUATION_WIDE.md](../MODEL_EVALUATION_WIDE.md)) list their own limits. Elad decided to fix them before the 2026-12-11 submission, not just disclose them.

| # | Weak spot | Fixed by |
|---|---|---|
| 1 | **Journey-level credit.** Any failing oracle in the journey credits the finding, so a vague or wrong claim can still score. | Elad's side, E1 and E2 |
| 2 | **Tuned plans and leading control names.** The Cart plan was tuned on `cart.total_ignores_quantity`, and some control names point at bugs. | Elad's side, E3 |
| 3 | **Small sample.** There were 3 repetitions, against the instructor's at least 10 per condition per scenario (`INSTRUCTOR_APPROVAL.md`, question 5). | Elad's side, E6 |
| 4 | **Not the isolated path.** The evaluation worker reads the key itself, and spend was never reconciled with OpenAI's records. | Elad's side, E4 and E5 |
| 5 | **Codex CLI not in the numbers.** | Done for Cart in [#120](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/120): 10 live runs. Elad's side adds it to the study (E6). |

## Waseem's tasks (the last 10%)

### 1. A clear code for broker-internal errors in the Codex worker

- **Where.** `src/harnesses/codex_cli.py`, `ResponsesBroker._handle`, from #120.
- **Reproduction.** Run `scripts/codex_run.py` with a ledger file separate from the job store, the way the first dry run did on 2026-12-04 (see the #120 development log entry). The attempt-bound hold then hits `sqlite3.OperationalError: no such table: attempts`. The broker fails closed, with no request and no spend, which is right. But the job reports `cli_protocol_denied`, which names the wrong cause.
- **Test first.** Give the broker a ledger whose `reserve` raises an unexpected exception. Assert three things:
  - nothing reaches the provider;
  - no hold is recorded;
  - the worker's failure code names a broker or budget failure. Use an existing `Diagnostic` if one fits, or add one with a sentence in `frontend/web/job_errors.py`. `test_every_code_a_worker_can_report_has_a_plain_explanation` checks that.
- **Done means.** The test is green, and the six mutation checks in the #120 log entry still kill their mutants.

### 2. Make the suite clean on the Linux host

The whole suite in the #120 container (`scripts/codex_host.sh test`) gave 819 passed and 4 failed. The same failures happen on main, so they come from the host, not from #120. Two of them are yours:
- **`tests/control_plane/test_offline_startup.py`, two tests.** `start.sh` stops with "Startup needs uv", because the image has no `uv`. Skip these tests, with that reason, when `uv` is not on `PATH`. Don't add `uv` to the image: it is not in the approved download list.
- **`tests/evaluation/test_run_model_eval.py::test_the_dry_run_at_widths_five_and_seven_counts_a_duplicate_finding_once`.** It records 0 of 1 reliable trials on the Linux host. It passes on macOS. Find the cause from the trial receipt's failure category before changing anything, and record it in the log. If the cause is the container's CPU limit (`--cpus 4`) with seven browsers, say so, and fix the test's timing, not the limit.
- **The third failure is Elad's:** `tests/browser/test_gateway.py::test_webrtc_cannot_send_udp_around_the_gateway` has no network interface under `--network none`. Leave it.
- **Done means.** `scripts/codex_host.sh test` reports no failures except Elad's WebRTC test.

### 3. Your reflection for #12

Each member writes their own reflection (`docs/reflections/`). Nobody else can write yours.

## Elad's side (about 90%, in progress, don't start these)

| Task | What | Blocked on |
|---|---|---|
| E1 | Public assertions for Login, Search and Cart in `benchmark/shop/assertions.py`, one per tested behavior, plus decoy properties no seeded defect breaks. Tests follow `ATTRIBUTION_PROPOSAL.md`'s acceptance table. | nothing |
| E2 | The AI harness offers each journey's properties in its report tool and commits one per finding; `replay_assertion` credit everywhere. | E1 |
| E3 | Test plans rewritten by a fresh agent that sees only a public behavior spec, never the defect catalog. Neutral control names in `benchmark/shop/controls.py`. The plans' hash is pinned in a test. | nothing |
| E4 | The evaluation worker on the brokered, isolated path, on the Linux host from #120. The worker never reads the key. | nothing |
| E5 | Reconcile the ledgers with OpenAI's records. Elad exports usage from the OpenAI dashboard; no admin key in code. | Elad's export |
| E6 | Study 3, preregistered: widths 1 and 3, 10 repetitions, `replay_assertion` credit, blind plans, isolated path, plus a Codex arm. About $20 for widths 1 and 3, more with Codex. | E1 to E4, and Elad's budget approval |
