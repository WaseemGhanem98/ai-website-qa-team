# Study 3: zero-cost dry run on today's `main`, and what is missing

**2026-12-05.** This records a dry run of `scripts/run_model_eval.py` at widths 1 and 3 on `main` at `44cd233`, before any of Round 3's tasks E1 to E5 was merged. Six of their PRs and the runner PR were merged later the same day. The section "After the merges" repeats the short run on that `main`, and the gap list gives each gap's state there. It checks today's plumbing and shows which numbers of [STUDY_3_PREREGISTRATION.md](STUDY_3_PREREGISTRATION.md) today's receipts can and cannot produce.

**The study's grid changed after these runs.** They were sized for the first draft of the preregistration: 21 scenarios, 420 trials in the two API arms, and a Codex arm. On 2026-12-05 Elad set a $15 ceiling on all further model spend, and the grid was cut to 10 scenarios and 200 trials with no Codex arm. The runs below stand as recorded. They cover every scenario of the smaller grid.

**What it is not.** It is not the dry run that the preregistration requires before the study (its section 9, checks D1 to D12). That one needs the freeze commit, the Linux host and the study's own 10-scenario manifest. Nothing below is evidence about a model: the detector was a scripted mock.

**Cost.** None. No paid call was made, no key was read, and nothing left loopback. `--dry-run` writes its own mock key into a temporary directory and replaces the provider with an in-process `httpx.MockTransport`.

## Commands

Environment: macOS, Python 3.12.12 (`uv sync --frozen --offline --python 3.12`), repository at `44cd233`. `$OUT` is a temporary directory outside the repository.

```bash
uv run --offline --no-sync python -m scripts.run_model_eval ~/qa-private/manifest.json $OUT/r1 --dry-run --widths 1,3 --repetitions 1 --seed 20261206
```

```bash
uv run --offline --no-sync python -m scripts.run_model_eval ~/qa-private/manifest.json $OUT/r10 --dry-run --widths 1,3 --repetitions 10 --seed 20261206
```

```bash
uv run --offline --no-sync python -m scripts.run_model_eval ~/qa-private/manifest.json $OUT/r10b --dry-run --widths 1,3 --repetitions 10 --seed 20261206 --run-cap-usd 10.00
```

- **Manifest.** The hidden manifest, sha256 `f1fb1e8c7d8d74a536f739461cdc71f8275e4262217ddb74852b6f5aaf2a284e`: 21 scenarios, 12 seeded and 9 clean. It was checked by hash and counts only.
- **Seed.** `20261206`, the seed the preregistration fixes.
- **Second and third commands.** They run the first draft's API grid: 21 scenarios × 2 arms × 10 repetitions = 420 trials. The revised grid is 200 of these cells: 10 scenarios × 2 arms × 10 repetitions.
- **Why there are two.** The second command was a mistake in the command, not a fault in the code: it left `--run-cap-usd` at its default of $1.00, and ten repetitions of the mock's usage need $4.62. The ledger stopped the spending at the cap, as it should. That run is kept below as "capped" because it shows what the runner does at a cap. The third command repeats it with a cap that fits.

## Where the receipts are

`$OUT` was a scratch directory of the session that ran this, outside the repository. It is temporary storage and can be cleared at any time.

Nothing from it is committed. Studies 1 and 2 did the same with their dry runs: those receipts stayed in `~/qa-private`, and only the aggregates of the paid runs were committed to `docs/results/`. Trial receipts and `claims.json` can be joined to scenario labels, so they stay private. The numbers below are aggregates and public defect names only.

## What each receipt shows

Each run writes one directory, `$OUT/<name>/<run id>/`:

