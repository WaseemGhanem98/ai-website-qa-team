# Study 3 preregistration: attributed credit, blind plans, ten repetitions, and a Codex CLI arm

**Status on 2026-12-05: draft, not frozen. No paid call has been made for this study.** Of the mechanisms it needs (Round 3, tasks E1 to E5), E1's properties, E3, E4 and E5 are merged. E1's decoys, E2 and the runner work are not, so parts of this design are planned, not tested. Section 9 lists what must land first. The zero-cost dry run on today's `main` is in [STUDY_3_DRY_RUN.md](STUDY_3_DRY_RUN.md).

**How it gets frozen.** Every choice is made in this file. What is still blank is a set of values that do not exist yet: hashes, a commit and an image digest (section 3, "Pins"). The freeze is one commit that fills those values and changes nothing else. After the first paid call, nothing above the Results heading changes. A change after that is a new study with its own preregistration.

**Round.** This is task E6 of [Round 3](handoffs/round-3-evaluation-gaps.md). It follows [MODEL_EVALUATION.md](MODEL_EVALUATION.md) (Study 1, widths 1 and 3) and [MODEL_EVALUATION_WIDE.md](MODEL_EVALUATION_WIDE.md) (Study 2, widths 5 and 7).

## Terms

| Term | Meaning |
|---|---|
| Scenario | One entry of the hidden manifest: a shop with one seeded defect, or a clean shop. |
| Arm | One detector condition: `agents-1`, `agents-3` or `codex-cart`. |
| Trial | One arm on one scenario in one repetition. "Run" means the same thing. |
| Journey run | One worker's pass over one journey (Login, Search or Cart) inside a trial. |
| Finding | One use of the report tool with outcome `bug_candidate`. It commits one public property, its operands and one evidence action. |
| Property | A public behaviour statement the verifier can probe on replayed state (`benchmark/shop/assertions.py`). |
| Decoy | A property that no seeded defect breaks. It is offered beside the real ones and scores nothing. |
| Credited | The gate published the finding under `replay_assertion`, and its property maps to the scenario's seeded defect. |

## 1. Questions and hypotheses

### Questions

1. **Detection with attribution.** When a finding is credited only if its own property fails on its own replayed steps, how many seeded defects does each arm find? Does one agent differ from three specialists?
2. **False findings.** How often is a finding published on a clean shop? How often does the model commit to a decoy, to a property that holds, or to one the verifier cannot decide?
3. **Harness.** On Cart, does the Codex CLI harness find the same defects as the team harness, with the same model, plan, controls and limits? What does it cost?
4. **Reliability and cost at ten repetitions.** How often does a trial complete every assigned journey, how long does it take, and what does it cost?

### Hypotheses

Each was written before any paid trial of this study and after seeing Studies 1 and 2.

| # | Hypothesis | Direction expected | What counts against it |
|---|---|---|---|
| H1 (primary) | Width does not change detection. | No difference in attributed recall between `agents-1` and `agents-3`. | Exact McNemar p < 0.05 on the 120 matched seeded pairs. |
| H2 | Journey-level credit overstated detection. | The attribution gap (metric S9) is above zero: some seeded trials raise a finding in the right journey but earn no credit. Study 1's claim audit suggests about a quarter of credits (12 of 50). | A gap below 5% of seeded trials in both API arms. |
| H3 | The gate publishes nothing on a clean shop. | 0 of 90 clean trials per arm. | One or more clean trials with a published finding, in any arm. |
| H4 | The model does not pick properties blindly. | At most 10% of findings name a decoy. | More than 10% in any arm. |
| H5 | The harness type does not change Cart detection. | No difference in attributed Cart recall between `codex-cart` and the Cart specialist of `agents-3`. | Exact McNemar p < 0.05 on the 50 matched Cart pairs. |
| H6 | Codex costs more per Cart run. | Mean cost per Cart run is higher for `codex-cart` than for the `agents-3` Cart specialist, because Codex resends its instructions each turn. | Codex's mean is equal or lower. |
| H7 | Specialists are faster. | Median trial time of `agents-3` is below that of `agents-1`. | It is equal or higher. |
| H8 | Trials are mostly reliable. | At most 15% unreliable trials in each arm. Study 1 had 6% and 13%. | More than 15% in any arm. |
| H9 | The property list is a hint. | At least one of the three defects that earlier arms rarely found (`cart.discount_applied_twice`, `login.logout_keeps_session`, `search.drops_last_result`) is credited in 5 or more of 10 trials in an API arm. | All three stay at 3 of 10 or fewer in both API arms. |
| H10 | The tuned Cart plan was not what found `cart.total_ignores_quantity`. | Credited in 8 or more of 10 trials in each API arm with the blind plan. Study 1 found it in 6 of 6 with the tuned plan. | 7 of 10 or fewer in either API arm. |

