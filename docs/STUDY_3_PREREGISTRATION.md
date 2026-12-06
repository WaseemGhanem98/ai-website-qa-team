# Study 3 preregistration: attributed credit, blind plans and ten repetitions, inside a $15 ceiling

**Frozen on 2026-12-06** by the commit that fills the pins of section 3 and the approval of section 7; no paid call was made before it. The draft status below is kept as written.

**Status on 2026-12-05: draft, not frozen. No paid call has been made for this study.** Of the mechanisms it needs (Round 3, tasks E1 to E5), E1 to E5 and the runner PR (#132) are merged. The isolated broker's property offers are delivered by #133, which is open. The rest of the runner work is not yet done, so parts of this design are planned, not tested. Section 9 lists what must land first. The zero-cost dry run on `main` is in [STUDY_3_DRY_RUN.md](STUDY_3_DRY_RUN.md).

**Revised on 2026-12-05 for a spending ceiling.** The first draft of this file proposed 560 trials in three arms and caps of $40.00. Elad then set a ceiling of $15 for all further model spend, in his words "max 15$ all around". The grid below is cut to fit: 200 trials in two arms, with proposed caps of $14.50. Section 2 says what was cut and why, and section 6 says what the smaller study can no longer show. The ceiling is not an approval: the approval block in section 7 is still blank.

**How it gets frozen.** Every choice is made in this file. What is still blank is a set of values that do not exist yet: hashes, a commit and an image digest (section 3, "Pins"). The freeze is one commit that fills those values and changes nothing else. After the first paid call, nothing above the Results heading changes. A change after that is a new study with its own preregistration.

**Round.** This is task E6 of [Round 3](handoffs/round-3-evaluation-gaps.md). It follows [MODEL_EVALUATION.md](MODEL_EVALUATION.md) (Study 1, widths 1 and 3) and [MODEL_EVALUATION_WIDE.md](MODEL_EVALUATION_WIDE.md) (Study 2, widths 5 and 7).

**Numbering.** Hypotheses, metrics, comparisons and checks keep the numbers of the first draft. An item that was cut is marked "withdrawn" and its number is not reused.

## Terms

| Term | Meaning |
|---|---|
| Scenario | One entry of the study's manifest: a shop with one seeded defect, or a clean shop. |
| Arm | One detector condition: `agents-1` or `agents-3`. |
| Trial | One arm on one scenario in one repetition. |
| Run | One invocation of the runner, with its run cap (`--run-cap-usd`). This study has two on one ledger: the pilot and the study. |
| Match group | The trials of one scenario in one repetition: one trial in each arm. |
| Journey run | One worker's pass over one journey (Login, Search or Cart) inside a trial. |
| Finding | One use of the report tool with outcome `bug_candidate`. It commits one public property, its operands and one evidence action. |
| Property | A public behaviour statement the verifier can probe on replayed state (`benchmark/shop/assertions.py`). |
| Decoy | A property that no seeded defect breaks. It is offered beside the real ones and scores nothing. |
| Credited | The gate published the finding under `replay_assertion`, and its property maps to the scenario's seeded defect. |

## 1. Questions and hypotheses

### Questions

1. **Detection with attribution.** When a finding is credited only if its own property fails on its own replayed steps, how many seeded defects does each arm find? Does one agent differ from three specialists?
2. **False findings.** How often is a finding published where there is no defect? How often does the model commit to a decoy, to a property that holds, or to one the verifier cannot decide?
3. **Harness.** Withdrawn with the Codex arm (section 2).
4. **Reliability and cost at ten repetitions.** How often does a trial complete every assigned journey, how long does it take, and what does it cost?

### Hypotheses

Each was written before any paid trial of this study and after seeing Studies 1 and 2.

| # | Hypothesis | Direction expected | What counts against it |
|---|---|---|---|
| H1 (primary) | Width does not change detection. | No difference in attributed recall between `agents-1` and `agents-3`. | Exact McNemar p < 0.05 on the 90 matched seeded pairs. |
| H2 | Journey-level credit overstated detection. | The attribution gap (metric S9) is above zero: some seeded trials raise a finding in the right journey but earn no credit. Study 1's claim audit suggests about a quarter of credits (12 of 50). | A gap below 5% of seeded trials in both arms. |
| H3 | The gate publishes nothing where there is no defect. | 0 of 10 clean trials per arm with a published finding, and 0 of 210 journey runs without a seeded defect per arm (metric S13). | One or more, in either arm. |
| H4 | The model does not pick properties blindly. | At most 10% of findings name a decoy. | More than 10% in either arm. |
| H5 | Withdrawn with the Codex arm. | | |
| H6 | Withdrawn with the Codex arm. | | |
| H7 | Specialists are faster. | Median trial time of `agents-3` is below that of `agents-1`. | It is equal or higher. |
| H8 | Trials are mostly reliable. | At most 15% unreliable trials in each arm. Study 1 had 6% and 13%. | More than 15% in either arm. |
| H9 | The property list is a hint. | At least one of the three defects that earlier arms rarely found (`cart.discount_applied_twice`, `login.logout_keeps_session`, `search.drops_last_result`) is credited in 5 or more of 10 trials in an arm. | All three stay at 3 of 10 or fewer in both arms. |
| H10 | The tuned Cart plan was not what found `cart.total_ignores_quantity`. | Credited in 8 or more of 10 trials in each arm with the blind plan. Study 1 found it in 6 of 6 with the tuned plan. | 7 of 10 or fewer in either arm. |

Wording rule for H1: "no difference" may be written only if the 95% interval of the paired difference lies inside ±10 percentage points. Otherwise the result is "not distinguishable at this sample size". Section 6 says why this study will almost certainly end with the second wording.

### What each result changes

| Result | What we do |
|---|---|
| H1 not rejected | The final report says this study could not tell the widths apart, gives the interval, and recommends by time and cost. |
| H1 rejected | The report recommends the better arm for detection on these nine defects and says what the other arm trades for it. |
| H2 holds | `FINAL_ASSESSMENT.md` labels the recall in Studies 1 and 2 as journey-level upper bounds and leads with Study 3. |
| H2 fails | The report says the earlier recall was not mostly credit inflation, with the gap and its interval. |
| H3 fails | The claim "no false finding was published" is withdrawn for that arm. Each case is read and reported. A journey with no defect should publish nothing, so each case is a fault in a probe or in the shop. It is fixed after the study and the count stays. |

## 2. Arms, conditions and the grid

### Arms

| Arm | Detector | Workers and journeys |
|---|---|---|
| `agents-1` | Team harness, model through the API | One worker runs Login, Search and Cart in that order, with the whole trial budget. |
| `agents-3` | Team harness, model through the API | Three specialists, one per journey, run at the same time with a third of the trial budget each. |

Widths 5 and 7 are not in this study.

### What was cut to fit the ceiling, and why

The first draft cost an expected $31.37. The ceiling leaves about $11 of expected spend once a margin is kept (section 7). Three things were cut, in this order.

| Cut | Before | After | Why this and not something else |
|---|---|---|---|
| The Codex CLI arm | 140 runs of `codex-cart` | None | It does not bear on the primary question. It was the costliest per unit of information: 50 seeded pairs could show only a very large harness effect. It also needs runner and worker changes that nobody has started. The Codex numbers stay the ten live runs of 2026-12-04 ([CODEX_CLI_HARNESS.md](CODEX_CLI_HARNESS.md)). |
| Clean entries | 9 entries of the same clean shop, 90 trials per arm | 1 entry, 10 trials per arm | The nine entries are one condition. Ten trials meet the minimum of 10 per condition per scenario. The cost is a much weaker bound on clean false positives (section 6). Metric S13 recovers part of it from the journeys of seeded trials that hold no defect. |
| Seeded scenarios | 12 defects | 9 defects | Two arms at 10 repetitions cost about $1.09 per scenario, and 10 scenarios is what fits. |

**Not cut: the repetitions.** Ten per condition per scenario is the instructor's minimum ([INSTRUCTOR_APPROVAL.md](INSTRUCTOR_APPROVAL.md), question 5) and the weak spot this study exists to close.

**Not cut: an API arm.** With one width there is no single-against-multi comparison at all.

### Which three defects are left out

The rule, fixed here: leave out one defect per journey, taken from the defects that every arm of Studies 1 and 2 found in every trial (12 of 12 across the four widths). A defect a hypothesis names stays. A defect whose credits the claim audit called ambiguous stays. A tie is broken by name order.

| Journey | Found 12 of 12 earlier | Left out | Why the others stay |
|---|---|---|---|
| Login | `login.valid_rejected` | `login.valid_rejected` | |
| Search | `search.empty_query_error`, `search.no_results_message_missing` | `search.empty_query_error` | Tie, broken by name order. |
| Cart | `cart.negative_quantity_accepted`, `cart.not_persisted`, `cart.total_ignores_quantity` | `cart.negative_quantity_accepted` | H10 names `cart.total_ignores_quantity`. The audit found the `cart.not_persisted` credits ambiguous. |

**What this does to the numbers.** The three left out are the easy ones: each had a plain symptom (a login error after valid credentials, a server error page, a negative total). So recall on the nine is recall on the harder three quarters of the catalog. It will read lower than recall on all twelve would, and it must never be quoted as recall on the catalog. On these nine defects, Study 1's journey-level recall was 15 of 27 for `agents-1` and 17 of 27 for `agents-3`.

### Scenarios

The study's manifest is a subset of the hidden manifest of Studies 1 and 2 (sha256 `f1fb1e8c…a284e`): the 9 seeded scenarios named below and one of its clean entries. It is a new file outside the repository, and its sha256 is pinned at the freeze.

### Repetitions

10 repetitions of every scenario in both arms.

### The grid (trials per cell)

| Scenario | Journey | `agents-1` | `agents-3` |
|---|---|---|---|
| `login.wrong_password_accepted` | Login | 10 | 10 |
| `login.logout_keeps_session` | Login | 10 | 10 |
| `search.case_sensitive` | Search | 10 | 10 |
| `search.drops_last_result` | Search | 10 | 10 |
| `search.no_results_message_missing` | Search | 10 | 10 |
| `cart.total_ignores_quantity` | Cart | 10 | 10 |
| `cart.remove_wrong_item` | Cart | 10 | 10 |
| `cart.not_persisted` | Cart | 10 | 10 |
| `cart.discount_applied_twice` | Cart | 10 | 10 |
| Clean | all | 10 | 10 |
| `login.valid_rejected` | Login | not run | not run |
| `search.empty_query_error` | Search | not run | not run |
| `cart.negative_quantity_accepted` | Cart | not run | not run |
| **Seeded trials** | | **90** | **90** |
| **All trials** | | **100** | **100** |

| Total | Count |
|---|---|
| Trials | 100 + 100 = **200** |
| Workers | 100 + 300 = 400 |
| Journey runs | 300 + 300 = 600 |
| Matched seeded pairs | 90 |
| Journey runs that hold no seeded defect, per arm | 90 × 2 + 10 × 3 = 210 |

A pilot of 6 trials comes first (section 7). Its results are not evidence and are not in these counts.

## 3. What is fixed

This table is the design. Its last column says what already exists, so that nothing planned reads as built.

| Item | Value | On `main` at `5450126`? |
|---|---|---|
| Provider and model | OpenAI `gpt-5.4-mini-2026-03-17`, the dated snapshot in `src/harnesses/openai_model.py`. Responses endpoint, low reasoning effort, `store: false`, no parallel tool calls, default sampling. A reply that names another model ends the study (section 5). | Yes |
| Benchmark | The 10-scenario manifest of section 2. It stays outside the repository. | No. The 10-scenario file is still to be made (gap G18). |
| Test plans | The blind plans from E3, written from `docs/SHOP_SPEC.md` and the control list only, and pinned by hash in `tests/benchmark/test_blind_plans.py`. One plan per journey. | Yes, since #126. |
| Controls | The control list in `benchmark/shop/controls.py` with E3's neutral names, at most 16 per journey. | Yes, since #126. |
| Credit | `replay_assertion` everywhere: verifier, gate, scorer and receipts, through the runner's `--credit-basis replay_assertion`. A finding will be credited only when its own property fails on the state its own replayed steps produce. No journey-oracle credit appears in any number of this study. | Yes on the default path, since #132: `--credit-basis replay_assertion`. On the isolated path, delivered by #133, open (gap G19). |
| Properties and decoys | The report tool offers the journey's properties from `benchmark/shop/assertions.py`, real and decoy together, in alphabetical order by public name, the same in every trial and arm. Nothing marks a decoy. Each finding commits exactly one property. The study needs at least one decoy per journey. All 12 real properties are offered, including those of the three defects left out. | Partly. The 12 real properties (#122), five decoys (#130: one for Login, two for Search, two for Cart) and the report tool that offers them (#129) are merged. Since #132 the runner turns the offers on with `--credit-basis replay_assertion`. |
| Path | The brokered, isolated path on the Linux host (Ubuntu 24.04 arm64 container from #120), `--isolated` in `scripts/run_model_eval.py` since #128. The worker runs in a sandbox with no network and no key. Only the broker holds the key and reaches OpenAI. Every request is reserved in the ledger before it is sent. | Only with journey-level credit, since #128. One mocked repetition ran that way on the host ([STUDY_3_DRY_RUN.md](STUDY_3_DRY_RUN.md)). With `replay_assertion`, delivered by #133, open (gap G19): the broker offers each journey's properties, and its bubblewrap tests passed on the Linux host, offline. |
| Rate card | `conservative-2026-11-22`: 1 micro-USD per input token and 5 per output token ($1.00 and $5.00 per million). All caps and all costs in this file are at this rate card. It is the ledger's conservative price, above what OpenAI bills (section 7). | Yes |
| Seed and order | Seed `20261206`. Scenario order is shuffled per repetition and arm order per scenario (`src/evaluation/runner.py`). The two arms of a scenario run back to back, so the arms are matched in time. The provider gets no seed. | Yes |
| Isolation between workers | Each worker has its own shop, database, artifacts, verifier and signing key. The shop is reset before each journey and before each verification. | Yes |
| What the model sees | The plan, the control names, the property names and the pages. It never sees a scenario id, a defect id, an oracle id, the arm name or the repetition number. | Yes on the default path, with `--credit-basis replay_assertion`. On the isolated path, delivered by #133, open (gap G19). |

### Per-trial limits

These are the limits of Studies 1 and 2, unchanged, and they exist on `main`.

| Limit | Value |
|---|---|
| Model turns per journey | 16 |
| Control activations per journey | 14 |
| Provider requests per journey | 16, one per turn |
| Input tokens per request | 32,000 |
| Output tokens per request | 2,048 |
| Time per journey | 120 s |
| Per trial: cost | $0.60, split equally among the workers ($0.20 each at width 3) |
| Per trial: gateway actions | 192 (64 per specialist) |
| Per trial: tokens | 1,536,000 input and 98,304 output |
| Per trial: time | 600 s |

### Pins (values filled by the freeze commit)

| Pin | Value |
|---|---|
| Commit the study runs at | `4c951d5ac4fac02f97b8e4131713fcd37b684cbb`, the code on `main` after #138. The run is from a fresh clone at the freeze commit, whose only change from `4c951d5` is this file; `run.json` records that commit as `pins.git_commit`, with `pins.git_dirty`: true when a tracked file differs or a file git does not ignore is untracked. |
| Study manifest sha256 (10 scenarios) | `bee5cace8257a02bbd4570fc2007bdacc553488ab6fa5ba9459b3a976ea56918`: `~/qa-private/study3-manifest.json`, the 9 seeded scenarios of section 2 and `clean-cart-1` (the first clean entry by name). |
| Pilot manifest sha256 | `b5856a126db88af3868e9b2af9d19ce033d20a9ac5ce0303097e6f3a6354f111` |
| Blind plans sha256 (`tests/benchmark/test_blind_plans.py`) | `c18ba7ea6940691f5184790c12294caa6670d7e754da73f0caa8f7641d832831`, as pinned on `main` since #126. It must be the same at the freeze. |
| Control list sha256 | `b02ba29880202254d04b85765b8a8e2e88834291771f7017c2de9acf56932299`. The sha256 of the bytes of `benchmark/shop/controls.py`, recorded as `pins.controls_sha256` (#134). |
| Property list sha256, real and decoy | `properties_sha256` `bce76c78137db1972aa8eb04631f26aa68355b088812a4f5983a7c7288308296`, `assertions_sha256` `d8885ae8edbd2ae39e7e646dc832b1eb2bf6339bfdccb018edbdab550d0dc809`, `oracles_sha256` `918faadb72d725d79279b3b4bfd97ea7d2f40edafe2ad52f4bf11efd350c1c9e`. On `main` the list has 17 names: 12 real and 5 decoys. Three digests together, each over a file's bytes (#134): the public catalog `benchmark/shop/properties.py` (`pins.properties_sha256`), the checks and the real or decoy oracle of each property `benchmark/shop/assertions.py` (`pins.assertions_sha256`), and `DECOY_ORACLES` in `benchmark/shop/oracles.py` (`pins.oracles_sha256`). A change to the decoy split changes at least one of them. |
| Configuration fingerprint | The fingerprint covers the provider, so the paid run's differs from the dry run's (`24873c6b3affc3c40a3ba37ee0de5154dbafbef5583cb605286893d1356b3c03`, provider `mock`). The paid run's is recorded in its `run.json`; the pilot's and the study's must be equal. |
| Linux host image digest | `sha256:7e088e5c6af44ca24d3dbb956d490f57314702676464f6d24c3694154919e2f9` (`qa-codex-host:0.153.0`). Passed with `--image-digest` (`docker image inspect --format '{{.Id}}'`) and recorded as `pins.image_digest` (#134). |
| Exact run commands | From a fresh clone of the freeze commit at `$CLONE`, run from the main checkout so `var/openai-api-key` is the key file. The key reaches the container on stdin and is written to `/home/qa/key` (in-memory, owner-only), never an argument or environment value; the detector sandbox does not mount `/home`. Pilot: `docker run --rm -i --security-opt seccomp=unconfined --security-opt systempaths=unconfined --init --cpus 4 --memory 4g --pids-limit 2048 --read-only --tmpfs /tmp:rw,exec,size=1g --tmpfs /home/qa:rw,size=64m -v "$CLONE:/work:ro" -v "$HOME/qa-private/model-eval/pilot-manifest.json:/manifest/pilot.json:ro" -v "$HOME/qa-private/study3-manifest.json:/manifest/study.json:ro" -v "$HOME/qa-private/study3:/out" qa-codex-host:0.153.0 sh -c 'umask 077 && cat > /home/qa/key && exec python -m scripts.run_model_eval /manifest/pilot.json /out/pilot --repetitions 1 --isolated --credit-basis replay_assertion --widths 1,3 --seed 20261206 --key-file /home/qa/key --ledger /out/ledger.sqlite3 --run-cap-usd 14.50 --image-digest sha256:7e088e5c6af44ca24d3dbb956d490f57314702676464f6d24c3694154919e2f9' < var/openai-api-key`. Study, with `$PILOT_USD` the pilot's spend from its `analysis.json` `ledger`: `docker run --rm -i --security-opt seccomp=unconfined --security-opt systempaths=unconfined --init --cpus 4 --memory 4g --pids-limit 2048 --read-only --tmpfs /tmp:rw,exec,size=1g --tmpfs /home/qa:rw,size=64m -v "$CLONE:/work:ro" -v "$HOME/qa-private/model-eval/pilot-manifest.json:/manifest/pilot.json:ro" -v "$HOME/qa-private/study3-manifest.json:/manifest/study.json:ro" -v "$HOME/qa-private/study3:/out" qa-codex-host:0.153.0 sh -c 'umask 077 && cat > /home/qa/key && exec python -m scripts.run_model_eval /manifest/study.json /out/study --repetitions 10 --pilot-spend-usd $PILOT_USD --isolated --credit-basis replay_assertion --widths 1,3 --seed 20261206 --key-file /home/qa/key --ledger /out/ledger.sqlite3 --run-cap-usd 14.50 --image-digest sha256:7e088e5c6af44ca24d3dbb956d490f57314702676464f6d24c3694154919e2f9' < var/openai-api-key`. The container has network access (the broker reaches OpenAI); the detector sandbox inside it has none. |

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
| P1 | Attributed recall on the nine defects | Seeded trials with at least one credited finding ÷ seeded trials assigned. The denominator is 90 per arm. An unreliable trial stays in the denominator. | `arms.<arm>.detected`, `arms.<arm>.eligible`, with `credit_basis: "replay_assertion"` in `run.json` and in every trial's `metrics` |

The primary comparison is P1 between `agents-1` and `agents-3`.

### Secondary metrics

| ID | Metric | Formula | Receipt fields |
|---|---|---|---|
| S1 | True positives per scenario | For each of the 9 defects: trials with a credited finding ÷ 10. | `arms.<arm>.per_defect.<defect>.detected` and `.trials` |
| S2 | False positives on the clean scenario | Clean trials with at least one published finding ÷ clean trials assigned (10). | `clean_with_verified_false_positive`, `clean_trials` |
| S3 | Wrong publications on seeded scenarios | Published findings whose property does not map to the seeded defect ÷ unique published findings. | `metrics.unique_reported`, `metrics.correct_unique` |
| S4 | Decoy claims | Findings that name a decoy ÷ all findings. Also: decoy findings that ended `reproduced`, expected 0. | Per finding in `claims.json`: `property`, `decoy`, `verdict` (#135, gap G5). |
| S5 | Inconclusive claims | Findings that ended `inconclusive` ÷ findings that reached the verifier, in total and by reason. | Per finding in `claims.json`: `verdict`, `reason` (#135). |
| S6 | Claims that did not reproduce | Findings that ended `not_reproduced` ÷ findings that reached the verifier. | Per finding in `claims.json`: `verdict` (#135). `metrics.candidates` and `metrics.reproduced` give the total only. |
| S7 | Claim rate with and without the defect | Completed journey runs with at least one finding ÷ completed journey runs, on journeys that hold the seeded defect and on journeys that hold none. | `seeded_journeys`, `unseeded_journeys` (`journeys`, `with_candidate`) |
| S8 | Cost per trial | (Settled + uncertain spend) ÷ trials attempted. Also per journey run, per credited detection, and with requests and tokens per trial. | `cost_microusd`, `uncertain_microusd`, `attempted_trials`, `requests`; per worker `input_tokens`, `output_tokens` |
| S9 | Attribution gap | (Seeded trials with at least one finding on the journey that holds the defect − seeded trials credited) ÷ seeded trials assigned. The first count is what journey-level credit would roughly have scored. | `arms.<arm>.attribution_gap` (`seeded_trials`, `with_finding_on_seeded_journey`, `credited_trials`, `rate`) in `analysis.json` (#135). |
| S10 | Reliability | Reliable trials ÷ trials attempted, with journey failures by reason. | `reliable_trials`, `attempted_trials`, `journey_failures`, `infrastructure_trials` |
| S11 | Time | Median and 95th percentile of trial seconds. | `p50_seconds`, `p95_seconds` |
| S12 | Spend against OpenAI's records | For each UTC day of the run: the ledger's requests, input tokens and output tokens against OpenAI's usage export for the study's key and model. They must agree exactly. The ledger's cost must be at least the billed cost. | Ledger totals per UTC day; `started_utc`, `finished_utc` in `run.json` (new); Elad's export (E5) |
| S13 | Publications where there is no defect | Journey runs that hold no seeded defect and have at least one published finding ÷ journey runs that hold no seeded defect (210 assigned per arm: two per seeded trial and three per clean trial). | `arms.<arm>.published_without_defect` (`journeys`, `with_published`, `rate`) in `analysis.json`, beside `unseeded_journeys` (#135). |

Scenario identities are never printed. Only aggregate counts, public defect names and hashes leave the trusted side.

## 5. Exclusions and stop rules

### How a trial is counted

| State | Definition | How it is counted |
|---|---|---|
| Reliable | Every assigned journey completed and was scored. No infrastructure failure. | In every metric. |
| Unreliable, model side | A journey ended because the harness refused the model's output or the model ran out of turns or time: `invalid_report_evidence`, `malformed_provider_response`, a report the offered properties do not allow (for example `assertion_not_offered`), a turn limit, a journey timeout. | In every denominator. The failed journey counts as nothing found. |
| Unreliable, infrastructure | The fixture, executor, sandbox, broker, ledger or host failed, or the provider gave no usable reply (5xx, 429, timeout before a reply). | In every denominator, as nothing found. Reported separately by reason. |
| Voided | The trial belongs to the match group that was in progress when the run's spend cap refused a call (rule R1). Its receipt stays on disk, marked `voided`. | Not scored, and left out of every denominator. Both trials of the group are voided, so the arms stay paired. Reported with their count and their spend, which stays in the ledger total. |
| Not run | The trial never started, because a halt ended the study first. Its receipt says `not_run`. | Left out of every denominator. Listed by arm and scenario. |

- **No replacement.** No trial is replaced or rerun. A started trial is left out of the analysis in one case only: its match group was voided by a spend-cap halt. Every other started trial is counted.
- **Sensitivity analysis.** P1 is also reported over reliable trials only, labelled as such. It never replaces the primary number.
- **Nothing is rerun to improve a number.** The study runs once. If it is ever run again, that is a new study with its own preregistration, and both results are reported. The ceiling leaves no money for a second run.

### Checks during the run

Only these counters are read while the study runs: spend, the reliable flag and failure code of each trial, and the ledger's fault codes. Detection counts are not read until the run has ended. A check "at a repetition boundary" happens after the last trial of each repetition (20 trials).

### Stop rules

| # | Trigger | Action |
|---|---|---|
| R1 | **Spend cap.** The ledger refuses a call because the run cap (`--run-cap-usd`) would be passed. | The runner halts at once. The match group in progress is voided. Every later trial is `not_run`. The command exits with code 2. |
| R2 | **Projected overrun.** At a repetition boundary: the pilot's spend plus (study spend so far ÷ study trials so far × 200) is above the run cap. | Halt before the next repetition. |
| R3 | **Budget or broker fault.** Any one of: a ledger total above the run cap; a settled cost above its hold; a provider request with no hold; a broker budget failure; a worker found able to read the key or reach the network; a provider reply that names another model. | Halt at once. |
| R4 | **Infrastructure failures.** At a repetition boundary: more than 10% of an arm's trials so far are unreliable for an infrastructure reason. | Halt. |
| R5 | **Unreliable trials.** At a repetition boundary from the second on: more than 30% of an arm's trials so far are unreliable for any reason. | Halt. |
| R6 | **Uncertain spend.** At a repetition boundary: uncertain holds are more than 15% of the spend so far. Study 1 had 4%. | Halt. |
| R7 | **Provider outage.** Three trials in a row fail with a provider error. | Halt. |

**How the runner checks R2, R4, R5 and R6** (#134). After every repetition but the last, `run_experiment` hands each arm's committed counts to `src/evaluation/stop_rules.py`. The rules are checked in the order R2, R4, R5, R6, and the first that fires is recorded. A halt there voids nothing, because no match group is in progress. Every later trial is `not_run`. `halted` records the rule, the repetition and the counts that made it fire, and the command exits with code 2. Spend means settled cost plus uncertain holds, as in S8. R2 and R6 read it from the run's ledger account, counting only reservations made since the run started, because an interrupted worker's receipt drops the holds it made. For R2, the pilot's spend is passed with `--pilot-spend-usd`, and 200 is the run's planned trial count. R4 counts a trial as infrastructure when the runner interrupted a worker (trial deadline, raise, cancel, budget breach), the fixture or scorer failed, or a journey failed with a code that is not model side (`src/evaluation/stop_rules.py`, `MODEL_SIDE`). A journey that ran out of time, turns or budget, or whose output the harness refused, is model side: it counts toward R5 only. An unknown code counts as infrastructure. A value exactly at a threshold does not fire.

After a halt the study is over. It is reported as partial: the trials of finished match groups are analysed as planned, voided trials are reported with their count and spend, the rest are `not_run`, and the report says how many full repetitions exist and that the minimum of 10 was not met. The cap is not raised and the run is not continued. The first draft let a paused run continue after an outage. That is withdrawn: it needs a way to resume that does not exist.

There is no stop for good or bad results.

### The pilot and plumbing faults

- A plumbing fault found in the pilot may be fixed. The fix needs a new freeze commit and a new pilot, inside the same cap.
- A plumbing fault found after the first study trial is not fixed mid-run. If it meets R3 or R4 the study halts. Otherwise the run finishes and the fault is reported as a limit.

## 6. Analysis plan

### Comparisons

| # | Comparison | Data | Interval or test |
|---|---|---|---|
| A1 (primary) | P1, `agents-1` against `agents-3` | 90 matched seeded pairs: the same scenario and repetition in both arms | Exact two-sided McNemar test on the discordant pairs, α = 0.05. With b and c the discordant counts and n = 90: difference (b − c) ÷ n, and its 95% interval ± 1.96 × √(b + c − (b − c)² ÷ n) ÷ n. |
| A2 | P1 per arm | 90 seeded trials | Exact (Clopper-Pearson) two-sided 95% interval. |
| A3 | S1, each defect, per arm | 10 trials | Exact two-sided 95% interval. |
| A4 | S1, each defect, between the arms | 10 matched pairs per defect | Exact McNemar per defect, Holm-adjusted over the 9 defects. |
| A5 | S2 and S13 per arm | 10 clean trials; 210 journey runs without a defect | Exact one-sided 95% upper bound. S2 is also given for the two arms together (20 trials). |
| A6 | S4, S5, S6 per arm | All findings | Counts and exact two-sided 95% intervals. S5 also by reason. |
| A7 | Withdrawn with the Codex arm. | | |
| A8 | S8 and S11 per arm | All trials | Mean, median, minimum and maximum. No test. H7 is read from the medians. |
| A9 | S10 per arm | 100 trials | Exact one-sided 95% upper bound on the failure rate. |
| A10 | S9 per arm | 90 seeded trials | Count and exact two-sided 95% interval. |
| A11 | Study 3 beside Study 1, on the same nine defects | Published aggregates: Study 1 had 15 of 27 and 17 of 27 | A table, side by side. No test, and no pooling: the credit basis, plans and path differ. |

**Multiplicity.** A1 is the one primary test. A4 is Holm-adjusted. Everything else is secondary, with unadjusted intervals, and is labelled exploratory.

**Reading the findings.** Every published finding where there is no defect, every wrong publication and every decoy that reproduced is read, described and reported, with the verifier's expected and observed values. No number changes because of that reading.

### Can the smaller study answer the main question?

**Only if the difference between the widths is large. It cannot show that the widths are the same.**

- **What it can detect.** In Study 1, 6 of the 27 pairs on these nine defects were discordant (22%). At that rate this study has about 20 discordant pairs of 90. A 15 to 5 split is then the smallest that reaches p < 0.05. That is a difference of about 11 percentage points.
- **How likely that is.** On these nine defects Study 1 saw a difference of about 7 points (15 against 17 of 27). If that is the true difference, this study has roughly a 30% chance of detecting it. At a true difference of 10 points the chance is about 50%, and at 15 points about 90%. These figures assume 20 discordant pairs, which is itself a guess.
- **"No difference" is out of reach.** The interval of the paired difference has a half-width of about 10 points. The wording rule asks for an interval inside ±10 points, so it could be met only by a difference of almost exactly zero.
- **The expected result** is therefore "not distinguishable at this sample size", with an interval about 20 points wide. That is narrower than Study 1's and it is on attributed credit, but it does not settle the question.
- **What the first draft would have added.** 120 pairs on all twelve defects detected about 8 points. The cut costs roughly 3 points of sensitivity, not the question itself: neither size could confirm a difference as small as the one Study 1 saw.

### What ten repetitions can bound

| Case | What the data can say |
|---|---|
| One defect, one arm, 10 of 10 credited | The true rate is at least 69% (95% interval 69% to 100%). |
| One defect, one arm, 0 of 10 | The true rate is at most 31%. |
| One defect, one arm, 5 of 10 | 19% to 81%. Nearly nothing. |
| One defect, between arms, 10 matched pairs | Unadjusted, p < 0.05 needs at least 6 discordant pairs, all in one direction (or 8 to 1). After Holm over 9 defects, it needs 9 or 10 discordant pairs, all in one direction. |
| P1 for one arm, 90 trials | Half-width of about 10 to 11 percentage points near 50% to 70%. |
| A1, 90 pairs | See above: about 11 points to detect, half-width about 10 points. |
| S2, 0 of 10 clean trials in one arm | The false-positive rate per clean trial is at most 26% (one-sided 95%). With both arms together, 0 of 20: at most 14%. The first draft's 0 of 90 gave 3.3%. |
| S13, 0 of 210 journey runs without a defect | At most 1.4% per journey run. This is the bound to rely on. |
| S10, 0 failures in 100 trials | The failure rate is at most 3.0%. |

### What this study cannot show

- **That width makes no difference.** See above.
- **Recall on the catalog.** Nine of twelve defects are run, and the three left out are the easy ones. P1 is recall on the nine.
- **Anything about the Codex CLI harness.** The arm was cut. The Codex numbers stay the ten runs of 2026-12-04, on one tuned defect.
- **A tight bound on clean-shop false positives.** Ten clean trials per arm bound little. S13 is a different measure: it counts journeys, and two thirds of its journeys are on shops that have a defect elsewhere.
- **Other defects.** The 90 seeded trials are 9 defects, 10 times each. The intervals describe these 9 defects. They are not a sample of defects in general.
- **Small differences.** A per-defect difference short of nearly all-or-nothing is invisible here.
- **Other models, sites or days.** One model snapshot, one loopback shop, one run. The provider samples at its defaults, so another run would differ in detail.
- **Widths 5 and 7.** Not run under this credit basis.
- **Why credit changed since Study 1.** Credit, plans, controls and path all change at once. S9 separates the effect of credit inside this study. The comparison with Study 1 (A11) cannot separate the rest.
- **Bugs outside the property list.** A real defect with no property earns nothing, by design.
- **OpenAI's invoice.** Costs are at the rate card, which overstates. S12 compares tokens with OpenAI's export. It is not an invoice.

## 7. Budget

**The ceiling.** On 2026-12-05 Elad set a ceiling of $15 for all further model spend, across every remaining paid run. It is a ceiling, not an approval. All figures here are at the rate card.

### What the earlier runs cost

| Source | Recorded | Per run |
|---|---|---|
| Study 1, `agents-1` ([results/model-eval-hidden.json](results/model-eval-hidden.json)) | $2.753724 settled + $0.042240 uncertain over 63 trials | $0.04438 per trial |
| Study 1, `agents-3` | $2.734829 settled + $0.211200 uncertain over 63 trials | $0.04676 per trial |
| Study 1 pilot | $0.259 over 6 trials | $0.0432 per trial |
| Study 1, both arms | 3,539 requests over 126 trials | 28.1 requests per trial |

Study 2's per-trial costs ($0.067 at width 5 and $0.103 at width 7) are not used: this study has no wide arm. The Codex receipts are not used: there is no Codex arm.

### The arithmetic

| Step | Arithmetic | Result |
|---|---|---|
| Base, per trial | The mean of the two arms: ($0.04438 + $0.04676) ÷ 2 | $0.04557 |
| Allowance for the new prompt | The report tool now lists properties and operands, and the plans are new. Assume 300 more input tokens per request: 28.1 × 300 = 8,430 tokens = $0.0084 per trial, 18% of the base. Rounded up to 20%. | × 1.20 |
| Expected, per trial | $0.04557 × 1.20 | $0.0547 |
| Expected, per scenario | 2 arms × 10 repetitions × $0.0547 | $1.09 |
| Expected, study | 200 trials × $0.0547 | $10.94 |
| Expected, pilot | 6 trials × $0.0547 | $0.33 |
| **Expected, in all** | $10.94 + $0.33 | **$11.27** |
| Margin | 25% over the expected spend: $11.27 × 1.25 | $14.09 |
| **Proposed run cap** | Rounded up to the next half dollar. It is 29% above the expected spend. One cap for the whole study: `--run-cap-usd 14.50`. | **$14.50** |
| Left under the ceiling | $15.00 − $14.50, for any other paid run. The demo's three Cart checks cost $0.041 on 2026-12-04. | $0.50 |
| **Proposed per-trial cap** | The trial budget of Studies 1 and 2, unchanged: $0.60 per trial, $0.20 per specialist. It is 11 times the expected trial and did not bind before. | **$0.60** |

The 300-token allowance is an assumption, not a measurement. The pilot measures it.

### Pilot and the go rule

1. **Pilot.** One repetition of the public three-scenario manifest (two clean scenarios and `cart.total_ignores_quantity`) in both arms: 6 trials. It is its own invocation of the runner, on the study's ledger and with the same `--run-cap-usd 14.50`, so one run cap covers the pilot and the study together, as in Studies 1 and 2. Only its cost and any plumbing fault are recorded. Its results are not evidence.
2. **Go rule.** Let *c* be the pilot's mean cost per trial, uncertain holds included. The study starts as planned only if 1.10 × *c* × 200 + the pilot's spend ≤ $14.50. That holds up to *c* = $0.064 (226 × *c* ≤ $14.50), which is 17% above the expected trial.
3. **If the rule fails, scenarios are cut, never repetitions.** Seeded scenarios leave in this fixed order until the rule holds for the trials that remain: first `search.no_results_message_missing`, then `cart.not_persisted`, then `cart.total_ignores_quantity`. These are the three kept defects that every earlier arm found every time. The third cut withdraws H10.
4. **The floor.** If the rule still fails with 6 seeded scenarios and the clean one (140 trials, *c* above $0.090), the study does not start. The cap cannot be raised: it is set by the ceiling.

### Summary

**There is one cap that stops spending: the run cap.** `scripts/run_model_eval.py` takes one `--run-cap-usd` per run, and the runner PR lowers its highest value to $15. This study has one arm group, so it has one ledger and one run cap, shared by its two invocations (the pilot and the study). Every paid run after 2026-12-05, this one included, must have run caps that sum to $15.00 or less.

| | Trials | Expected | Per-trial cap | Run cap |
|---|---|---|---|---|
| Study 3, `agents-1` and `agents-3` | 200 + 6 pilot | $11.27 | $0.60 | $14.50 |
| Left for any other paid run | | | | $0.50 |
| **All further spend** | | | | **$15.00** |
| First draft, for comparison | 560 + 9 pilot | $31.37 | | $40.00 |

**The run cap is at the ledger's prices, on purpose.** The ledger reserves and settles every request at the rate card, so a cap can only be enforced in those dollars. The rate card is above the bill:

- **OpenAI's export for 2026-12-04** ([USAGE_RECONCILIATION.md](USAGE_RECONCILIATION.md)): the ledger said $0.1915 and OpenAI billed $0.0612, about a third. The bill works out to $0.75 and $4.50 per million input and output tokens, with cached input at $0.075, and 73% of that day's input was cached.
- **What that means here.** If this study's requests are cached at a similar rate, the bill for the expected $11.27 would be near $3.60. That is not a forecast: that day was mostly Codex runs, and the share of cached input in this study is unknown. With no caching at all, the bill would be about three quarters of the ledger's figure.
- **The ceiling is applied to the ledger's figure,** which is the stricter reading. Nothing here plans to spend the difference.

**Spend before this study,** at the rate card:

- $17.56 under the $25 Elad approved on 2026-12-03 for the model studies and the demo checks, with one more $0.04 hold still uncertain.
- $0.18 under a separate approval of 2026-12-04 for the Codex CLI runs: $1 per run and $3 in total.

Neither approval covers this study. Since 2026-12-05 the $15 ceiling applies to all new spend, whatever the earlier approvals left unspent.

### Approval

No paid call for this study happens until Elad names all four values: provider, model, the per-trial cap and the run cap. The proposed values are in the summary above. The $15 ceiling is not that approval.

| Arms | Provider | Model | Per-trial cap | Run cap | Named by Elad on |
|---|---|---|---|---|---|
| `agents-1` and `agents-3` | OpenAI | `gpt-5.4-mini` | $0.60 | $14.50, pilot and study together | 2026-12-06, in his words: "do the paid study with the api key i gave you", after "continue to work, everything you need is approved". He approved the paid study as preregistered; he did not type the four values himself. |

## 8. Threats to validity

### Carried over from Studies 1 and 2

| # | Threat in the earlier studies | Addressed by | What remains |
|---|---|---|---|
| T1 | **Journey-level credit.** Any failing oracle in the journey credited the finding, so a vague or wrong claim could score. | **E1, E2 and the runner PR.** Merged: the 12 properties (#122), the decoys (#130), the harness committing one property per finding (#129) and `replay_assertion` credit in the evaluation runner (#132). The same on the isolated path is delivered by #133, open (gap G19). | A defect with no property will earn nothing. Carts too long for the observation limit will not be credited. |
| T2 | **A tuned plan.** The Cart plan was tuned on `cart.total_ignores_quantity`. | **E3** (plans rewritten by an agent that sees only `docs/SHOP_SPEC.md` and the control list). | The spec itself was written with knowledge of the defect catalog. H10 tests the tuned defect. |
| T3 | **Leading control names**, such as `search_mug_capitals` and `set_mug_quantity_negative`. | **E3** (neutral control names). | The controls are still hand-written, and a fixed vocabulary encodes test design. Not addressed. |
| T4 | **Small sample.** Three repetitions against a minimum of ten. | **E6**, this study, once it is approved and run: ten repetitions, on 9 of the 12 defects and the clean shop. | Ten bounds little per defect (section 6). Three defects get no new trials. |
| T5 | **Not the isolated path.** The worker read the key itself and its egress was not restricted. | **E4** (the evaluation worker on the brokered, isolated path on the Linux host), with every journey's properties offered on that path by #133, open (gap G19). | The container's own egress is not restricted. Only the sandbox inside it has no network. |
| T6 | **Spend not reconciled.** Costs were metered by our rate card only. | **E5** (ledgers compared with OpenAI's usage export). | The export is per UTC day and model, not per request, so a matching day could hide two errors that cancel. The key must be used for nothing else on the days of the run. |
| T7 | **Codex CLI not in the numbers.** | **Not addressed by this study.** The Codex arm was cut to fit the ceiling. | The Codex evidence stays the ten live runs of 2026-12-04: one tuned Cart defect and its clean twin, not the manifest. |
| T8 | **A subjective claim audit.** The coding agent read cited pages and judged them. | **E1, E2 and the runner PR**, merged: with `replay_assertion` the verifier decides attribution. On the isolated path it is delivered by #133, open (gap G19). | The reading in section 6 is description only. |
| T9 | **Arms not matched in time.** Study 2 compared its arms with a run three hours older. | **E6**: both arms of a scenario run back to back, as the runner already does for widths 1 and 3. | The comparison with Study 1 (A11) is still unmatched. |
| T10 | **One model, one shop, default sampling.** | Not addressed. | Stays a limit. |

### New in this study

| # | Threat | Check |
|---|---|---|
| N1 | **The property list is a hint list.** It mirrors the defect catalog, so it tells the model what to look at. | Decoys measure blind picking (S4, H4). H9 predicts the hint effect. Credit still needs the model's own steps to reach the failing state. |
| N2 | **Probes can be wrong.** The review of #122 found claims that reproduced on a clean shop. | S2, S13 and the decoy count would show it. Each case is read and reported, and stays counted. |
| N3 | **The model has seen this shop.** Studies 1 and 2 ran the same scenarios with the same model. | Requests use `store: false` and the model keeps no memory between calls. The plans and property names are new. |
| N4 | **The cost estimate rests on an assumption**: 300 more tokens per request. | The pilot and the go rule (section 7). |
| N5 | Withdrawn with the Codex arm. | |
| N6 | **The nine defects were chosen with the earlier results in hand.** The rule is stated in section 2, but it uses Studies 1 and 2. It removes easy defects, which lowers recall and concentrates the pairs where the arms might differ. | P1 is labelled as recall on the nine, never on the catalog. A11 compares with Study 1 on the same nine. |
| N7 | **One clean entry.** Ten clean trials per arm bound the clean false-positive rate at 26%. | S13, with 210 journey runs per arm. |
| N8 | **A halt wastes most of the ceiling.** There is no money for a second run. | The margin, the pilot, the go rule and R2. A partial study is reported as partial. |

## 9. Dependencies

### What must be merged before the study may start

| Task | What it delivers | PR | State on 2026-12-05 | Needed for |
|---|---|---|---|---|
| E1 | A property for every seeded defect in Login, Search and Cart. Decoy properties with ids that score nothing. | [#122](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/122) for the 12 properties, [#130](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/130) for the 5 decoys | Both merged. `main` is at `92069e9`. | P1, S1 to S6, S9, S13. Done. |
| E2 | The harness offers each journey's properties in its report tool, in name order, and commits one per finding. | [#129](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/129) | Merged. Since #132 the runner turns it on with `--credit-basis replay_assertion`. | P1 and every credit-based metric. Done on the default path. |
| E3 | `docs/SHOP_SPEC.md`, blind plans written from it, neutral control names, and the hash test. | [#126](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/126), landed with #127 | Merged. No model has run the new plans. | The plan and control pins. Start blocker. |
| E4 | The evaluation worker on the brokered, isolated path on the Linux host (`--isolated`). The worker never reads the key. | [#128](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/128) | Merged | The path. Start blocker. |
| E5 | Reconciliation of the ledgers with OpenAI's usage export, per UTC day and model. | [#127](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/127) | Merged. 2026-12-04 matches exactly. | S12. Not a start blocker: it needs the run's own export, so it follows the run. It must be done before spend is reported. |
| E6, the runner PR | `--credit-basis replay_assertion` in `scripts/run_model_eval.py`. A halt at the run's spend cap that voids the match group in progress and exits with code 2 (rule R1). The highest `--run-cap-usd` lowered from $20 to $15. | [#132](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/132) | Merged at `5450126`. | P1 and every credit-based metric; R1; the ceiling. Done on the default path. |
| E6, the isolated broker | Every journey's properties on the isolated path. The broker offers `property_offers(journey)` on `replay_assertion` and checks each report with the in-process harness's codes. The `isolated_replay_assertion_unsupported` refusal is gone. | [#133](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/133) | Delivered by #133, open and not merged. Its bubblewrap tests passed on the Linux host (offline). CI skips them. | The study's two fixed choices together: `replay_assertion` credit on the isolated path. Check D2 cannot pass without it. Start blocker. |
| E6, the run rules | The checks at a repetition boundary (R2, R4, R5, R6, gap G12). The pins and UTC times in `run.json` (gap G14). The scorer's precision counts in `analysis.json` (gap G15). | [#134](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/134) | Open, not merged | D2, D8, S3, S12. Start blocker. |
| E6, receipts and planted cases | Per finding, in `JourneyRecord` and `claims.json`: the property, whether it is a decoy (trusted side only), the verdict, the verifier's reason and whether it is credited. Each row also names its trial, worker slot and journey run. `analysis.json` gains S9 (`attribution_gap`) and S13 (`published_without_defect`) per arm. `--plant-cases` (dry run on `replay_assertion` only) plants check D4's cases; `finding_tallies` counts them, with S3 over unique publications on seeded scenarios. Gaps G5 and G13. | [#135](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/135) | Open, not merged. | S3, S4, S5, S6, S9, S13; D4, D9, D11. Start blocker. |
| E6, the rest | The 10-scenario manifest. | None yet | Not started | Section 2. Start blocker. |

The gap list in [STUDY_3_DRY_RUN.md](STUDY_3_DRY_RUN.md) names each missing piece.

### What the dry run must show first

The real dry run is on the freeze commit, on the Linux host, with the provider mocked and no network. It runs the full grid: 200 trials. It costs nothing. It must show all of this:

| # | Check | Passes when |
|---|---|---|
| D1 | The grid | 100 trials per arm, with 10 per scenario in every cell of section 2. |
| D2 | The pins | `run.json` records `credit_basis: "replay_assertion"`, `isolated: true`, the commit, the hashes of the manifest, plans, controls and properties, the image digest, and the UTC start and end. The isolated broker's property offers (gap G19) are delivered by #133, open, which lifts the refusal of `--isolated` with `replay_assertion`. The commit, the hashes of the plans, controls and properties, the image digest and the UTC start and end are recorded by #134, open (gap G14). |
| D3 | Attribution | The mock commits one fixed Cart property. It is credited on that property's defect only. Under journey-level credit the same claim is credited with all five Cart defects. One mocked repetition on the default path at `5450126` already shows the first ([STUDY_3_DRY_RUN.md](STUDY_3_DRY_RUN.md)). The check asks for it on the isolated path and the full grid. |
| D4 | Every counter can count | Planted cases give a count above zero for each of: a credited finding, a decoy claim, an `inconclusive` finding with its reason, a `not_reproduced` finding, an `invalid` finding. Counters that a correct system keeps at zero (a clean false positive, a publication where there is no defect, a wrong publication, a decoy that reproduced) are shown to count in a unit test on synthetic records. Delivered by #135, open: `--plant-cases` plants the five cases and `finding_tallies` counts them from `claims.json`. A zero-cost 3-scenario run on macOS counts each above zero; the full grid on the host is still to do. |
| D5 | Where there is no defect | No finding is published on any clean trial or on any journey run that holds no seeded defect. |
| D6 | The path | The worker process holds no key and has no network. Every mock provider request came through the broker, with a hold made first. |
| D7 | The budget | The ledger total equals the sum of the receipts, voided trials included. No worker receipt is `budget_exceeded`. A planted tiny cap makes the runner halt before another request is sent (R1): the match group in progress is marked `voided` and not scored, every later trial is `not_run`, and the command exits with code 2. Before #132 the runner carried on and recorded them as failed trials ([STUDY_3_DRY_RUN.md](STUDY_3_DRY_RUN.md), gap G17, now closed). |
| D8 | The stop rules | Planted failures trigger R2, R4, R5 and R6 at a repetition boundary. In #134, open, each is planted in the runner's unit tests, and R2 also through the dry-run command (`--pilot-spend-usd`). The dry run on the host must still show it. |
| D9 | Reliability | No infrastructure failure in 200 trials, and no journey failure that comes from the mock. Before #133 the mock failed 10 of 100 trials per arm (gap G13). #133 fixed the default script; #135 shows the planted script fails no journey on the clean, a Cart and the `search.drops_last_result` shops. |
| D10 | Withdrawn with the Codex arm. | |
| D11 | The receipts | Every field named in section 4 is present. |
| D12 | The clock | The dry run's wall time is recorded, to plan the paid run. Study 1's run of 126 trials started at 09:50 and ended at 10:46 EST ([MODEL_EVALUATION.md](MODEL_EVALUATION.md#results)), 56 minutes. At that pace 200 trials take about an hour and a half. That is an estimate for planning, not a limit. |

If any check fails, the study does not start.

## Results

**The study halted on stop rule R5 after repetition 2 of 10. It is a partial study.** The minimum of 10 repetitions was not met, so every number below is descriptive. None of the preregistered tests can be read as a result. The study is not rerun or continued (section 5). Run on 2026-12-06, 04:11:52 to 04:28:22 UTC, on the Linux host image pinned above, at freeze commit `3b6f751` (`git_dirty: false`), with OpenAI `gpt-5.4-mini-2026-03-17`.

Receipts: [results/2026-12-06-study3-halted.json](results/2026-12-06-study3-halted.json) (the study's `analysis.json`) and [results/2026-12-06-study3-pilot.json](results/2026-12-06-study3-pilot.json) (the pilot's). The trial receipts, `claims.json` and the ledger stay outside the repository. Neither file names a scenario: it was checked against the manifest's identifiers.

### Deviations from this file

| # | What the file says | What happened | Effect |
|---|---|---|---|
| X1 | The run commands put the key at `/home/qa/key` in the container. | The first pilot attempt stopped at `cannot create /home/qa/key: Permission denied`: `/home/qa` is a root-owned tmpfs in the image. It made no provider call. The key was written to `/tmp/key` in the container instead. The sandbox mounts a fresh `/tmp` for the worker, so the worker cannot see it. | None on the results. The command differs from the frozen one by that path only. |
| X2 | 200 trials, 10 per seeded defect. | The go rule failed at 200 trials (below), so `search.no_results_message_missing` was cut, as section 7 orders. The study manifest became 8 seeded scenarios and `clean-cart-1` (sha256 `bb4b4cd8e70f415caa8f09ddfd0acd955f1702ccfff5eb4e872381892e97f45b`): 180 trials, 18 per repetition. | As planned by the cut rule. |

### Pilot and the go rule

The pilot (6 trials) cost $0.421828: $0.379588 settled and $0.042240 uncertain. Three of 6 trials were reliable; the failures were `invalid_report` (2), `invalid_report_evidence` (1) and `malformed_provider_response` (1). No plumbing fault was found: all four codes are model side. So *c* = $0.0703 per trial.

- At 200 trials: 1.10 × 0.0703 × 200 + 0.4218 = $15.89. Above $14.50: the rule fails.
- With the first cut, 180 trials: 1.10 × 0.0703 × 180 + 0.4218 = $14.34. The rule holds, and the study started.

### The halt

After repetition 2, `agents-1` had 7 unreliable trials of 18 (38.9%), above the 30% of R5, and the runner halted (exit code 2). `agents-3` had 6 of 18 (33.3%), also above it; the rule records the first arm that fires. No trial was voided. 36 trials ran, 18 per arm; 144 were `not_run`. No trial failed for an infrastructure reason, so R4 did not fire, and uncertain spend was 3.4% of the total, so R6 did not.

Every unreliable trial failed on the model side:

| Journey failure | `agents-1` | `agents-3` |
|---|---|---|
| `invalid_report` | 3 | 5 |
| `invalid_report_evidence` | 2 | 1 |
| `malformed_provider_response` | 2 | 0 |
| `assertion_operand_not_taken` | 1 | 0 |

`invalid_report` is raised when the model's final report does not parse against the report contract (`src/harnesses/agent.py`, `parse_report`). The trial receipts keep no model output, so which field failed is not known. A likely cause, unconfirmed: values the tool schema allows but the contract refuses, such as an evidence index below 1 or a quantity outside 1 to 99. Studies 1 and 2 did not use the assertion report, so this failure is new in Study 3.

### Spend

| | Settled | Uncertain | Total |
|---|---|---|---|
| Pilot | $0.379588 | $0.042240 | $0.421828 |
| Study, `agents-1` | $1.166461 | $0.084480 | $1.250941 |
| Study, `agents-3` | $1.214779 | $0 | $1.214779 |
| **Study 3 in all** | **$2.760828** | **$0.126720** | **$2.887548** |

These are the ledger's rate-card prices. The study's ledger total equals the sum of its receipts ($2.465720, `ledger.matches_receipts: true`). Requests: 549 and 566. S12, the comparison with OpenAI's usage export, waits on Elad's export and is not done. Of the $14.50 run cap, $11.61 was not spent.

### What the two repetitions show

All of this is descriptive. Intervals are exact and two-sided at 95%.

| Measure | `agents-1` | `agents-3` |
|---|---|---|
| P1, attributed recall | 7 of 16 (0.20 to 0.70) | 8 of 16 (0.25 to 0.75) |
| S2, clean trials with a published finding | 0 of 2 | 0 of 2 |
| S3, wrong publications | 0 of 7 | 0 of 8 |
| S4, decoy claims | 2 of 21 findings; 0 reproduced | 1 of 23; 0 reproduced |
| S5, inconclusive | 5 of 21: `subject_not_found` 2, `ambiguous_state` 2, `subject_mismatch` 1 | 7 of 23: `subject_not_found` 4, `ambiguous_state` 2, `subject_mismatch` 1 |
| S6, not reproduced | 9 of 21 | 8 of 23 |
| S7, journey runs with a finding: seeded / unseeded | 13 of 16 / 8 of 30 | 14 of 16 / 9 of 32 |
| S8, cost per trial, uncertain included | $0.0695 | $0.0675 |
| S9, attribution gap | (13 − 7) of 16 = 0.375 | (14 − 8) of 16 = 0.375 |
| S10, reliable trials | 11 of 18 | 12 of 18 |
| S11, median / 95th percentile seconds | 38.5 / 53.6 | 16.3 / 34.8 |
| S13, publications where there is no defect | 0 of 38 journey runs (one-sided upper bound 0.076) | 0 of 38 (0.076) |

**A1, paired.** On the 16 matched seeded pairs: both found 6, neither 7, only `agents-1` 1, only `agents-3` 2. Exact McNemar p = 1.0. The paired difference is −6.25 points, 95% interval −27.2 to +14.7. Not distinguishable at this sample size.

**S1, per defect** (credited of 2 trials, `agents-1` / `agents-3`): `cart.remove_wrong_item` 2 / 2, `login.wrong_password_accepted` 2 / 2, `search.drops_last_result` 2 / 1, `login.logout_keeps_session` 1 / 2, `cart.total_ignores_quantity` 0 / 1, `cart.discount_applied_twice` 0 / 0, `cart.not_persisted` 0 / 0, `search.case_sensitive` 0 / 0.

### The hypotheses

None is tested: the study stopped at 2 of 10 repetitions. What the partial data say, for the record:

| # | Reading |
|---|---|
| H1 | Not distinguishable at this sample size (A1 above). |
| H2 | The gap is 0.375 in both arms, above the 5% that would count against it. Some of it may come from journeys that ended on `invalid_report` after a finding. |
| H3 | No publication on a clean trial (0 of 2 per arm) or on a journey without a defect (0 of 38 per arm). |
| H4 | Decoys were 9.5% and 4.3% of findings, under 10%, and none reproduced. |
| H7 | The `agents-3` median (16.3 s) is below `agents-1` (38.5 s). |
| H8 | Fails in both arms: 38.9% and 33.3% unreliable, against at most 15%. This is what halted the study. |
| H9, H10 | Cannot be read from 2 trials per defect. |

### What follows

- **Elad's decision.** A rerun is a new study with its own preregistration and its own approval. About $12 of the $15 ceiling is left. The failure to fix first is `invalid_report`: the report tool's schema could carry the contract's bounds, so the model cannot send values the contract refuses. That fix needs its own failing test first.
- **S12** waits on OpenAI's usage export for 2026-12-06.
