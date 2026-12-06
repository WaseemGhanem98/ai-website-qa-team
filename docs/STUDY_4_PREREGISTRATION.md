# Study 4 preregistration: Study 3 again, with report bounds the model cannot break

**Frozen on 2026-12-06** by the commit that fills the pins of section 3 and the approval of section 6; no paid call was made before it. The draft status below is kept as written.

**Status on 2026-12-06: draft, not frozen, not approved. No paid call has been made for this study.**

Study 3 halted on stop rule R5 after 2 of 10 repetitions ([STUDY_3_PREREGISTRATION.md](STUDY_3_PREREGISTRATION.md#results)). Of its 36 trials, 13 were unreliable, all on the model side, and 8 of them ended on `invalid_report`. Study 3 is not rerun or continued: its own rules forbid it. This file is a new study with its own preregistration, as Study 3's section 5 requires. Both results are reported.

**How it gets frozen.** As in Study 3: one commit fills the pins of section 3 and the approval of section 6 and changes nothing else. After the first paid call, nothing above the Results heading changes.

**What is the same as Study 3.** Everything not stated here is as in Study 3's sections 1 and 3 to 5: the arms (`agents-1`, `agents-3`), the model, the blind plans, the controls, the property offers with decoys, `replay_assertion` credit, the isolated path on the Linux host, the rate card, the per-trial limits, the metrics, the trial states and the stop rules R1 to R7 with their thresholds. Hypotheses and metrics keep Study 3's numbers.

## 1. What changed, and why

### The change to the harness

`invalid_report` is raised when `parse_report` (`src/harnesses/agent.py`) refuses the model's final report. The report tools' JSON schemas had no bounds, so the model could send values the tool schema allows but the report contract refuses:

| Field | The contract | The schema in Study 3 | The schema now |
|---|---|---|---|
| `evidence_action`, both report tools | integer ≥ 1 | any integer | `minimum: 1` |
| `quantity` | integer 1 to 99 | any integer | `minimum: 1`, `maximum: 99` |
| `item` | 1 to 60 characters, no control characters | any string | a `pattern` with the same rule |

OpenAI's strict mode has no `minLength` or `maxLength`, so the item's length rule is a pattern. `tests/harnesses/test_report_schema.py` holds the schema and the contract to the same answer on each edge value, and checks that every tool uses only the keywords strict mode supports. The tests failed before the change (14 failures) and pass after it. 11 of 11 mutants of the bounds were killed.

**What is not known.** Study 3's receipts keep no model output, so whether these values caused its `invalid_report` failures is a likely explanation, not a confirmed one. A report can also fail the contract in ways the schema still allows (for example `item` with an operand the property does not take, which is `assertion_operand_not_taken`, a separate code). The pilot's reliability gate (section 5) checks the change before most of the money is spent. Whether OpenAI accepts the new keywords is also untested: OpenAI's guide lists `minimum`, `maximum` and `pattern` as supported, but that is shown only by a paid request. A refused schema fails the pilot's first request, at the cost of that request.

### Hypotheses

Study 3's H1 to H10 carry over with these changes:

| # | Change |
|---|---|
| H8 | Unchanged: at most 15% unreliable trials in each arm. The fix is meant to make it hold. |
| H10 | Withdrawn: `cart.total_ignores_quantity` is not in this study (section 2). |
| H11 (new) | The report bounds remove `invalid_report`: 0 trials in either arm end on it. Counts against it: 1 or more. |

## 2. The grid

The budget fits fewer trials than Study 3 (section 6), so seeded scenarios are cut, never repetitions. The cut continues Study 3's preregistered order from where Study 3 stopped: `search.no_results_message_missing` (cut in Study 3), then `cart.not_persisted`, then `cart.total_ignores_quantity`. These are the defects every arm of Studies 1 and 2 found every time.

| Scenario | Journey | `agents-1` | `agents-3` |
|---|---|---|---|
| `login.wrong_password_accepted` | Login | 10 | 10 |
| `login.logout_keeps_session` | Login | 10 | 10 |
| `search.case_sensitive` | Search | 10 | 10 |
| `search.drops_last_result` | Search | 10 | 10 |
| `cart.remove_wrong_item` | Cart | 10 | 10 |
| `cart.discount_applied_twice` | Cart | 10 | 10 |
| Clean (`clean-cart-1`) | all | 10 | 10 |
| **Seeded trials** | | **60** | **60** |
| **All trials** | | **70** | **70** |

140 trials, 60 matched seeded pairs, and 2 × 60 + 3 × 10 = 150 journey runs per arm that hold no seeded defect. The manifest is a new file outside the repository, cut from Study 3's study manifest. Its sha256 is pinned at the freeze.

**If the go rule fails** (section 6), seeded scenarios leave in this fixed order until it holds: `login.wrong_password_accepted`, then `cart.remove_wrong_item`. They are the two that Study 3 credited in all of its trials in both arms. The floor is 4 seeded and the clean scenario, 100 trials. Below it the study does not start.

**What this does to the numbers.** Recall here is recall on six defects, never on the catalog, and never pooled with Study 3. The cut leaves the defects that are harder to find. The second cut order uses Study 3's results, which is a threat to validity (section 7).

## 3. Pins (values filled by the freeze commit)

| Pin | Value |
|---|---|
| Commit the study runs at | `9ec26c74c512ff0ebfbbbbc432f73ed382074f4d`, `main` after #141. The run is from a fresh clone at the freeze commit, whose only change from `9ec26c7` is this file and the development log; `run.json` records it as `pins.git_commit`, with `pins.git_dirty`. |
| Study manifest sha256 (7 scenarios) | `5d823c5ba067ceff9699943e6574c478aefd2f7cbcd58c30b32f2416ab9bc022`: `~/qa-private/study4-manifest.json`, Study 3's study manifest without `cart.not_persisted` and `cart.total_ignores_quantity`. |
| Pilot manifest sha256 | `b5856a126db88af3868e9b2af9d19ce033d20a9ac5ce0303097e6f3a6354f111`, Study 3's |
| Blind plans, controls, properties, assertions, oracles | All equal Study 3's pins: plans `c18ba7ea6940691f5184790c12294caa6670d7e754da73f0caa8f7641d832831`, controls `b02ba29880202254d04b85765b8a8e2e88834291771f7017c2de9acf56932299`, properties `bce76c78137db1972aa8eb04631f26aa68355b088812a4f5983a7c7288308296`, assertions `d8885ae8edbd2ae39e7e646dc832b1eb2bf6339bfdccb018edbdab550d0dc809`, oracles `918faadb72d725d79279b3b4bfd97ea7d2f40edafe2ad52f4bf11efd350c1c9e`, as recorded by the dry run at `9ec26c7`. |
| Linux host image digest | `sha256:7e088e5c6af44ca24d3dbb956d490f57314702676464f6d24c3694154919e2f9` (`qa-codex-host:0.153.0`), Study 3's. |
| Seed | `20261207` |
| Exact run commands | From a fresh clone of the freeze commit at `$CLONE`, run from the main checkout so `var/openai-api-key` is the key file. The key reaches the container on stdin and is written to `/tmp/key` (owner-only); the detector sandbox mounts its own `/tmp`. Pilot: `docker run --rm -i --security-opt seccomp=unconfined --security-opt systempaths=unconfined --init --cpus 4 --memory 4g --pids-limit 2048 --read-only --tmpfs /tmp:rw,exec,size=1g --tmpfs /home/qa:rw,size=64m -v "$CLONE:/work:ro" -v "$HOME/qa-private/model-eval/pilot-manifest.json:/manifest/pilot.json:ro" -v "$HOME/qa-private/study4-manifest.json:/manifest/study.json:ro" -v "$HOME/qa-private/study4:/out" qa-codex-host:0.153.0 sh -c 'umask 077 && cat > /tmp/key && exec python -m scripts.run_model_eval /manifest/pilot.json /out/pilot --repetitions 1 --isolated --credit-basis replay_assertion --widths 1,3 --seed 20261207 --key-file /tmp/key --ledger /out/ledger.sqlite3 --run-cap-usd 11.50 --image-digest sha256:7e088e5c6af44ca24d3dbb956d490f57314702676464f6d24c3694154919e2f9' < var/openai-api-key`. Study, with `$PILOT_USD` the pilot's spend from its `analysis.json` `ledger`: `docker run --rm -i --security-opt seccomp=unconfined --security-opt systempaths=unconfined --init --cpus 4 --memory 4g --pids-limit 2048 --read-only --tmpfs /tmp:rw,exec,size=1g --tmpfs /home/qa:rw,size=64m -v "$CLONE:/work:ro" -v "$HOME/qa-private/model-eval/pilot-manifest.json:/manifest/pilot.json:ro" -v "$HOME/qa-private/study4-manifest.json:/manifest/study.json:ro" -v "$HOME/qa-private/study4:/out" qa-codex-host:0.153.0 sh -c 'umask 077 && cat > /tmp/key && exec python -m scripts.run_model_eval /manifest/study.json /out/study --repetitions 10 --pilot-spend-usd $PILOT_USD --isolated --credit-basis replay_assertion --widths 1,3 --seed 20261207 --key-file /tmp/key --ledger /out/ledger.sqlite3 --run-cap-usd 11.50 --image-digest sha256:7e088e5c6af44ca24d3dbb956d490f57314702676464f6d24c3694154919e2f9' < var/openai-api-key`. |

## 4. Analysis

As in Study 3's section 6, on 60 matched seeded pairs instead of 90. A11 becomes: Study 4 beside Study 3's partial data and Study 1, on the same six defects, in a table with no test and no pooling.

**What 60 pairs can show.** At Study 3's discordance (3 of 16 pairs), the 95% interval of the paired difference is about ±11 points around the observed difference (1.96 × √11.25 ÷ 60). "No difference" needs the whole interval inside ±10, so it is unlikely. The expected result for H1 is "not distinguishable at this sample size". The study's value is ten repetitions with reliable trials, attributed credit, and a tighter bound on false publications (S13 over 150 journey runs per arm).

## 5. The pilot and its two gates

The pilot is Study 3's: the public three-scenario manifest, one repetition, both arms, 6 trials, on the study's ledger and under the same run cap. Its results are not evidence.

1. **Reliability gate (new).** If any pilot trial ends on `invalid_report`, or 2 or more of the 6 are unreliable for any reason, the study does not start. The fix did not work, and the money is kept.
2. **Go rule.** Let *c* be the pilot's mean cost per trial, uncertain holds included. The study starts only if 1.10 × *c* × 140 + the pilot's spend ≤ the run cap. Otherwise scenarios are cut as in section 2.

## 6. Budget

### Spend since the ceiling

Elad set a ceiling of $15 for all model spend after 2026-12-05 ("max 15$ all around"). At the rate card:

| Run | Spend |
|---|---|
| Smoke checks of the new key, 2026-12-05 | $0.069 |
| Study 3, pilot and study, 2026-12-06 | $2.887548 |
| One live Swarm, 2026-12-06 | $0.045141 |
| **Spent** | **about $3.00** |
| **Left under the ceiling** | **about $12.00** |

### The arithmetic

| Step | Arithmetic | Result |
|---|---|---|
| Cost per trial in Study 3 | $2.465720 ÷ 36, uncertain included | $0.0685 |
| Allowance for reliable trials | Failed journeys end early, so a reliable trial may cost more. Assume +10%. | $0.075 |
| Expected study | 140 × $0.075 | $10.50 |
| Pilot | Study 3's pilot | $0.42 |
| Go rule at the expected cost | 1.10 × 0.075 × 140 + 0.42 | $11.97, above the cap below |
| Go rule at Study 3's cost | 1.10 × 0.0685 × 140 + 0.42 | $10.97 |

So the planned grid fits only if a trial costs about what it cost in Study 3. If the pilot shows more, the go rule cuts to 120 or 100 trials (section 2).

| | Trials | Per-trial cap | Run cap |
|---|---|---|---|
| Study 4, pilot and study | 140 + 6 pilot | $0.60 | **$11.50** |
| Left for anything else | | | about $0.50 |

### Approval

No paid call for this study happens until Elad names all four values: provider, model, the per-trial cap and the run cap. The ceiling is not that approval. The proposed values are above.

| Arms | Provider | Model | Per-trial cap | Run cap | Named by Elad on |
|---|---|---|---|---|---|
| `agents-1` and `agents-3` | OpenAI | `gpt-5.4-mini` | $0.60 | $11.50, pilot and study together | 2026-12-06, in his words: "Yes, approve", answering "Approve Study 4 at OpenAI gpt-5.4-mini, $0.60 per trial, $11.50 run cap?" |

### S12

OpenAI's usage export for each UTC day of the run is compared with the ledger, as in Study 3. Study 3's own comparison still waits on the export for 2026-12-06.

## 7. Threats to validity

Study 3's threats carry over. New here:

| # | Threat | What is done |
|---|---|---|
| N7 | **The fix was chosen after seeing Study 3 fail.** Its effect is measured only by this study's reliability, against Study 3's two repetitions. | H11 and H8 are stated before the run. Study 3's 13 unreliable trials of 36 are the comparison, labelled as two repetitions. |
| N8 | **The second cut order uses Study 3's results.** It removes the two defects Study 3 always credited. | It applies only if the go rule fails. Recall is labelled as recall on the defects that ran. |
| N9 | **The cause of `invalid_report` is not confirmed.** | The reliability gate stops the study after 6 trials if the failure is still there. |
| N10 | **The receipts keep no model output.** A failure that remains still cannot be explained from them. | Not fixed here. Recording the field a refused report broke, as a fixed code, would need its own change and test. |

## 8. What must happen before the freeze

- The report bounds of section 1 are merged to `main`.
- The zero-cost dry run of Study 3's section 9 passes again on the Linux host at the freeze commit, with the 7-scenario manifest.
- Elad approves the four values of section 6.

## Results

**The study did not start. The pilot's reliability gate stopped it** (section 5, gate 1): 2 of the 6 pilot trials were unreliable, and the gate allows at most 1. No study trial ran. The pilot's results are not evidence; what follows is recorded only to explain the stop and for whoever plans the next study.

Pilot on 2026-12-06, 16:13:18 to 16:16:11 UTC, from a fresh clone of freeze commit `a00579f` (`git_dirty: false`), on the pinned host image, with OpenAI `gpt-5.4-mini-2026-03-17`. Receipt: [results/2026-12-06-study4-pilot.json](results/2026-12-06-study4-pilot.json) (its `analysis.json`; checked against the pilot manifest, it names no scenario). No deviation from the frozen commands.

### The two gates

| Gate | Rule | Pilot | Result |
|---|---|---|---|
| 1, reliability | No trial ends on `invalid_report`, and at most 1 of 6 is unreliable | No `invalid_report`; 2 unreliable: `agents-1` 1 (`assertion_operand_not_taken`), `agents-3` 1 (`malformed_provider_response`) | **Fails** |
| 2, go rule | 1.10 × *c* × 140 + pilot ≤ $11.50 | *c* = $0.0681; $10.90 | Would hold; not reached |

### What the pilot shows, for the record

- **The schema was accepted.** OpenAI took the bounded report tools in strict mode: no request was refused for its schema.
- **No `invalid_report` in 6 trials.** Study 3 had 2 such journey failures in its 6 pilot trials and 8 in its 36 study trials. Six trials cannot show the fix works; they show only that it did not fail here.
- **The other model-side failures remain.** One trial reported an operand its property does not take; one specialist's provider reply could not be parsed. Both happened in Study 3 too (1 and 2 times).
- **Spend:** $0.408720 at the rate card: $0.366480 settled and $0.042240 uncertain. The ledger matches the receipts.

### What follows

- Study 4 is over. Running the study anyway, or relaxing the gate, would be a new study with its own preregistration and approval.
- Model spend since the $15 ceiling is about $3.41, so about $11.59 is left.
- Other model-side failures are not rare: Study 3's pilot and run and this pilot had 10 journey failures other than `invalid_report` in 48 trials (`invalid_report_evidence` 4, `malformed_provider_response` 4, `assertion_operand_not_taken` 2). A study that must keep unreliable trials under 15% would need those reduced first, or a threshold set with that rate in view.