Wording rule for H1 and H5: "no difference" may be written only if the 95% interval of the paired difference lies inside ±10 percentage points. Otherwise the result is "not distinguishable at this sample size".

### What each result changes

| Result | What we do |
|---|---|
| H1 not rejected | The final report says width changes time and cost, not detection, and recommends by time and cost. |
| H1 rejected | The report recommends the better arm for detection and says what the other arm trades for it. |
| H2 holds | `FINAL_ASSESSMENT.md` labels the recall in Studies 1 and 2 as journey-level upper bounds and leads with Study 3. |
| H2 fails | The report says the earlier recall was not mostly credit inflation, with the gap and its interval. |
| H3 fails | The claim "no false finding was published" is withdrawn for that arm. Each case is read and reported. A clean shop has no defect, so each case is a fault in a probe or in the shop. It is fixed after the study and the count stays. |
| H5 rejected | The difference is reported as a harness effect on Cart only. |

## 2. Arms, conditions and the grid

### Arms

| Arm | Detector | Workers and journeys |
|---|---|---|
| `agents-1` | Team harness, model through the API | One worker runs Login, Search and Cart in that order, with the whole trial budget. |
| `agents-3` | Team harness, model through the API | Three specialists, one per journey, run at the same time with a third of the trial budget each. |
| `codex-cart` | Codex CLI 0.153.0 as a sandboxed worker | One worker runs Cart. The Codex worker supports Cart only (`src/harnesses/codex_worker.py`). |

Widths 5 and 7 are not in this study.

### Scenarios

The benchmark is the hidden manifest used by Studies 1 and 2, sha256 `f1fb1e8c7d8d74a536f739461cdc71f8275e4262217ddb74852b6f5aaf2a284e`. It has 21 scenarios:

- **12 seeded scenarios**, one for each defect in `benchmark/shop/defects.py`: 3 Login, 4 Search, 5 Cart.
- **9 clean entries.** They are the same shop with no defect under nine ids. So "clean" is one condition, and it gets 9 × 10 = 90 trials per arm.

The API arms run all 21 scenarios. `codex-cart` runs the 14 scenarios where Cart is in scope: the 5 Cart defects and the 9 clean entries. It skips the 7 Login and Search scenarios.

### Repetitions

10 repetitions of every scenario in every arm that runs it. This is the instructor's minimum of 10 trials per condition per scenario ([INSTRUCTOR_APPROVAL.md](INSTRUCTOR_APPROVAL.md), question 5).

### The grid (trials per cell)

| Scenario | Journey | `agents-1` | `agents-3` | `codex-cart` |
|---|---|---|---|---|
| `login.valid_rejected` | Login | 10 | 10 | not run |
| `login.wrong_password_accepted` | Login | 10 | 10 | not run |
| `login.logout_keeps_session` | Login | 10 | 10 | not run |
| `search.case_sensitive` | Search | 10 | 10 | not run |
| `search.drops_last_result` | Search | 10 | 10 | not run |
| `search.empty_query_error` | Search | 10 | 10 | not run |
| `search.no_results_message_missing` | Search | 10 | 10 | not run |
| `cart.total_ignores_quantity` | Cart | 10 | 10 | 10 |
| `cart.remove_wrong_item` | Cart | 10 | 10 | 10 |
| `cart.negative_quantity_accepted` | Cart | 10 | 10 | 10 |
| `cart.not_persisted` | Cart | 10 | 10 | 10 |
| `cart.discount_applied_twice` | Cart | 10 | 10 | 10 |
| Clean (9 entries × 10) | all | 90 | 90 | 90 |
| **Seeded trials** | | **120** | **120** | **50** |
| **All trials** | | **210** | **210** | **140** |

| Total | Count |
|---|---|
| Trials | 210 + 210 + 140 = **560** |
| Workers | 210 + 630 + 140 = 980 |
| Journey runs | 630 + 630 + 140 = 1,400 |
| Matched seeded pairs, `agents-1` against `agents-3` | 120 |
| Matched Cart pairs, `codex-cart` against the `agents-3` Cart specialist | 50 seeded, 90 clean |

A pilot of 9 trials comes first (section 7). Its results are not evidence and are not in these counts.

## 3. What is fixed