| File | Written by | What it holds |
|---|---|---|
| `run.json` | `src/evaluation/runner.py` | Run id, mode, `credit_basis`, manifest hash, configuration fingerprint, seed, provider, model, trial budget, repetitions, journeys, conditions. |
| `trial-<run id>-<number>.json`, one per trial | the runner | Arm, repetition, match group, trial seed, elapsed seconds, `failure`, `reliable`, `infrastructure_failure`, completed journeys, `metrics` (candidates, reproduced, invalid, detected, eligible, unique reported, correct unique, clean false positives, `credit_basis`), `assigned_recall`, and one record per worker: outcome, reason, budget share, actions, tokens, settled and uncertain cost, latency. |
| `summary.json` | the runner | `run.json` plus per-arm totals: trials attempted, scored and reliable, worker outcomes, assigned and completed journeys, cost, time percentiles and the scorer's `metrics`. |
| `analysis.json` | `scripts/run_model_eval.py` | The trusted-side analysis that is printed: per arm, detected and eligible, per-defect counts, clean trials and false positives, journeys with a candidate (with and without the seeded defect), journey failures by reason, duplicates, requests, cost and time; the matched pairs and the exact McNemar p-value. |
| `claims.json` | the script | One record per candidate: arm, journey, the seeded defects of that journey, the verified oracle ids and the claim text. Private. |

## Results

| | 1 repetition | 10 repetitions, capped at $1.00 | 10 repetitions, cap $10.00 |
|---|---|---|---|
| Run id | `1f27f64f…` | `5b47477f…` | `1614a67f…` |
| Mode, provider, credit basis | `offline_fixture`, `mock`, `journey_oracle` | the same | the same |
| Configuration fingerprint | `2d9ada31…fe57` | the same | the same |
| Trials written | 42 | 420 | 420 |
| Wall time | 3 min 48 s | 16 min 8 s | 37 min 12 s |

### The full grid (third command)

| Per arm | `agents-1`, 1 rep | `agents-3`, 1 rep | `agents-1`, 10 reps | `agents-3`, 10 reps |
|---|---|---|---|---|
| Trials attempted | 21 | 21 | 210 | 210 |
| Trials per scenario per repetition | 1 | 1 | 1, in all 10 repetitions | 1, in all 10 repetitions |
| Reliable trials | 20 | 20 | 200 | 200 |
| Infrastructure failures | 0 | 0 | 0 | 0 |
| Journey failures | 1 `invalid_report_evidence` | 1 `invalid_report_evidence` | 10 `invalid_report_evidence` | 10 `invalid_report_evidence` |
| Seeded defects credited (journey-level) | 5/12 | 5/12 | 50/120 | 50/120 |
| Clean trials with a published finding | 0/9 | 0/9 | 0/90 | 0/90 |
| Candidates on journeys with the seeded defect | 5/12 | 5/12 | 50/120 | 50/120 |
| Candidates on journeys without one | 15/50 | 15/50 | 150/500 | 150/500 |
| Mock requests | 231 | 231 | 2,310 | 2,310 |
| Mock spend, all settled | $0.231 | $0.231 | $2.31 | $2.31 |
| Median and 95th percentile trial time | 5.1 s, 5.8 s | 5.1 s, 6.0 s | 5.0 s, 6.2 s | 5.0 s, 6.0 s |

Matched seeded pairs over ten repetitions: 50 found by both arms, 70 by neither, none by one arm only. Per defect, each of the five Cart defects is credited in 10 of 10 trials in both arms, and each Login and Search defect in 0 of 10.

### The capped run (second command)

| | `agents-1` | `agents-3` |
|---|---|---|
| Trials attempted | 210 | 210 |
| Reliable trials | 42 | 41 |
| Infrastructure failures | 0 | 0 |
| Journey failures | 498 `insufficient_budget`, 2 `invalid_report_evidence` | 501 `insufficient_budget`, 2 `invalid_report_evidence` |
| Seeded defects credited (journey-level) | 10/120 | 10/120 |
| Mock spend | $0.484 | $0.474 |

- The first 87 trials ran normally and spent $0.957.
- In trial 88 the ledger refused the next hold. Total spend ended at $0.958, under the $1.00 cap.
- The runner did not stop. It ran the other 333 trials. Every journey in them was refused before a request was sent, each worker was recorded as `behavioral_failure`, and each trial as unreliable with `infrastructure_failure: false`.
- All 333 stayed in the denominators, so recall reads 10/120.

What the numbers show:

