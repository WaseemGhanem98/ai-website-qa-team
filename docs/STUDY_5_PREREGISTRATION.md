# Study 5 preregistration: Study 4 again, after the Round 4 reliability fixes

**Status on 2026-12-08: frozen and approved; W1 to W5 are merged (#159). No paid call had been made for this study at the freeze.**

Study 3 halted on stop rule R5 after 2 of 10 repetitions ([STUDY_3_PREREGISTRATION.md](STUDY_3_PREREGISTRATION.md#results)). Study 4's pilot reliability gate stopped it before the study began ([STUDY_4_PREREGISTRATION.md](STUDY_4_PREREGISTRATION.md#results)). Neither is rerun or continued. This file is a new study with its own preregistration, as both studies' rules require, and all three results are reported.

**How it gets frozen.** As in Studies 3 and 4: one commit fills the pins of section 3 and the approval of section 6, and changes nothing else. After the first paid call, nothing above the Results heading changes.

**What is the same as Study 4.** Everything not stated here is as in Study 4, which inherits from Study 3:
- the arms (`agents-1`, `agents-3`), the model, the blind plans and controls;
- the property offers with decoys, and `replay_assertion` credit;
- the isolated path on the Linux host, the rate card and the per-trial limits;
- the metrics, the trial states, and the stop rules R1 to R7 with their thresholds;
- the grid of section 2, and the bounded report schemas of #141.

## 1. What changed, and why

### The changes to the harness

In the 48 paid trials of Studies 3 and 4, 18 were unreliable because a journey failed on the model's output. #141 bounded the report schemas, and `invalid_report` did not recur in Study 4's pilot. The others remain: `invalid_report_evidence` 4, `malformed_provider_response` 4, `assertion_operand_not_taken` 2. Round 4 ([round-4-reliability.md](handoffs/round-4-reliability.md)) targets each:

| Task | Change | Failure it targets |
|---|---|---|
| W1 | `malformed_provider_response` split into one fixed code per cause: incomplete response, no tool call, several tool calls, another model named | `malformed_provider_response` (4). Makes each one explainable; does not by itself prevent it. |
| W2 | A refused report names the field it broke (`invalid_report_<field>`) | Any remaining `invalid_report`. Explainable from the receipt. |
| W3 | The report tools are built each turn with the cited action bounded to the range the harness accepts, and offered only once evidence exists | `invalid_report_evidence` (4) |
| W4 | Each property takes only its own operands in the report schema | `assertion_operand_not_taken` (2) |
| W5 | A longer, configurable worker lease for evaluation runs, recorded in `run.json` | `lease_expired` and `attempt_inactive` under host load (5 of 140 in Study 4's first dry run) |

The parse checks in `parse_report` stay as the backstop, so a value the schema should have stopped is still refused and counted.

**What is not known.** The receipts of Studies 3 and 4 keep no model output, so these causes are likely, not confirmed. W3 and W4 make the two report failures impossible for a schema-following reply. W1 does not stop a malformed reply; it names it. Whether OpenAI accepts the per-turn schemas is shown only by the pilot's first request.

### Hypotheses

Study 4's hypotheses carry over (Study 3's H1 to H9, H10 withdrawn, H11), with these changes:

| # | Hypothesis | Counts against it |
|---|---|---|
| H8 | Unchanged: at most 15% unreliable trials in each arm. W1 to W5 are meant to make it hold. | More than 15% in either arm. |
| H11 | Unchanged: no trial ends on any `invalid_report` code, now including the W2 field codes. | 1 or more. |
| H12 (new) | W3 and W4 remove their failures: 0 trials in either arm end on `invalid_report_evidence` or `assertion_operand_not_taken`. | 1 or more. |
| H13 (new) | Every unreliable trial is explainable from its receipt: none ends on the catch-all `malformed_provider_response`. | 1 or more. |

## 2. The grid

Study 4's grid, unchanged, so the two can be read side by side:

| Scenario | Journey | `agents-1` | `agents-3` |
|---|---|---|---|
| `login.wrong_password_accepted` | Login | 10 | 10 |
| `login.logout_keeps_session` | Login | 10 | 10 |
| `search.case_sensitive` | Search | 10 | 10 |
| `search.drops_last_result` | Search | 10 | 10 |
| `cart.remove_wrong_item` | Cart | 10 | 10 |
| `cart.discount_applied_twice` | Cart | 10 | 10 |
| Clean (`clean-cart-1`) | all | 10 | 10 |
| **All trials** | | **70** | **70** |

140 trials, with 60 matched seeded pairs. The study manifest is Study 4's (sha256 `5d823c5ba067ceff9699943e6574c478aefd2f7cbcd58c30b32f2416ab9bc022`), and the seed is new.

**If the go rule fails** (section 5), seeded scenarios leave in Study 4's fixed order: `login.wrong_password_accepted`, then `cart.remove_wrong_item`. The floor is 4 seeded scenarios and the clean one, 100 trials. Below it the study does not start.

## 3. Pins (values filled by the freeze commit)

| Pin | Value |
|---|---|
| Commit the study runs at | `f72e670b9a683357e732dcf6b22a7230744488aa`, `main` after #159. The run is from a fresh clone at the freeze commit, whose only change from `f72e670` is this file and the development log; `run.json` records it as `pins.git_commit`, with `pins.git_dirty`. |
| Study manifest sha256 | `5d823c5ba067ceff9699943e6574c478aefd2f7cbcd58c30b32f2416ab9bc022`, Study 4's (`~/qa-private/study4-manifest.json`) |
| Pilot manifest sha256 | `b5856a126db88af3868e9b2af9d19ce033d20a9ac5ce0303097e6f3a6354f111`, Study 3's and Study 4's |
| Blind plans, controls, properties, assertions, oracles | All equal Study 4's pins: plans `c18ba7ea6940691f5184790c12294caa6670d7e754da73f0caa8f7641d832831`, controls `b02ba29880202254d04b85765b8a8e2e88834291771f7017c2de9acf56932299`, properties `bce76c78137db1972aa8eb04631f26aa68355b088812a4f5983a7c7288308296`, assertions `d8885ae8edbd2ae39e7e646dc832b1eb2bf6339bfdccb018edbdab550d0dc809`, oracles `918faadb72d725d79279b3b4bfd97ea7d2f40edafe2ad52f4bf11efd350c1c9e`, as recorded by the dry run of #159's code. The dry run at the freeze commit must record the same before the pilot. |
| Worker lease (W5) | `--worker-lease-seconds 30`, the evaluation default. `run.json` records it as `worker_lease_seconds`. |
| Linux host image digest | `sha256:7e088e5c6af44ca24d3dbb956d490f57314702676464f6d24c3694154919e2f9` (`qa-codex-host:0.153.0`), Study 4's. |
| Seed | `20261210` |
| Exact run commands | From a fresh clone of the freeze commit at `$CLONE`, run from the main checkout so `var/openai-api-key` is the key file. The key reaches the container on stdin and is written to `/tmp/key` (owner-only); the detector sandbox mounts its own `/tmp`. Pilot: `docker run --rm -i --security-opt seccomp=unconfined --security-opt systempaths=unconfined --init --cpus 4 --memory 4g --pids-limit 2048 --read-only --tmpfs /tmp:rw,exec,size=1g --tmpfs /home/qa:rw,size=64m -v "$CLONE:/work:ro" -v "$HOME/qa-private/model-eval/pilot-manifest.json:/manifest/pilot.json:ro" -v "$HOME/qa-private/study4-manifest.json:/manifest/study.json:ro" -v "$HOME/qa-private/study5:/out" qa-codex-host:0.153.0 sh -c 'umask 077 && cat > /tmp/key && exec python -m scripts.run_model_eval /manifest/pilot.json /out/pilot --repetitions 1 --isolated --credit-basis replay_assertion --widths 1,3 --seed 20261210 --worker-lease-seconds 30 --key-file /tmp/key --ledger /out/ledger.sqlite3 --run-cap-usd 11.00 --image-digest sha256:7e088e5c6af44ca24d3dbb956d490f57314702676464f6d24c3694154919e2f9' < var/openai-api-key`. Study, with `$PILOT_USD` the pilot's spend from its `analysis.json` `ledger`: `docker run --rm -i --security-opt seccomp=unconfined --security-opt systempaths=unconfined --init --cpus 4 --memory 4g --pids-limit 2048 --read-only --tmpfs /tmp:rw,exec,size=1g --tmpfs /home/qa:rw,size=64m -v "$CLONE:/work:ro" -v "$HOME/qa-private/model-eval/pilot-manifest.json:/manifest/pilot.json:ro" -v "$HOME/qa-private/study4-manifest.json:/manifest/study.json:ro" -v "$HOME/qa-private/study5:/out" qa-codex-host:0.153.0 sh -c 'umask 077 && cat > /tmp/key && exec python -m scripts.run_model_eval /manifest/study.json /out/study --repetitions 10 --pilot-spend-usd $PILOT_USD --isolated --credit-basis replay_assertion --widths 1,3 --seed 20261210 --worker-lease-seconds 30 --key-file /tmp/key --ledger /out/ledger.sqlite3 --run-cap-usd 11.00 --image-digest sha256:7e088e5c6af44ca24d3dbb956d490f57314702676464f6d24c3694154919e2f9' < var/openai-api-key`. |

## 4. Analysis

As in Study 4's section 4: 60 matched seeded pairs, the same metrics and the same tests. A11 becomes Study 5 beside Study 3's partial data, Study 4's pilot and Study 1, on the same six defects, in a table with no test and no pooling.

At Study 3's discordance, the 95% interval of the paired difference is about ±11 points. The expected result for H1 is "not distinguishable at this sample size". The study's value is the first finished ten-repetition run, with attributed credit and reliable trials.

## 5. The pilot and its two gates

The pilot is Study 4's: the public three-scenario manifest, one repetition, both arms, 6 trials, on the study's ledger and under the same run cap. Its results are not evidence.

1. **Reliability gate.** The study does not start if any pilot trial ends on an `invalid_report` code, `invalid_report_evidence` or `assertion_operand_not_taken`, or if 2 or more of the 6 are unreliable for any reason.
2. **Go rule.** Let *c* be the pilot's mean cost per trial, uncertain holds included. The study starts only if 1.10 × *c* × 140 + the pilot's spend ≤ the run cap. Otherwise scenarios are cut as in section 2.

## 6. Budget

### Spend since the ceiling

Elad set a ceiling of $15 for all model spend after 2026-12-05. At the rate card:

| Run | Spend |
|---|---|
| Smoke checks of the new key, 2026-12-05 | $0.069 |
| Study 3, pilot and study, 2026-12-06 | $2.887548 |
| One live Swarm, 2026-12-06 | $0.045141 |
| Study 4 pilot, 2026-12-06 | $0.408720 |
| **Spent** | **$3.410409** |
| **Left under the ceiling** | **$11.589591** |

### The arithmetic

| Step | Arithmetic | Result |
|---|---|---|
| Cost per trial, Study 4's pilot | $0.408720 ÷ 6, uncertain included | $0.0681 |
| Allowance for reliable trials | A failed journey ends early, so a reliable trial may cost more. Assume +10%. | $0.075 |
| Expected study | 140 × $0.075 | $10.50 |
| Pilot | Study 4's pilot | $0.41 |
| Go rule at Study 4's pilot cost | 1.10 × 0.0681 × 140 + 0.41 | $10.90 |
| Go rule at the expected cost | 1.10 × 0.075 × 140 + 0.41 | $11.96, above the cap below |

So the full grid fits only if a trial costs about what it cost in Study 4's pilot. If the pilot shows more, the go rule cuts to 120 or 100 trials (section 2). W3's per-turn schemas add a few input tokens per turn; the pilot measures it.

| | Trials | Per-trial cap | Run cap |
|---|---|---|---|
| Study 5, pilot and study | 140 + 6 pilot | $0.60 | **$11.00** |
| Left under the ceiling | | | about $0.59 |

### Approval

No paid call for this study happens until Elad names all four values: provider, model, per-trial cap and run cap. The ceiling is not that approval, and neither is the Study 4 approval. The proposed values are above.

| Arms | Provider | Model | Per-trial cap | Run cap | Named by Elad on |
|---|---|---|---|---|---|
| `agents-1` and `agents-3` | OpenAI | `gpt-5.4-mini` | $0.60 | $11.00, pilot and study together | 2026-12-08, in Elad's words: "Yes, run Study 5", answering "Approve paid Study 5: OpenAI gpt-5.4-mini, $0.60 per trial, $11.00 total cap?" |

### S12

OpenAI's usage export for each UTC day of the run is compared with the ledger, as in Studies 3 and 4.

## 7. Threats to validity

The threats of Studies 3 and 4 carry over. New here:

| # | Threat | What is done |
|---|---|---|
| N11 | **The fixes were chosen after seeing two studies fail.** Their effect is measured only by this study's reliability. | H8, H11, H12 and H13 are stated before the run. Studies 3 and 4 are the comparison: 18 unreliable of 48 paid trials. |
| N12 | **Per-turn schemas change what the model sees.** A narrower tool can change behaviour, not only stop bad values. | Detection is compared with Study 3's partial data and Study 1, labelled as a different harness version. |
| N13 | **A longer lease delays the reclaim of a dead worker.** | The trial deadline still bounds every trial (W5's tests). The lease is recorded in `run.json`. |
| N14 | **This is the last money under the ceiling.** If the gate stops the study, there is no budget for a Study 6. | The pilot gate spends about $0.41 before the rest. A stop is reported as the result. |
| N15 | **Time.** The submission is due 2026-12-11. | The run must start by 2026-12-10. If W1 to W5 are not merged by then, the study is not run and this draft stays unfrozen. |

## 8. What must happen before the freeze

- W1 to W5 merged to `main`, each with its tests, and `MODEL_SIDE` holding every new model-side code.
- The zero-cost dry run passes on the Linux host at the freeze commit with Study 4's manifest: every trial reliable, the stop rules exercised, and the lease recorded in `run.json`.
- Elad approves the four values of section 6.

## Results

**The study halted on stop rule R6 after repetition 1 of 10. It is a partial study.** Uncertain spend was 17.8% of the study's spend, above R6's 15%. The minimum of 10 repetitions was not met, so every number below is descriptive and no preregistered test can be read. The study is not rerun or continued.

Run on 2026-12-08, from a fresh clone of freeze commit `f7dc572` (`git_dirty: false`), on the pinned host image, with OpenAI `gpt-5.4-mini-2026-03-17`. Pilot 14:39:06 to 14:41:46 UTC, study 14:42:06 to 14:46:46 UTC. Receipts: [pilot](results/2026-12-08-study5-pilot.json) and [study](results/2026-12-08-study5-halted.json), each run's `analysis.json`. They name no scenario. The trial receipts, `claims.json` and the ledger stay outside the repository.

### Before the paid run

The dry run at the freeze commit: 140 of 140 trials reliable, no halt, every pin as in section 3, lease 30 s.

### The two gates

| Gate | Rule | Pilot | Result |
|---|---|---|---|
| 1, reliability | No named report code, at most 1 of 6 unreliable | 6 of 6 reliable, no journey failure | **Passes** |
| 2, go rule, 140 trials | 1.10 × *c* × 140 + pilot ≤ $11.00 | *c* = $0.0704; $11.26 | Fails |
| 2, go rule, 120 trials | the same, after the first cut | $9.71 | **Passes** |

As section 2 orders, `login.wrong_password_accepted` was cut: 5 seeded scenarios and the clean one (manifest sha256 `79d848acc6de4cda05c360701ac9576e5eaa4de9a0398ba233929490a28791b8`), 50 planned seeded pairs. The study command mounted that manifest in place of the pinned one; nothing else differed. OpenAI accepted the W3 and W4 schemas.

### The halt

12 trials ran, 6 per arm; 108 were `not_run`. Three journeys ended on `malformed_provider_response`, two in `agents-1` and one in `agents-3`. The decoder refuses such a reply without reading its usage, so each keeps its whole $0.042240 reservation as uncertain: $0.126720 of $0.713061. R6 has no minimum number of trials, so three such replies in the first repetition were enough.

**What is known about the cause.** W1 rules out an incomplete response, a reply with no tool call, several tool calls, and another model: each has its own code now. What is left for the catch-all includes a tool call with text beside it, an output item of an unknown type, and a body or field that does not validate. The receipts keep no model output, so which one is unconfirmed.

### Spend

| | Settled | Uncertain | Total |
|---|---|---|---|
| Pilot | $0.422215 | $0 | $0.422215 |
| Study, `agents-1` | $0.317964 | $0.084480 | $0.402444 |
| Study, `agents-3` | $0.268377 | $0.042240 | $0.310617 |
| **Study 5 in all** | **$1.008556** | **$0.126720** | **$1.135276** |

Rate-card prices; the ledger matches the receipts. Of the $15 ceiling, $4.545685 is spent and $10.454315 is left. S12 waits on OpenAI's usage export for 2026-12-08.

### What the one repetition shows

| Measure | `agents-1` | `agents-3` |
|---|---|---|
| P1, attributed recall | 3 of 5 | 2 of 5 |
| S2, clean trials with a published finding | 0 of 1 | 0 of 1 |
| S3, wrong publications | 0 of 3 | 0 of 2 |
| S4, decoy claims | 0 of 7 findings | 0 of 12 |
| S5, inconclusive | 2 of 7 | 3 of 12 |
| S6, not reproduced | 2 of 7 | 7 of 12 |
| S10, reliable trials | 4 of 6 | 5 of 6 |
| S11, median seconds | 34.6 | 12.8 |
| S13, publications where there is no defect | 0 of 13 journey runs | 0 of 13 |

On the 5 matched pairs: both found 2, neither 2, only `agents-1` 1. Exact McNemar p = 1.0.

### The hypotheses

None is tested. What the partial data say:

| # | Reading |
|---|---|
| H1 | Not distinguishable. |
| H8 | Points against: 2 of 6 and 1 of 6 unreliable, above 15% in both arms, at a very small sample. |
| H11 | No `invalid_report` code in 12 trials. |
| H12 | No `invalid_report_evidence` or `assertion_operand_not_taken` in 12 trials. |
| H13 | **Counted against:** 3 journeys ended on the catch-all `malformed_provider_response`. |

### What follows

- The report failures W3 and W4 target did not appear in the 18 paid trials, pilot included. That is consistent with the fixes working and too few to show it.
- The remaining failure is `malformed_provider_response`. It needs a code for each remaining cause, and the decoder could settle a refused reply whose usage is readable instead of holding the full reservation.
- A rerun is a new study with its own preregistration and Elad's approval.