| Item | Value |
|---|---|
| Provider and model | OpenAI `gpt-5.4-mini-2026-03-17`, the dated snapshot in `src/harnesses/openai_model.py`. Responses endpoint, low reasoning effort, `store: false`, no parallel tool calls, default sampling. A reply that names another model ends the study (section 5). |
| Codex CLI | 0.153.0, the npm package checked against its sha512 in `docker/codex-host/Dockerfile`. `exec --sandbox read-only --ask-for-approval never --ephemeral`. |
| Benchmark | The hidden manifest above. It stays outside the repository. |
| Test plans | The blind plans from E3, written from `docs/SHOP_SPEC.md` only and pinned by hash in `tests/benchmark/test_blind_plans.py`. One plan per journey. All three arms use the same Cart plan. |
| Controls | The control list in `benchmark/shop/controls.py` with E3's neutral names, at most 16 per journey. `codex-cart` gets the same full Cart list as the API Cart worker. |
| Credit | `replay_assertion` everywhere: verifier, gate, scorer and receipts. A finding is credited only when its own property fails on the state its own replayed steps produce. No journey-oracle credit appears in any number of this study. |
| Properties and decoys | The report tool offers the journey's properties from `benchmark/shop/assertions.py`, real and decoy together, in alphabetical order by public name, the same in every trial and arm. Nothing marks a decoy. Each finding commits exactly one property. The study needs at least one decoy per journey. |
| Path | The brokered, isolated path on the Linux host (Ubuntu 24.04 arm64 container from #120), `--isolated` in `scripts/run_model_eval.py` since #128. The worker and the Codex CLI run in a sandbox with no network and no key. Only the broker holds the key and reaches OpenAI. Every request is reserved in the ledger before it is sent. |
| Rate card | `conservative-2026-11-22`: 1 micro-USD per input token and 5 per output token ($1.00 and $5.00 per million). All caps and all costs in this file are at this rate card. It is the ledger's conservative price, above what OpenAI bills (section 7). |
| Seed and order | Seed `20261206`. Scenario order is shuffled per repetition and arm order per scenario (`src/evaluation/runner.py`). The three arms of a scenario run back to back, so the arms are matched in time. The provider gets no seed. |
| Isolation between workers | Each worker has its own shop, database, artifacts, verifier and signing key. The shop is reset before each journey and before each verification. |
| What the model sees | The plan, the control names, the property names and the pages. It never sees a scenario id, a defect id, an oracle id, the arm name or the repetition number. |

### Per-run limits

| Limit | API worker (`agents-1`, `agents-3`) | `codex-cart` |
|---|---|---|
| Model turns per journey | 16 | 16 |
| Control activations per journey | 14 | 14 |
| Provider requests per journey | 16 (one per turn) | 16 |
| Input tokens per request | 32,000 | Request body at most 262,144 bytes |
| Output tokens per request | 2,048 | 2,048 |
| Time per journey | 120 s | 120 s |
| Per trial: cost | $0.60, split equally among the workers ($0.20 each at width 3) | $0.25 |
| Per trial: gateway actions | 192 (64 per specialist) | 64 |
| Per trial: tokens | 1,536,000 input and 98,304 output | 512,000 input and 32,768 output |
| Per trial: time | 600 s | 600 s |

The API limits are those of Studies 1 and 2. The Codex limits are raised from the worker's current 10 turns, 8 activations and 12 requests to match the API Cart worker. That change is a dependency (section 9).

### Pins (values filled by the freeze commit)

| Pin | Value |
|---|---|
| Commit the study runs at | _at freeze_ |
| Hidden manifest sha256 | `f1fb1e8c7d8d74a536f739461cdc71f8275e4262217ddb74852b6f5aaf2a284e` |
| Pilot manifest sha256 | `b5856a126db88af3868e9b2af9d19ce033d20a9ac5ce0303097e6f3a6354f111` |
| Blind plans sha256 (`tests/benchmark/test_blind_plans.py`) | `c18ba7ea6940691f5184790c12294caa6670d7e754da73f0caa8f7641d832831`, as pinned on `main` since #126. It must be the same at the freeze. |
| Control list sha256 | _at freeze_ |
| Property list sha256, real and decoy | _at freeze, from E1_ |
| Configuration fingerprint, API arms | _at freeze_ |
| Configuration fingerprint, `codex-cart` | _at freeze_ |
| Linux host image digest | _at freeze_ |
| Exact run commands | _at freeze_ |

## 4. Metrics

Every count is per arm. Every rate is reported with its numerator and denominator. A rate with a zero denominator is reported as "none".

**Outcome of a finding.** Each finding ends in exactly one class:

| Class | Meaning |
|---|---|
| `invalid` | Refused before verification: a bad evidence reference. |
| `rejected_evidence` | The evidence was missing, modified or from another attempt. |
| `reproduced` | Its property failed on its replayed state, and the gate published it. |
| `not_reproduced` | Its property held on its replayed state. |
| `inconclusive` | The verifier could not decide. A reason is recorded: for example `replay_diverged`, `subject_mismatch`, `ambiguous_state`, `unmodeled_action`. |
| `infra_error` | Verification failed for an infrastructure reason. |

A `reproduced` finding is **credited** when its property maps to the scenario's seeded defect. Otherwise it is a **wrong publication**.

### Primary metric

| ID | Metric | Formula | Receipt fields |
|---|---|---|---|
| P1 | Attributed recall | Seeded trials with at least one credited finding ÷ seeded trials assigned. The denominator is 120 for each API arm and 50 for `codex-cart`. An unreliable trial stays in the denominator. | `arms.<arm>.detected`, `arms.<arm>.eligible`, with `credit_basis: "replay_assertion"` in `run.json` and in every trial's `metrics` |

The primary comparison is P1 between `agents-1` and `agents-3`.

### Secondary metrics

| ID | Metric | Formula | Receipt fields |
|---|---|---|---|
| S1 | True positives per scenario | For each of the 12 defects: trials with a credited finding ÷ 10. | `arms.<arm>.per_defect.<defect>.detected` and `.trials` |
| S2 | False positives on the clean scenario | Clean trials with at least one published finding ÷ clean trials assigned (90). | `clean_with_verified_false_positive`, `clean_trials` |
| S3 | Wrong publications on seeded scenarios | Published findings whose property does not map to the seeded defect ÷ unique published findings. | `metrics.unique_reported`, `metrics.correct_unique` |
| S4 | Decoy claims | Findings that name a decoy ÷ all findings. Also: decoy findings that ended `reproduced`, expected 0. | Per finding: `property`, `decoy`, `verdict`. New fields (section 9). |
| S5 | Inconclusive claims | Findings that ended `inconclusive` ÷ findings that reached the verifier, in total and by reason. | Per finding: `verdict`, `reason`. New fields. |
| S6 | Claims that did not reproduce | Findings that ended `not_reproduced` ÷ findings that reached the verifier. | Per finding: `verdict`. `metrics.candidates` and `metrics.reproduced` give the total only. |
| S7 | Claim rate with and without the defect | Completed journey runs with at least one finding ÷ completed journey runs, on journeys that hold the seeded defect and on journeys that hold none. | `seeded_journeys`, `unseeded_journeys` (`journeys`, `with_candidate`) |
| S8 | Cost per run | (Settled + uncertain spend) ÷ trials attempted. Also per journey run, per credited detection, and with requests and tokens per trial. | `cost_microusd`, `uncertain_microusd`, `attempted_trials`, `requests`; per worker `input_tokens`, `output_tokens` |
| S9 | Attribution gap | (Seeded trials with at least one finding on the journey that holds the defect − seeded trials credited) ÷ seeded trials assigned. The first count is what journey-level credit would roughly have scored. | Per trial: findings by journey, joined to the seeded journey on the trusted side. New aggregate. |
| S10 | Reliability | Reliable trials ÷ trials attempted, with journey failures by reason. | `reliable_trials`, `attempted_trials`, `journey_failures`, `infrastructure_trials` |
| S11 | Time | Median and 95th percentile of trial seconds. | `p50_seconds`, `p95_seconds` |
| S12 | Spend against OpenAI's records | For each UTC day of the run: the ledger's requests, input tokens and output tokens against OpenAI's usage export for the study's key and model. They must agree exactly. The ledger's cost must be at least the billed cost. | Ledger totals per UTC day; `started_utc`, `finished_utc` in `run.json` (new); Elad's export (E5) |

Scenario identities are never printed. Only aggregate counts, public defect names and hashes leave the trusted side.

## 5. Exclusions and stop rules

### How a trial is counted

| State | Definition | How it is counted |
|---|---|---|
| Reliable | Every assigned journey completed and was scored. No infrastructure failure. | In every metric. |
| Unreliable, model side | A journey ended because the harness refused the model's output or the model ran out of turns or time: `invalid_report_evidence`, `malformed_provider_response`, a report the offered properties do not allow (for example `assertion_not_offered`), a turn limit, a journey timeout. | In every denominator. The failed journey counts as nothing found. |
| Unreliable, infrastructure | The fixture, executor, sandbox, broker, ledger or host failed, or the provider gave no usable reply (5xx, 429, timeout before a reply). | In every denominator, as nothing found. Reported separately by reason. |
| Not run | The trial never started because a stop rule ended the study first. | Left out of every denominator. Listed by arm and scenario class. |

- **No replacement.** No trial is replaced, rerun or dropped. The primary analysis counts every trial that started.
- **Sensitivity analysis.** P1 is also reported over reliable trials only, labelled as such. It never replaces the primary number.
- **Nothing is rerun to improve a number.** The study runs once. If it is ever run again, that is a new study with its own preregistration, and both results are reported.

### Checks during the run

Only these counters are read while the study runs: spend, the reliable flag and failure code of each trial, and the ledger's fault codes. Detection counts are not read until the run has ended. A check "at a repetition boundary" happens after the last trial of each repetition (56 trials).

### Stop rules

| # | Trigger | Action |
|---|---|---|
| R1 | **Spend cap.** The ledger refuses a hold because an arm's total cap would be passed. | Halt at once. |
| R2 | **Projected overrun.** At a repetition boundary: an arm's spend so far ÷ its trials so far × its total trials is above its total cap. | Halt before the next repetition. |
| R3 | **Budget or broker fault.** Any one of: a ledger total above a cap; a settled cost above its hold; a provider request with no hold; `broker_budget_failed`; a worker found able to read the key or reach the network; a provider reply that names another model. | Halt at once. |
| R4 | **Infrastructure failures.** At a repetition boundary: more than 10% of an arm's trials so far are unreliable for an infrastructure reason. | Halt. |
| R5 | **Unreliable trials.** At a repetition boundary from the second on: more than 30% of an arm's trials so far are unreliable for any reason. | Halt. |
| R6 | **Uncertain spend.** At a repetition boundary: uncertain holds are more than 15% of the spend so far. Study 1 had 4%. | Halt. |
| R7 | **Provider outage.** Three trials in a row fail with a provider error. | Pause. The trials that never started may run within 72 hours, with the same seed and order. A trial that started is never run again. After 72 hours the study ends. |

After a halt under R1 to R6 the study is over. It is reported as partial: the trials that started are analysed as planned, the rest are "not run", and the report says how many full repetitions exist and that the minimum of 10 was not met. The cap is not raised to finish it.

There is no stop for good or bad results.

### The pilot and plumbing faults

- A plumbing fault found in the pilot may be fixed. The fix needs a new freeze commit and a new pilot, inside the same caps.
- A plumbing fault found after the first study trial is not fixed mid-run. If it meets R3 or R4 the study halts. Otherwise the run finishes and the fault is reported as a limit.

## 6. Analysis plan

### Comparisons

| # | Comparison | Data | Interval or test |
|---|---|---|---|
| A1 (primary) | P1, `agents-1` against `agents-3` | 120 matched seeded pairs: the same scenario and repetition in both arms | Exact two-sided McNemar test on the discordant pairs, α = 0.05. With b and c the discordant counts and n = 120: difference (b − c) ÷ n, and its 95% interval ± 1.96 × √(b + c − (b − c)² ÷ n) ÷ n. |
| A2 | P1 per arm | 120 seeded trials (50 for `codex-cart`) | Exact (Clopper-Pearson) two-sided 95% interval. |
| A3 | S1, each defect, per arm | 10 trials | Exact two-sided 95% interval. |
| A4 | S1, each defect, between the API arms | 10 matched pairs per defect | Exact McNemar per defect, Holm-adjusted over the 12 defects. |
| A5 | S2 per arm | 90 clean trials | Exact one-sided 95% upper bound. |
| A6 | S4, S5, S6 per arm | All findings | Counts and exact two-sided 95% intervals. S5 also by reason. |
| A7 | P1 on Cart, `codex-cart` against the `agents-3` Cart specialist | 50 matched Cart pairs | Exact two-sided McNemar test, α = 0.05, and the difference with its 95% interval as in A1. |
| A8 | S8 and S11 per arm | All trials | Mean, median, minimum and maximum. No test. H6 and H7 are read from the means and medians. |
| A9 | S10 per arm | All trials | Exact one-sided 95% upper bound on the failure rate. |
| A10 | S9 per API arm | 120 seeded trials | Count and exact two-sided 95% interval. |
| A11 | Study 3 beside Studies 1 and 2 | Published aggregates | A table, side by side. No test, and no pooling: the credit basis, plans and path differ. |

**Multiplicity.** A1 is the one primary test. A4 is Holm-adjusted. Everything else is secondary, with unadjusted intervals, and is labelled exploratory.

**Reading the findings.** Every published finding on a clean shop, every wrong publication and every decoy that reproduced is read, described and reported, with the verifier's expected and observed values. No number changes because of that reading.

### What ten repetitions can bound

| Case | What the data can say |
|---|---|
| One defect, one arm, 10 of 10 credited | The true rate is at least 69% (95% interval 69% to 100%). |
| One defect, one arm, 0 of 10 | The true rate is at most 31%. |
| One defect, one arm, 5 of 10 | 19% to 81%. Nearly nothing. |
| One defect, between arms, 10 matched pairs | Unadjusted, p < 0.05 needs at least 6 discordant pairs, all in one direction (or 8 to 1). After Holm over 12 defects, it needs 9 or 10 discordant pairs, all in one direction. |
| P1 for one API arm, 120 trials | Half-width of about 8 to 9 percentage points near 50% to 70%. |
| A1, 120 pairs | With about 20 discordant pairs (Study 1 had 17% discordant), a 15 to 5 split is the smallest that reaches p < 0.05. That is a difference of about 8 percentage points. The interval's half-width is about 7 points. |
| A7, 50 pairs | With about 9 discordant pairs, only 8 to 1 or 9 to 0 reaches p < 0.05. The interval's half-width is about 12 points, so "no difference" cannot be claimed for the harness. |
| S2, 0 of 90 clean trials | The false-positive rate per clean trial is at most 3.3% (one-sided 95%). |
| S10, 0 failures in 210 trials | The failure rate is at most 1.4%. |

### What this study cannot show

- **Other defects.** The 120 seeded trials are 12 defects, 10 times each. The intervals describe these 12 defects. They are not a sample of defects in general.
- **Small differences.** A width effect under about 8 points, or a per-defect difference short of nearly all-or-nothing, is invisible here.
- **Equivalence of the harnesses.** 50 pairs can show a large harness effect on Cart. They cannot show there is none.
- **Other models, sites or days.** One model snapshot, one loopback shop, one run. The provider samples at its defaults, so another run would differ in detail.
- **Codex on Login and Search.** The Codex worker runs Cart only.
- **Widths 5 and 7.** Not run under this credit basis.
- **Why credit changed since Study 1.** Credit, plans, controls and path all change at once. S9 separates the effect of credit inside this study. The comparison with Study 1 (A11) cannot separate the rest.
- **Bugs outside the property list.** A real defect with no property earns nothing, by design.
- **OpenAI's invoice.** Costs are at the rate card, which overstates. S12 compares tokens with OpenAI's export. It is not an invoice.

## 7. Budget

All figures are at the rate card. The arithmetic uses the per-run spend the earlier runs recorded.

### What the earlier runs cost

| Source | Recorded | Per run |
|---|---|---|
| Study 1, `agents-1` ([results/model-eval-hidden.json](results/model-eval-hidden.json)) | $2.753724 settled + $0.042240 uncertain over 63 trials | $0.04438 per trial |
| Study 1, `agents-3` | $2.734829 settled + $0.211200 uncertain over 63 trials | $0.04676 per trial |
| Study 1 pilot | $0.259 over 6 trials | $0.0432 per trial |
| Study 1, both arms | 3,539 requests over 126 trials | 28.1 requests per trial, about 9.4 per journey |
| Codex live runs ([results/2026-12-04-codex-cli-live.json](results/2026-12-04-codex-cli-live.json)) | $0.177264 settled, none uncertain, over 10 runs and 41 requests; 161,779 input and 3,097 output tokens | $0.01773 per run, $0.00432 per request, 3,946 input and 76 output tokens per request |

Study 2's per-trial costs ($0.067 at width 5 and $0.103 at width 7) are not used: this study has no wide arm.

### API arms (`agents-1` and `agents-3`)

| Step | Arithmetic | Result |
|---|---|---|
| Base | 210 × $0.04438 + 210 × $0.04676 = $9.32 + $9.82 | $19.14 |
| Allowance for the new prompt | The report tool now lists properties and operands, and the plans are new. Assume 300 more input tokens per request: 28.1 × 300 = 8,430 tokens = $0.0084 per trial, 18% of $0.0456. Rounded up to 20%. | × 1.20 |
| Expected | $19.14 × 1.20 | **$22.97**, or $0.0547 per trial |
| Margin | 25% over the expected spend | × 1.25 = $28.71 |
| **Proposed total cap** | Rounded up to a dollar | **$29.00** |
| **Proposed per-run cap** | The trial budget of Studies 1 and 2, unchanged: $0.60 per trial, $0.20 per specialist. It is 11 times the expected trial and did not bind before. | **$0.60** |

The 300-token allowance is an assumption, not a measurement. The pilot measures it.

### `codex-cart`

| Step | Arithmetic | Result |
|---|---|---|
| Recorded | 10 runs of a three-step objective, 3 to 5 requests each | $0.0177 per run |
| Requests per run in this study | The blind Cart plan and the full control list make a run as long as an API Cart journey. Assume 12 requests of the 16 allowed. This is an assumption. | 12 |
| Input tokens for 12 requests | A least-squares fit of the ten receipts gives 3,798 tokens per request plus 94 for each earlier turn: 12 × 3,798 + 94 × 66 = 45,576 + 6,204 = 51,780. Plus the same 300-token allowance: 12 × 300 = 3,600. | 55,380 tokens = $0.0554 |
| Output tokens | 12 × 76 = 912 tokens at 5 micro-USD | $0.0046 |
| Expected | ($0.0554 + $0.0046) × 140 runs | **$8.40**, or $0.060 per run |
| Margin | 25% over the expected spend | × 1.25 = $10.50 |
| **Proposed total cap** | Rounded up to a dollar | **$11.00** |
| Check against the request limit | A run that uses all 16 requests: 16 × 3,798 + 94 × 120 + 16 × 300 = 76,848 input tokens, plus 16 × 76 output = $0.0829. If every run did, 140 × $0.0829 = $11.61, above the cap. Rules R1 and R2 cover that case. | |
| **Proposed per-run cap** | A run at the request limit settles about $0.083. The last request's hold is its body size in bytes plus 2,000, plus 2,048 output tokens: about $0.05. Sum $0.13, with headroom. | **$0.25** |

### Pilot and the go rule

1. **Pilot.** One repetition of the public three-scenario manifest (two clean scenarios and `cart.total_ignores_quantity`) in all three arms: 9 trials. It runs on the study's ledgers and counts against the caps. Expected cost: 6 × $0.0547 + 3 × $0.060 = $0.51. Only its cost and any plumbing fault are recorded. Its results are not evidence.
2. **Go rule, per arm group.** Let *c* be the pilot's mean cost per trial for the group, uncertain holds included. The study starts only if 1.10 × *c* × (the group's study trials) + the group's pilot spend ≤ the group's total cap. The groups are the API arms (420 trials, $29.00) and `codex-cart` (140 trials, $11.00).
3. **If the rule fails.** The study does not start. The repetitions are not reduced below 10 to fit. A higher cap needs a new approval before any study trial.