- **The plumbing works at more than twice the size of the revised grid.** 420 trials were written, 10 per scenario per arm, with no infrastructure failure, no worker over its budget share and no clean trial with a finding. This is on macOS and the non-isolated path.
- **One fixed claim is credited with five different defects.** The mock's Cart script always reports a bug after setting the mug's quantity to 2. Under today's journey-level credit that single claim is credited with all five Cart defects (`cart.total_ignores_quantity`, `cart.remove_wrong_item`, `cart.negative_quantity_accepted`, `cart.not_persisted`, `cart.discount_applied_twice`) in every repetition and both arms. This is the weak spot that E1 and E2 close. Check D3 of the preregistration expects the same script to be credited with one defect once the runner uses `replay_assertion`.
- **The gate holds on the mock's false alarms.** The same claim is raised on every completed Cart journey without a Cart defect (150 per arm). None was published, and no clean trial has a finding.
- **One Cart journey per arm per repetition fails.** The harness refuses the mock's report as `invalid_report_evidence`: the action it cites has no evidence on that shop. All 120 journeys that hold a seeded defect completed, so the failing journey is a Cart journey on a scenario whose defect is elsewhere. This is the mock's fixed script, not plumbing. Study 1's dry run saw the same refusal. The main session's later rehearsal traced it to `search.drops_last_result` (gap G13). A real dry run needs a mock whose script completes on every scenario, because the preregistration's check D9 allows no such failure.
- **The cap holds, but at `44cd233` the runner does not halt at it.** The capped run shows the ledger refusing before sending, which is right. It also shows two things Study 3's rules do not allow: the run carries on after the cap, and the refused trials are counted as failed trials of the model (gap G17). Under the preregistration the runner halts at the first refusal, the match group in progress is marked `voided` and not scored, every later trial is `not_run`, and the command exits with code 2.
- **The mock's cost is not an estimate.** Each mock reply reports 900 input and 20 output tokens. The $2.31 per arm only shows that holds settle in the ledger.
- **The fingerprint changed.** Study 1's was `06469ec1…`. The provider is part of the fingerprint, and a dry run records `mock`. The plans' hash at `44cd233` is still Study 1's, `62aca631…b2889c`.
- **Wall time.** 5.3 s per mocked trial. This says nothing about the paid run, where the model's replies set the pace: Study 1's 126 trials ran from 09:50 to 10:46 EST, 56 minutes ([MODEL_EVALUATION.md](MODEL_EVALUATION.md#results)).

## After the merges: the same run on `main` at `e25fedb`

Later on 2026-12-05, #122 (E1's properties), #126 (E3), #127 (E5) and #128 (E4) were merged. The one-repetition run was repeated on that `main`, first as before and then on the isolated path that #128 added.

```bash
uv run --offline --no-sync python -m scripts.run_model_eval ~/qa-private/manifest.json $OUT/r1-main --dry-run --widths 1,3 --repetitions 1 --seed 20261206
```

```bash
uv run --offline --no-sync python -m scripts.run_model_eval ~/qa-private/manifest.json $OUT/r1-iso --dry-run --isolated --widths 1,3 --repetitions 1 --seed 20261206
```

The third run was inside the Linux host image `qa-codex-host:0.153.0`, which was already built. `scripts/codex_host.sh` has no mode that runs this script, so the container was started by hand with the launcher's own options for `test`: no network, a read-only root, a read-only checkout, and the same CPU, memory and process limits. The manifest was mounted read-only and the output directory was the scratch directory.

```bash
docker run --rm --network none --security-opt seccomp=unconfined --security-opt systempaths=unconfined --init --cpus 4 --memory 4g --pids-limit 2048 --read-only --tmpfs /tmp:rw,exec,size=1g --tmpfs /home/qa:rw,size=64m -v "$PWD:/work:ro" -v "$HOME/qa-private/manifest.json:/manifest/manifest.json:ro" -v "$OUT/linux-out:/out" qa-codex-host:0.153.0 python -m scripts.run_model_eval /manifest/manifest.json /out/r1 --dry-run --isolated --widths 1,3 --repetitions 1 --seed 20261206
```

| | macOS, default path | macOS, `--isolated` | Linux host, `--isolated` |
|---|---|---|---|
| Outcome | Ran | Refused with `isolated_sandbox_unavailable`, before any output was written | Ran |
| Run id | `c0f686df…` | none | `4560d43f…` |
| `isolated` in `run.json` | absent | | `true` |
| Credit basis | `journey_oracle` | | `journey_oracle` |
| Configuration fingerprint | `73fbb853…8d91` | | `3f70a898…dba3` |
| Trials written | 42 | 0 | 42 |
| Wall time | 3 min 43 s | | 4 min 26 s |
| Reliable trials per arm | 20 of 21 | | 20 of 21 |
| Infrastructure failures | 0 | | 0 |
| Journey failures per arm | 1 `invalid_report_evidence` | | 1 `invalid_report_evidence` |
| Seeded defects credited per arm (journey-level) | 5/12, the five Cart defects | | 5/12, the five Cart defects |
| Clean trials with a published finding per arm | 0/9 | | 0/9 |
| Candidates on journeys without the seeded defect, per arm | 15/50 | | 15/50 |
| Mock spend per arm | $0.231 | | $0.231 |
| Median trial time, `agents-1` and `agents-3` | 5.1 s, 5.0 s | | 6.3 s, 5.8 s |

- **The isolated path runs the hidden manifest on the Linux host.** The run used the isolated worker (`"isolated": true` in `run.json`) in a container with no network, and its counts equal the default path's. That is one repetition with a mock. It is not check D6 or D9 of the preregistration, which need the freeze commit and the full grid.
- **Nothing about credit changed.** The receipts still say `journey_oracle`, and the one fixed Cart claim is still credited with all five Cart defects (gap G1).
- **The fingerprints differ for the right reasons.** The blind plans changed the plans' hash to `c18ba7ea…2831`, and `isolated` is part of the fingerprint when set.
- **The mock still fails one Cart journey per arm** on the blind plans and on the isolated path (gap G13).

## After the runner PR: assertion-level credit on `main` at `5450126`

#132 added `--credit-basis replay_assertion`. One repetition was run with it on macOS, on the default path, with the provider mocked:

```bash
uv run --offline --no-sync python -m scripts.run_model_eval ~/qa-private/manifest.json $OUT/r1-replay --dry-run --credit-basis replay_assertion --widths 1,3 --repetitions 1 --seed 20261206
```

| Per arm, 1 repetition, 21 scenarios | `journey_oracle` (above) | `replay_assertion` (run `efb07d02…`) |
|---|---|---|
| Credit basis in `run.json` and the summary | `journey_oracle` | `replay_assertion` |
| Seeded defects credited | 5/12: all five Cart defects | 1/12: `cart.total_ignores_quantity` only |
| Candidates on journeys with the seeded defect | 5/12 | 5/12 |
| Candidates on journeys without one | 15/50 | 15/50 |
| Clean trials with a published finding | 0/9 | 0/9 |
| Reliable trials | 20 of 21 | 20 of 21 |
| Journey failures | 1 `invalid_report_evidence` | 1 `invalid_report_evidence` |
| Voided and not-run trials | fields absent | 0 and 0 |

- **Attribution works in the runner.** The mock's fixed Cart claim now commits to `cart.line_quantity_total`. It is credited on the one defect that breaks that property, and on none of the other four Cart defects. This is what check D3 of the preregistration asks for, shown here on macOS and the default path, for one repetition. On the isolated path it is delivered by #133, open (gap G19), whose bubblewrap tests passed on the Linux host.
- **The attribution gap is visible in the mock.** Five seeded journeys raise a candidate and one is credited. That difference is what metric S9 measures.
- **The receipts did not gain per-finding fields.** `claims.json` still has `arm`, `claim`, `journey`, `seeded` and `verified` (gap G5), and `run.json` still has no commit, hashes or UTC times (gap G14).
- The capped run was not repeated on the new runner. The halt is covered by #132's own tests.

## The receipt fields against the preregistration's metrics

| Metric (preregistration section 4) | Field today | Can today's receipts produce it? |
|---|---|---|
| P1 attributed recall | `detected`, `eligible` | **No at `44cd233`.** The counts were journey-level. **Yes since #132** on the default path, with `--credit-basis replay_assertion`. On the isolated path, delivered by #133, open (gap G19). |
| S1 true positives per scenario | `per_defect` | **No.** Same reason. |
| S2 clean false positives | `clean_with_verified_false_positive`, `clean_trials` | **Partly.** The field is right, the credit basis is not. |
| S3 wrong publications | `metrics.unique_reported`, `metrics.correct_unique` | **Partly.** They are in `summary.json` and the trial receipts, not in `analysis.json`. The basis is journey-level. |
| S4 decoy claims | none | **No.** A finding carries no property. Decoys exist only since #130. |
| S5 inconclusive claims, by reason | none | **No.** The receipts count `candidates` and `reproduced` only. The stored report keeps the verdict kind but not the verifier's reason. |
| S6 claims that did not reproduce | `candidates` − `reproduced` | **No.** The difference mixes `not_reproduced`, `inconclusive`, `rejected_evidence` and `infra_error`. |
| S7 claim rate with and without the defect | `seeded_journeys`, `unseeded_journeys` | **Yes.** |
| S8 cost per run | `cost_microusd`, `uncertain_microusd`, `attempted_trials`, `requests`, per-worker tokens | **Yes**, with the mock's numbers. |
| S9 attribution gap | none | **No.** It needs findings per journey per trial next to the credited count, under `replay_assertion`. |
| S10 reliability | `reliable_trials`, `attempted_trials`, `journey_failures`, `infrastructure_trials` | **Yes.** |
| S11 time | `p50_seconds`, `p95_seconds` | **Yes.** |
| S12 spend against OpenAI's records | none | **No.** `run.json` has no UTC start or end. The reconciliation step exists since #127 and works per UTC day and model. |
| S13 publications where there is no defect | `unseeded_journeys` counts candidates, not publications | **No.** It needs, per journey run without a seeded defect, whether a finding was published. |

## Gap list: what must land before the real dry run

Each gap was found on `main` at `44cd233`. The last column gives its state at the end of 2026-12-05, on `main` at `5450126`, after #122, #126, #127, #128, #129, #130 and #132 were merged. File and line references are for `92069e9`, the commit before #132 changed the runner's files. No defect was found in the code this dry run exercised: G17 is behaviour that fits Studies 1 and 2 and does not fit Study 3's rules.

| # | Gap | Where it shows | Task | State at `5450126` |
|---|---|---|---|---|
| G1 | **The evaluation runner scores journey-level credit only.** `run.json` hard-codes `"credit_basis": "journey_oracle"` (`src/evaluation/runner.py:483`). The model session builds `Gate(signer)` and `Verifier(...)` with the default basis and no assertion suite (`src/evaluation/model_session.py:181`). `score_scenario` is called without a basis (`runner.py:376`). The configuration also says `journey_oracle` (`scripts/run_model_eval.py:111`). Blocks P1, S1, S2, S3, S9, S13. | Every receipt of this dry run | E6, the runner PR | **Closed** by #132: `--credit-basis replay_assertion` passes the basis to the workers, the verifier, the gate and the scorer, and records it in `run.json`. On the isolated path: see G19. |
| G2 | **Properties for Login and Search, and the other four Cart properties.** At `44cd233` there was one property, `cart.line_quantity_total`. | | E1 | **Closed** by #122: 12 properties. |
| G3 | **Decoys.** At `44cd233` none existed, and no property id was marked as scoring nothing. | | E1 | **Closed** by #130: five decoys, one for Login, two for Search and two for Cart. |
| G4 | **The evaluation worker commits no property.** The mock's report is an outcome and an evidence action, and the runner builds the live shop harness without property offers (`scripts/run_model_eval.py:172`, `src/evaluation/model_session.py:113`). | `_MOCK_STEPS` in `scripts/run_model_eval.py` | E2 and the runner work | **Closed** by #129 and #132: with `--credit-basis replay_assertion` the workers are offered the journey's properties, and the mock commits its Cart finding to `cart.line_quantity_total`. |
| G5 | **Per-finding receipt fields.** `JourneyRecord` and `claims.json` keep a count, the verified oracle ids and the claim text. They need, per finding: the property, whether it is a decoy, the verdict and the verifier's reason. The gate records only the verdict kind for an unresolved finding (`src/verification/gate.py:93`), and `UnresolvedFinding` has one `reason` field. Blocks S4, S5, S6, S9, S13. | `claims.json` keys: `arm`, `claim`, `journey`, `seeded`, `verified` | Runner work | **Closed by #135**, open and not merged. The report keeps each finding's `property`, and an unresolved one also keeps the signed verdict's kind and the verifier's reason (`verdict`, `verifier_reason`; old reports still load). Invalid findings keep their property. `JourneyRecord.findings` holds one receipt per finding, with the decoy flag decided on the trusted side. `claims.json` has one row per finding with `property`, `decoy`, `verdict`, `reason` and `credited`, and the row's trial, worker slot and journey run, and still no scenario id. `analysis.json` has S9 (`attribution_gap`) and S13 (`published_without_defect`) per arm. |
| G6 | **Blind plans and neutral control names.** At `44cd233` the plans' hash was still Study 1's, `62aca631…b2889c`. | | E3 | **Closed** by #126: the plans' hash is `c18ba7ea…2831`, pinned in `tests/benchmark/test_blind_plans.py`. |
| G7 | **The isolated, brokered path for the evaluation worker.** At `44cd233` the dry run's worker was built in the runner's own process with a key file path, and the paid worker read the key file itself. | `_mock_worker` and `process_worker` | E4 | **Closed for journey-level credit** by #128: `--isolated`. The default path is unchanged, so the study's commands must pass the flag. With `replay_assertion` see G19. |
| G8 | **The Linux host.** The three dry runs at `44cd233` were on macOS, where `--isolated` is refused. The study and its real dry run are on the container from #120. | | E4 | **Closed.** The full 200-trial dry run ran on the host at `6da16a2` (2026-12-06), isolated, no network. See "The host dry run" below. |
| G9 | **No Codex condition in the runner.** `Arms` knows widths 1, 3, 5 and 7 and the fixed-vague-claim control. `--widths` accepts `1,3` or `5,7`. | `src/evaluation/runner.py:80`, `scripts/run_model_eval.py:455` | | **Not needed.** The Codex arm was cut to fit the $15 ceiling. |
| G10 | **The Codex worker's inputs and limits are fixed for the #120 demonstration.** Three controls (`CART_STEPS`), its own objective (`CART_OBJECTIVE`), one property, 10 turns, 8 activations and 12 requests (`src/harnesses/codex_worker.py:88`, `:135`, `:174`). | | | **Not needed.** The Codex arm was cut. |
| G11 | **The run cap's ceiling.** `MAX_RUN_CAP = Decimal("20.00")` (`scripts/run_model_eval.py:96`). The first draft needed $29.00 and a second cap for Codex. The revised study needs one cap of $14.50. | `--run-cap-usd 20.01` is refused by `test_the_run_cap_must_be_positive_and_bounded` | E6, the runner PR | **Closed.** #132 lowers the highest `--run-cap-usd` to $15, Elad's ceiling. $14.50 fits. |
| G12 | **No checks at a repetition boundary.** The runner runs every trial in one loop. It has no hook for stop rules R2, R4, R5 and R6. A watcher over the trial receipts would do. Continuing a paused run is no longer needed: the revised R7 halts. | `run_experiment` | Runner work | **Closed by #134**, open. `run_experiment(at_boundary=...)` asks `src/evaluation/stop_rules.py` after every repetition but the last. A rule that fires halts the run: `halted` names the rule and the repetition, later trials are `not_run`, and the command exits 2. Tests plant each of R2, R4, R5 and R6, and R2 also through the dry-run command. |
| G13 | **The mock cannot plant the cases the real dry run needs, and it fails on one scenario.** It has one script per journey. Check D4 needs a credited finding, a decoy claim, an `inconclusive` finding, a `not_reproduced` finding and an `invalid` one. Check D9 needs a script that completes on every scenario. The main session's zero-cost rehearsal of the revised grid traced the failures to one scenario: 10 of 100 trials per arm fail with `invalid_report_evidence`, all under `search.drops_last_result`. Cart's search step finds nothing on that shop, and the fixed script still cites a step that has no evidence. The harness is right to refuse it. | 1 `invalid_report_evidence` per arm per repetition in every run above | Runner work | **Closed.** #133 made the default script stop at the first action without evidence. #135, open, adds `--plant-cases` (dry run on `replay_assertion` only): Login commits a decoy, Search a property its steps cannot decide (`inconclusive`, `subject_mismatch`), every second Search finding's evidence reference is forged (`invalid`), and Cart keeps its claim (credited, or `not_reproduced`). A 3-scenario planted dry run counts each case above zero with no journey failure. The default script is unchanged. |
| G14 | **Pins and times in `run.json`.** It records a fingerprint of the configuration but not the configuration itself, so the hashes of the plans, controls and properties cannot be read back. It has no commit, no image digest and no UTC start or end. Blocks D2 and S12. | `run.json` above | Runner work | **Closed by #134**, open. `run.json` records `pins`: `git_commit`, `git_dirty`, `plans_sha256`, `controls_sha256`, `properties_sha256`, `assertions_sha256`, `oracles_sha256` and `image_digest` (from `--image-digest`). It also records `started_utc` and `finished_utc`. `manifest_sha256` was already there. `analysis.json` repeats them. |
| G15 | **`analysis.json` lacks the scorer's precision counts.** `unique_reported` and `correct_unique` are in `summary.json`. The committed aggregates of Studies 1 and 2 carry them as `runner_metrics`, which the script does not write. Blocks S3 from one file. | `analysis.json` arm keys | Runner work | **Closed by #134**, open. Each arm in `analysis.json` has `runner_metrics`: `candidates`, `correct_unique`, `post_gate_precision`, `reproduced`, `reproduction_rate` and `unique_reported`, with the same keys as Studies 1 and 2. |
| G16 | **Reconciliation with OpenAI's records.** At `44cd233` no step compared ledger tokens with a usage export. | | E5 | **Closed** by #127, per UTC day and model. The study's own export still has to be taken after the run. |
| G17 | **At the cap the runner carries on, and counts what it could not run as failures.** Stop rule R1 needs a halt at the first refused call. The match group in progress must be marked `voided`: kept on disk, its spend counted, not scored, so the arms stay paired. Every later trial must be `not_run`, and the command must exit with code 2. On `main` a refused journey is `insufficient_budget`, its worker a `behavioral_failure`, and its trial an unreliable trial that stays in every denominator. | The capped run above: 333 of 420 trials. Reproduce with the second command. | E6, the runner PR | **Closed** by #132: the runner halts, marks the match group in progress `voided`, counts later trials as `not_run`, and exits with code 2. |
| G18 | **The study's manifest.** The revised grid runs 9 seeded scenarios and one clean entry. The hidden manifest has 21 entries, and the runner has no way to run a subset. | `~/qa-private/manifest.json`: 21 scenarios | Runner work | **Closed.** `~/qa-private/study3-manifest.json`, outside the repository: the 9 seeded scenarios of section 2 and `clean-cart-1` (the first clean entry by name), in the hidden manifest's order. sha256 `bee5cace8257a02bbd4570fc2007bdacc553488ab6fa5ba9459b3a976ea56918`. The hidden manifest it came from still hashes to `f1fb1e8c…a284e`. |
| G19 | **The isolated path cannot use `replay_assertion`.** The isolated broker offers only the Cart property, so #132 makes `--isolated` refuse that basis. The study fixes both: `replay_assertion` credit and the isolated path. | Reported by the main session. The isolated run above used `journey_oracle`. | E6, the isolated broker | **Delivered by #133**, open and not merged. The broker offers each journey's properties on `replay_assertion`, and the refusal is gone. Its bubblewrap tests passed on the Linux host, offline. CI skips them. |

**Still open:** none. **Closed:** G1 to G8, G11 to G19 (G5 and G13 by #135, G12, G14 and G15 by #134, G19 by #133, G8 and G18 by the host dry run below). **No longer needed:** G9, G10.

**Order.** G19 is its own PR and blocks the isolated run, so it comes first. G13 (the mock) is planned next. G5, G12, G14 and G15 are the rest of the runner work. G18 is one file.

## The host dry run on `main` at `6da16a2` (2026-12-06)

The real dry run of the preregistration's section 9, on the Linux host image `qa-codex-host:0.153.0` (digest `sha256:7e088e5c6af44ca24d3dbb956d490f57314702676464f6d24c3694154919e2f9`). The checkout was a fresh clone at `6da16a2`, mounted read-only, with no network (`--network none`), and the launcher's isolation options. The provider was the scripted mock. Nothing was spent. The commit pin in this section is `6da16a2`, not the freeze commit: the freeze commit changes only the preregistration, and the dry run is repeated on it before the pilot.

```bash
docker run --rm --network none --security-opt seccomp=unconfined --security-opt systempaths=unconfined --init --cpus 4 --memory 4g --pids-limit 2048 --read-only --tmpfs /tmp:rw,exec,size=1g --tmpfs /home/qa:rw,size=64m -v "$CLONE:/work:ro" -v "$HOME/qa-private/study3-manifest.json:/manifest/manifest.json:ro" -v "$OUT:/out" qa-codex-host:0.153.0 python -m scripts.run_model_eval /manifest/manifest.json /out/main --dry-run --isolated --credit-basis replay_assertion --widths 1,3 --repetitions 10 --seed 20261206 --run-cap-usd 14.50 --image-digest sha256:7e088e5c6af44ca24d3dbb956d490f57314702676464f6d24c3694154919e2f9
```

Four smaller runs used the same command with: `--plant-cases --repetitions 1` (D4); `--repetitions 2 --run-cap-usd 0.05` (D7); `--repetitions 2 --pilot-spend-usd 14.49` (D8); and `--credit-basis journey_oracle --repetitions 1` (D3's comparison).

| Check | Result |
|---|---|
| D1 The grid | 100 trials per arm, 10 per scenario: 200 attempted, 200 reliable, none voided or `not_run`. Exit 0. |
| D2 The pins | `run.json`: `credit_basis: "replay_assertion"`, `isolated: true`, `git_commit` `6da16a2`, `git_dirty: false`, the manifest, plans (`c18ba7ea…2831`), controls, properties, assertions and oracles hashes, the image digest, and `started_utc`/`finished_utc`. |
| D3 Attribution | Assertion credit: only `cart.total_ignores_quantity` credited, 10 of 10 per arm. The same Cart claim was `not_reproduced` on the other 9 shops (8 seeded, 1 clean): 160 rows across both arms. Journey-level credit, one repetition: the same claim credited with all 4 Cart defects in the manifest per arm. |
| D4 Every counter | Planted run: credited 2, decoy claims 20, `inconclusive` 30 (`subject_not_found` 20, `subject_mismatch` 10), `not_reproduced` 16, `invalid` 10. Wrong publications, clean false positives, publications without a defect and reproduced decoys: 0 (each counts on synthetic records in the unit tests of #135). |
| D5 No defect | Per arm: 0 of 10 clean trials with a published finding; 0 of 210 journey runs without a seeded defect with one (S13). |
| D6 The path | Isolated worker in the sandbox, no network, no key. Every worker reported usage (`workers_without_usage: 0`). |
| D7 The budget | No receipt `budget_exceeded`. A $0.05 cap halted in match group 1: the group voided, 39 trials `not_run`, exit 2. The ledger total was not kept by a dry run; this PR records it. Rerun at `d2b54e2` (this PR): the ledger's total equals the receipts, voided included, on both the full grid ($2.18 settled, $0 uncertain) and the capped run ($0.008). |
| D8 The stop rules | A planted pilot spend of $14.49 halted the run after repetition 1 by R2 (projected $14.926 against $14.50), 20 trials `not_run`, exit 2. R4, R5 and R6 are planted in the runner's unit tests (#134). |
| D9 Reliability | No infrastructure failure and no journey failure in 200 trials. |
| D11 The receipts | Every `claims.json` row has `trial`, `slot`, `journey_run`, `property`, `decoy`, `verdict`, `reason` and `credited`. `analysis.json` has `runner_metrics`, `attribution_gap` (S9: 40 seeded trials with a finding on the seeded journey, 10 credited, rate 0.33 per arm) and `published_without_defect`. |
| D12 The clock | 02:23:40 to 02:34:15 UTC: 10.6 minutes for 200 mocked trials. A paid trial waits on the model; Study 1's pace (56 minutes for 126 trials) puts the paid run near 1.5 hours. |

**One log line to note.** In the capped run the isolated worker's process exited 1 when the ledger refused it (`worker_process_failed`); the runner still read the refusal and halted by R1. The diagnostic code is not `run_budget_insufficient` on this path.
