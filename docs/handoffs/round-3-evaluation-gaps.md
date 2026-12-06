# Round 3 (2026-12-04): close the evaluation's weak spots

Read [README.md](README.md) and [AGENTS.md](../../AGENTS.md) first. For the picture of the system, read [ARCHITECTURE.md](../ARCHITECTURE.md), then [CODEX_CLI_HARNESS.md](../CODEX_CLI_HARNESS.md) for the Codex worker. Both open with a diagram.

**Split.** On 2026-12-04 Elad decided that his side does about 90% of this round and Waseem the last 10%.
- **Waseem's part** is everything under "Waseem's tasks": making sure #120 is good, then three small tasks. Each one sits in his own code (`src/harnesses/`, `tests/control_plane/`, `tests/evaluation/`) and blocks nothing else.
- **Elad's side** covers everything under "Elad's side". It's already in progress, so don't start any of it.
- **Reviews.** Elad reviews and merges every PR. Nobody pushes to the other person's branch.

**When.** The submission is due 2026-12-11. Open each PR by 2026-12-09 so there's time to review it.

**Order.** Tasks 1 and 2 need the Codex worker and the Linux host from [#120](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/120). Start them on a branch from main once #120 is merged. Task 3 can start now.

**Cost.** None of these tasks needs a paid model call, the OpenAI key or network access beyond building the image. Don't run `scripts/codex_host.sh live`.

Give an agent one of Waseem's tasks like this:

```text
Read AGENTS.md, then docs/handoffs/round-3-evaluation-gaps.md. Do Waseem's task <n>, test-first, on a new branch from main. Record the red and green runs in docs/AGENT_DEVELOPMENT_LOG.md. Open one PR for Elad's review.
```

## Why this round

The two model studies ([MODEL_EVALUATION.md](../MODEL_EVALUATION.md) and [MODEL_EVALUATION_WIDE.md](../MODEL_EVALUATION_WIDE.md)) list their own limits. Elad decided to fix those limits before the submission, not just disclose them.

| # | Weak spot | Fixed by |
|---|---|---|
| 1 | **Journey-level credit.** Any failing oracle in the journey credits the finding, so a vague or wrong claim can still score. | E1 and E2: done (#122, #129, #130, #132, #133) |
| 2 | **Tuned plans and leading control names.** The Cart plan was tuned on `cart.total_ignores_quantity`, and some control names point at bugs. | E3: done (#126) |
| 3 | **Small sample.** There were 3 repetitions, against the instructor's minimum of 10 per condition per scenario (`INSTRUCTOR_APPROVAL.md`, question 5). | E6 ran on 2026-12-06 and halted on R5 after 2 of 10 repetitions ([results](../STUDY_3_PREREGISTRATION.md#results)). Still open. |
| 4 | **Not the isolated path.** The evaluation worker reads the key itself, and spend was never reconciled with OpenAI's records. | E4 and E5: done (#127, #128, #133); Dec 4 reconciled exactly |
| 5 | **Codex CLI not in the numbers.** | Done for Cart in [#120](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/120), with 10 live runs. Elad's side adds it to the study (E6). |

## Setup for tasks 1 and 2

Tasks 1 and 2 touch the Codex worker from #120. Its sandbox needs Linux, so both tasks run in the container from #120 as well as on macOS.

- **Image.** It's arm64 only, built for Apple silicon. On another machine, ask Elad before changing the Dockerfile.
- **What the build downloads:**
  - the Playwright base image, pinned by digest;
  - bubblewrap from Ubuntu;
  - the Codex CLI 0.153.0 npm package, checked against its sha512;
  - the Python wheels locked in `uv.lock`.
- **Approval.** Elad approved these downloads for his own host on 2026-12-04. Give your agent your own go-ahead before it builds the image on yours.

```bash
scripts/codex_host.sh build
scripts/codex_host.sh test tests/harnesses/test_codex_cli.py
scripts/codex_host.sh test
```

`test` runs offline (`--network none`) on a read-only checkout. With no arguments it runs the whole suite, which takes about 10 minutes.

## Waseem's tasks (the last 10%)

**Status on 2026-12-05.** Waseem merged #120 at `59cb583` after both checks passed, and CI passed on main. Task 1 is done: Elad reviewed and merged [#123](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/123) on 2026-12-05. Task 2 is done: Elad approved [#124](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/124) and landed it from his branch `fix/codex-host-reaps-processes` together with a launcher fix (`--init`, `--pids-limit 2048`). The suite in the container now fails only Elad's WebRTC test. Task 3 is still open.

### First: make sure #120 is good

Elad decided on 2026-12-04 that running CI on [#120](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/120) and making sure it's good is Waseem's job, including the run still in progress when he handed it over. #120 adds the Codex CLI worker. Its last commit, `3391ec4`, only redrew two diagrams, and the commit before it, `60285d2`, passed CI.

- **The running check.** At 20:45 UTC on 2026-12-04, one of the two CI checks on `3391ec4` had passed and the other was still running. Branch protection refuses the merge until both pass, even with `--admin`. Elad has already approved the merge, so it waits only on CI.
  - **If both pass,** merge it yourself, pinned to the commit Elad approved. Never use `--auto`:

    ```bash
    gh pr merge 120 --merge --match-head-commit 3391ec42ee4bce606d5496d3d6ad8b6950be14a1
    ```

  - **If one fails, or the head commit has changed,** don't merge. Tell Elad, and follow "If something fails" below.
  - **Order.** Merge #120 before this handoff (#121). Both add a development log entry at the end of the file, so whichever lands second needs main merged in. If #121 lands first, ask Elad to update #120's branch: it's his.
- **GitHub CI on main.** Check that the CI workflow (`.github/workflows/ci.yml`) passes on main after the merge. It runs `ruff check`, `ruff format --check`, `mypy` and `pytest -q`.
- **Linux host.** CI runs on GitHub's Ubuntu runners, which have neither bubblewrap nor the Codex binary, so the sandbox and Codex conformance tests skip there. Run them in the container (see "Setup for tasks 1 and 2"):

  ```bash
  scripts/codex_host.sh test tests/harnesses/test_codex_cli.py tests/integration/test_codex_cli_conformance.py tests/control_plane/test_sandbox_portability.py
  ```

  Elad's run gave 28 passed.
- **macOS.** Run the four checks from AGENTS.md on main.
- **If something fails.** Reproduce it with the same command, then fix it test-first on a new branch from main, in one PR for Elad's review. Don't push to #120's branch.
- **Done means.** #120 is merged, or its failure is reported to Elad. Then a comment on #120 with:
  - the links to the CI runs;
  - the container result;
  - the macOS result;
  - a link to any fix PR.

### 1. A clear code for broker-internal errors in the Codex worker

- **Where.** `ResponsesBroker._handle` in `src/harnesses/codex_cli.py`. At line 357 it maps every exception that isn't a `cli_*` code to `cli_protocol_denied`.
- **What went wrong.** The first dry run on 2026-12-04 gave the ledger its own SQLite file, separate from the job store. The attempt-bound hold then hit `sqlite3.OperationalError: no such table: attempts`. The broker failed closed, with no request sent and no spend, which is right. But the job reported `cli_protocol_denied`, which blames Codex for a supervisor-side fault. `scripts/codex_run.py` now shares one file, so reproduce the fault in a unit test instead.
- **Test first.** In `tests/harnesses/test_codex_cli.py`, give the broker a ledger whose `reserve` raises an unexpected exception. Assert three things:
  - nothing reaches the provider;
  - no hold is recorded;
  - the worker's failure code names a broker or budget failure, not `cli_protocol_denied`.
- **The code.** Use an existing `Diagnostic` (`src/control_plane/worker_diagnostic.py`) if one fits. Otherwise add one, with a plain sentence in `frontend/web/job_errors.py`. `tests/frontend/test_web_errors.py::test_every_code_a_worker_can_report_has_a_plain_explanation` checks that every code has one.
- **Done means:**
  - the test is green on macOS and in the container;
  - the six mutation checks in #120's development log entry still kill their mutants;
  - a real policy refusal still reports `cli_protocol_denied`.

### 2. Make the suite clean on the Linux host

The whole suite in the container gave 819 passed and 4 failed. The same four fail on main in that container, so they come from the host, not from #120. Three of them are yours:

- **`tests/control_plane/test_offline_startup.py`, two tests.** `start.sh` stops with "Startup needs uv", because the image has no `uv`. Skip these two tests when `uv` is not on `PATH`, and give that as the reason. Don't add `uv` to the image: it's not on the approved download list.
- **`tests/evaluation/test_run_model_eval.py::test_the_dry_run_at_widths_five_and_seven_counts_a_duplicate_finding_once`.** On the Linux host it records 0 of 1 reliable trials. It passes on macOS.
  - Find the cause from the failure category in the trial receipt before changing anything, and record it in the log.
  - If the cause is seven browsers under the container's `--cpus 4` limit, say so, and fix the test's timing, not the limit.
- **The fourth failure is Elad's:** `tests/browser/test_gateway.py::test_webrtc_cannot_send_udp_around_the_gateway` has no network interface under `--network none`. Leave it.
- **Done means:**
  - `scripts/codex_host.sh test` reports no failures except Elad's WebRTC test;
  - `uv run pytest -q` on macOS is unchanged: the two startup tests still run there.

### 3. Your reflection for #12

Each member writes their own reflection in `docs/reflections/`. Nobody else can write yours, and no agent should draft it for you.

## Elad's side (about 90%, in progress, don't start these)

| Task | What | Status on 2026-12-06 |
|---|---|---|
| E1 | Public assertions for Login, Search and Cart in `benchmark/shop/assertions.py`: one per tested behavior, plus decoy properties that no seeded defect breaks. Tests follow the acceptance table in `ATTRIBUTION_PROPOSAL.md`. | Done: assertions in [#122](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/122), the five decoys in [#130](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/130). |
| E2 | The AI harness offers each journey's properties in its report tool and commits one per finding, with `replay_assertion` credit everywhere. | Done: harness [#129](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/129), runner #132, isolated path #133. Used by Studies 3 and 4. |
| E3 | Test plans rewritten by a fresh agent that sees only a public behavior spec, never the defect catalog. Neutral control names in `benchmark/shop/controls.py`. A test pins the plans' hash. | Done. The plans ran in Studies 3 and 4. |
| E4 | The evaluation worker on the brokered, isolated path, on the Linux host from #120. The worker never reads the key. | Done in #128 (`--isolated`). Studies 3 and 4 ran on it. |
| E5 | Reconcile the ledgers with OpenAI's records. Elad exports usage from the OpenAI dashboard; no admin key goes in the code. | Merged in #127. Dec 4 matches exactly; Elad decided to leave the $17.55 on the earlier key unreconciled ([USAGE_RECONCILIATION.md](../USAGE_RECONCILIATION.md)) |
| E6 | Study 3, preregistered: widths 1 and 3, 10 repetitions, `replay_assertion` credit, blind plans, the isolated path, plus a Codex arm. About $20 for widths 1 and 3, more with Codex. | Ran 2026-12-06 at $2.89; halted on R5 after repetition 2, mostly `invalid_report`. Partial, descriptive only ([results](../STUDY_3_PREREGISTRATION.md#results)). |
| E7 | Study 4: Study 3 with the report schemas bounded (#141) and a pilot reliability gate. | Pilot 2026-12-06 at $0.41; the gate stopped the study (2 of 6 trials unreliable). No `invalid_report` ([results](../STUDY_4_PREREGISTRATION.md#results)). |

Done already on Elad's side: the Codex CLI worker with 10 live runs (#120), and the redrawn diagrams in `ARCHITECTURE.md` and `CODEX_CLI_HARNESS.md`.