### Summary

| Arm group | Trials | Expected | Per-run cap | Total cap |
|---|---|---|---|---|
| API worker, `agents-1` and `agents-3` | 420 + 6 pilot | $22.97 | $0.60 | $29.00 |
| Codex CLI, `codex-cart` | 140 + 3 pilot | $8.40 | $0.25 | $11.00 |
| **Study 3** | **560 + 9 pilot** | **$31.37** | | **$40.00** |

**The caps are at the ledger's prices, on purpose.** The ledger reserves and settles every request at the rate card, so a cap can only be enforced in those dollars. The rate card is above the bill:

- **OpenAI's export for 2026-12-04** ([USAGE_RECONCILIATION.md](USAGE_RECONCILIATION.md)): the ledger said $0.1915 and OpenAI billed $0.0612, about a third. The bill works out to $0.75 and $4.50 per million input and output tokens, with cached input at $0.075, and 73% of that day's input was cached.
- **What that means here.** If this study's requests are cached at a similar rate, the bill for the expected $31.37 would be near $10. That is not a forecast: that day was mostly Codex runs, and the share of cached input in this study is unknown. With no caching at all, the bill would be about three quarters of the ledger's figure.

Live spend before this study is $17.74 at the rate card ($17.56 from the earlier ledgers plus $0.18 for the Codex runs), with one more $0.04 hold still uncertain. That is inside the $25 approved so far. Study 3 is not covered by that approval.

### Approval

No paid call for this study happens until Elad names all four values for each arm group. The proposed values are in the summary above.

| Arm group | Provider | Model | Per-run cap | Total cap | Named by Elad on |
|---|---|---|---|---|---|
| API worker (`agents-1`, `agents-3`) | | | | | |
| Codex CLI (`codex-cart`) | | | | | |

## 8. Threats to validity

### Carried over from Studies 1 and 2

| # | Threat in the earlier studies | Addressed by | What remains |
|---|---|---|---|
| T1 | **Journey-level credit.** Any failing oracle in the journey credited the finding, so a vague or wrong claim could score. | **E1** (a public property per tested behaviour, plus decoys) and **E2** (the harness commits one property per finding, with `replay_assertion` credit everywhere). | A defect with no property earns nothing. Carts too long for the observation limit stay inconclusive. |
| T2 | **A tuned plan.** The Cart plan was tuned on `cart.total_ignores_quantity`. | **E3** (plans rewritten by an agent that sees only `docs/SHOP_SPEC.md` and the control list). | The spec itself was written with knowledge of the defect catalog. H10 tests the tuned defect. |
| T3 | **Leading control names**, such as `search_mug_capitals` and `set_mug_quantity_negative`. | **E3** (neutral control names). | The controls are still hand-written, and a fixed vocabulary encodes test design. Not addressed. |
| T4 | **Small sample.** Three repetitions against a minimum of ten. | **E6**, this study: ten repetitions. | Ten bounds little per defect (section 6). |
| T5 | **Not the isolated path.** The worker read the key itself and its egress was not restricted. | **E4** (the evaluation worker on the brokered, isolated path on the Linux host). | The container's own egress is not restricted. Only the sandbox inside it has no network. |
| T6 | **Spend not reconciled.** Costs were metered by our rate card only. | **E5** (ledgers compared with OpenAI's usage export). | The export is per UTC day and model, not per request, so a matching day could hide two errors that cancel. The key must be used for nothing else on the days of the run. |
| T7 | **Codex CLI not in the numbers.** | **E6**, this study: the `codex-cart` arm. | Cart only. |
| T8 | **A subjective claim audit.** The coding agent read cited pages and judged them. | **E1** and **E2**: the verifier decides attribution. | The reading in section 6 is description only. |
| T9 | **Arms not matched in time.** Study 2 compared its arms with a run three hours older. | **E6**: all three arms of a scenario run back to back. | The comparison with Studies 1 and 2 (A11) is still unmatched. |
| T10 | **One model, one shop, default sampling.** | Not addressed. | Stays a limit. |

### New in this study

| # | Threat | Check |
|---|---|---|
| N1 | **The property list is a hint list.** It mirrors the defect catalog, so it tells the model what to look at. | Decoys measure blind picking (S4, H4). H9 predicts the hint effect. Credit still needs the model's own steps to reach the failing state. |
| N2 | **Probes can be wrong.** The review of #122 found claims that reproduced on a clean shop. | S2 and the decoy count would show it. Each case is read and reported, and stays counted. |
| N3 | **The model has seen this shop.** Studies 1 and 2 ran the same manifest with the same model. | Requests use `store: false` and the model keeps no memory between calls. The plans and property names are new. |
| N4 | **The cost estimate rests on two assumptions**: 300 more tokens per request, and 12 requests per Codex run. | The pilot and the go rule (section 7). |
| N5 | **`codex-cart` is compared with a specialist inside a three-worker trial.** | Each worker has its own shop and browser. A7 is labelled secondary. |

## 9. Dependencies

### What must be merged before the study may start

| Task | What it delivers | PR | State on 2026-12-05 | Needed for |
|---|---|---|---|---|
| E1 | A property for every seeded defect in Login, Search and Cart. Decoy properties with ids that score nothing. | [#122](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/122) for the 12 properties. The decoy PR is not open yet. | #122 merged. Decoys in progress. | P1, S1 to S6, S9. Start blocker. |
| E2 | The harness offers each journey's properties in its report tool, in name order, and commits one per finding. | [#129](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/129) | In review. The option is off by default. | P1 and every credit-based metric. Start blocker. |
| E3 | `docs/SHOP_SPEC.md`, blind plans written from it, neutral control names, and the hash test. | [#126](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/126), landed with #127 | Merged. No model has run the new plans. | The plan and control pins. Start blocker. |
| E4 | The evaluation worker on the brokered, isolated path on the Linux host (`--isolated`). The worker never reads the key. | [#128](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/128) | Merged | The path. Start blocker. |
| E5 | Reconciliation of the ledgers with OpenAI's usage export, per UTC day and model. | [#127](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/127) | Merged. 2026-12-04 matches exactly. | S12. Not a start blocker: it needs the run's own export, so it follows the run. It must be done before spend is reported. |
| E6, credit in the runner | `replay_assertion` credit in the evaluation path: the verifier, gate, scorer and receipts that `scripts/run_model_eval.py` uses. | None yet. The main session does this now that #128 has landed. | Not started | P1 and every credit-based metric. Start blocker. |
| E6, the rest of the runner work | The `codex-cart` condition on its 14 scenarios, the matched Codex limits and inputs, the per-finding receipt fields, per-arm-group caps, a halt at a cap, the repetition-boundary checks, and a run cap above today's $20 ceiling. | None yet | Not started | Sections 2, 4, 5 and 7. Start blocker. |

The gap list in [STUDY_3_DRY_RUN.md](STUDY_3_DRY_RUN.md) names each missing piece against today's `main`.

### What the dry run must show first

The real dry run is on the freeze commit, on the Linux host, with the provider mocked and no network. It runs the full grid: 560 trials. It costs nothing. It must show all of this:

| # | Check | Passes when |
|---|---|---|
| D1 | The grid | 210, 210 and 140 trials, with 10 per scenario in every cell of section 2. |
| D2 | The pins | `run.json` records `credit_basis: "replay_assertion"`, the commit, the hashes of the plans, controls and properties, the image digest, and the UTC start and end. |
| D3 | Attribution | The mock commits one fixed Cart property. It is credited on that property's defect only. On today's `main` the same fixed Cart claim is credited with all five Cart defects ([STUDY_3_DRY_RUN.md](STUDY_3_DRY_RUN.md)). |
| D4 | Every counter can count | Planted cases give a count above zero for each of: a credited finding, a decoy claim, an `inconclusive` finding with its reason, a `not_reproduced` finding, an `invalid` finding. Counters that a correct system keeps at zero (a clean false positive, a wrong publication, a decoy that reproduced) are shown to count in a unit test on synthetic records. |
| D5 | The clean shop | No finding is published on any clean trial. |
| D6 | The path | The worker process holds no key and has no network. Every mock provider request came through the broker, with a hold made first. |
| D7 | The budget | The ledger total equals the sum of the receipts. No worker receipt is `budget_exceeded`. A planted tiny cap halts the run before another request is sent (R1), and the trials after it are recorded as not run. On today's `main` the runner carries on and records them as failed trials ([STUDY_3_DRY_RUN.md](STUDY_3_DRY_RUN.md), gap G17). |
| D8 | The stop rules | Planted failures trigger R2, R4 and R5 at a repetition boundary. A paused run continues with only the trials that never started (R7). |
| D9 | Reliability | No infrastructure failure in 560 trials. |
| D10 | The Codex arm | `codex-cart` runs through the same runner with the offline Codex transport, with the full Cart control list, the blind Cart plan and the matched limits. |
| D11 | The receipts | Every field named in section 4 is present. |
| D12 | The clock | The dry run's wall time is recorded, to plan the paid run. Study 1 took 56 minutes for 126 trials, so 560 trials are expected to take about four hours. |

If any check fails, the study does not start.

## Results

None. The study has not been frozen, approved or run.
