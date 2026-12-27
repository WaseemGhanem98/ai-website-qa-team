# Model comparison: the same evaluation on three models

> **For the outcome, go to [Final results](#final-results) and [Mixed models](#mixed-models-result-of-the-light-check).** The rest is in the order it was written: design first, then each run.

**Done after the deadline.** The project was submitted on 2026-12-09 at `0b11c08`. Professor Gu asked on 2026-12-26 why every result used `gpt-5.4-mini`, because the requirements ask for results on different models. This study adds two models. It was not part of the submission.

**Preregistered 2026-12-27, before any paid trial.** The commit that adds this file fixes the design. Results and deviations are appended in a later section, and nothing above it changes after data collection starts.

## Question

1. Does the choice of model change how many seeded defects are found, how many false findings are published, how reliable the trials are, and what they cost?
2. Earlier, three specialists found about as many defects as one agent, in about half the time ([MODEL_EVALUATION.md](MODEL_EVALUATION.md)). Does that hold on other models?

## Approval

On 2026-12-27 Elad approved `gpt-6-luna`, `gpt-5.4-nano` and a rerun of `gpt-5.4-mini`, 126 trials each, with a **$15 hard cap** on real charges for the whole study.

## Fixed design

| Item | Value |
|---|---|
| Models | `gpt-6-luna` (no dated snapshot exists), `gpt-5.4-nano-2026-03-17` (OpenAI lists it as deprecated) and `gpt-5.4-mini-2026-03-17` |
| Why `gpt-5.4-mini` again | The harness and test plans changed after the 2026-12-03 study, so its numbers are not a fair match for new runs. Only the rerun is compared. |
| Benchmark | The hidden manifest of the first study, sha256 `f1fb1e8c7d8d74a536f739461cdc71f8275e4262217ddb74852b6f5aaf2a284e`: 21 scenarios, 12 with one seeded defect and 9 clean |
| Arms | `agents-1` and `agents-3`, as in the first study: one worker runs all three journeys, or three specialists run one each |
| Trials | 3 repetitions x 21 scenarios x 2 arms = 126 per model |
| Order | Seed `20261227` for every model, so scenario and arm order are identical |
| Same for every model | Harness, blind test plans, controls, low reasoning effort, 32,000 input and 2,048 output tokens per call, 16 turns, 14 activations and 120 s per journey, $0.60 per trial by the ledger, verifier, gate |
| Credit | `journey_oracle`, the basis of the two completed studies |
| Path | The process worker on macOS, as in those studies. It is not the isolated path. |
| Command | `python -m scripts.run_model_eval <manifest> <out> --model <name> --seed 20261227 --repetitions R --no-reliability-stops --key-file ... --ledger ... --run-cap-usd ...` |

## Spending

Each model has its own ledger and run cap. The ledger prices tokens in whole micro-dollars, rounded up, so it overstates the real charge:

| Model | List price per 1M input / output | Ledger rate | Real charge is at most |
|---|---|---|---|
| `gpt-6-luna` | $0.10 / $0.50 ($0.125 for input written to cache) | $1 / $1 | 50% of the ledger |
| `gpt-5.4-nano` | $0.20 / $1.25 | $1 / $2 | 62.5% of the ledger |
| `gpt-5.4-mini` | $0.75 / $4.50 | $1 / $5 | 90% of the ledger |

- **The $15 cap.** Before a run starts, add the list-price cost of everything finished to the largest real charge that each running or starting ledger cap allows. The total must be at most $15. `gpt-6-luna` and `gpt-5.4-nano` run first, side by side; `gpt-5.4-mini` follows. Ledger totals may therefore add up to more than $15 while real charges cannot.
- **Pilot.** One repetition of the public three-scenario manifest per model (6 trials), on the study's ledger. Only cost and plumbing failures are read from it, and its results are not evidence.
- **Repetitions.** With *c* the pilot's mean ledger cost per trial, use the largest *R* of 3, 2 or 1 with *R* x 42 x *c* x 1.25 at most the model's cap minus its pilot. All three models use the smallest *R* that any of them gets.

## Stopping

- The ledger refuses any call that could pass the model's cap, and the run then stops (R1). A projected overrun (R2) or more than 10% infrastructure failures in an arm (R4) stops it at a repetition boundary.
- **The reliability stops R5 and R6 are off.** They halted Studies 3 and 5. Here reliability is one of the results, and stopping an unreliable model early would hide it.
- No trial is rerun or dropped. A model that cannot complete the pilot's journeys is still run and reported.

## Measures

Per model and arm, as in [MODEL_EVALUATION.md](MODEL_EVALUATION.md): defects detected, clean trials with a published finding, candidates raised on journeys with and without a seeded defect, reliable trials, defects found in all repetitions, failures by code, median trial time, and spend by the ledger and at list price.

**Comparisons.** Each new model against the `gpt-5.4-mini` rerun, on matched seeded trials (same scenario, repetition and arm; both arms pooled), with an exact two-sided McNemar test and Holm's correction for the two comparisons at 0.05. Within each model, one agent against three, with the same test uncorrected and read as descriptive.

**Predictions.**
- No model publishes a finding on a clean trial, because the verifier decides and it does not change.
- `gpt-5.4-nano` detects fewer defects than `gpt-5.4-mini`.
- Three agents do not detect significantly more than one on any model.
- Three agents have the lower median trial time on every model.
- No prediction for `gpt-6-luna` against `gpt-5.4-mini`.

## Limits known in advance

- Three repetitions on 21 scenarios show large differences only. Repetitions of one scenario are not independent, so the p-values are approximate.
- Journey-level credit can credit a claim about the wrong problem in the same journey.
- All three models come from OpenAI, and all are small or inexpensive. This says nothing about larger models or other providers.
- The prompts and harness were developed on `gpt-5.4-mini`, which may favour it.
- Trial times are not matched across models: two run side by side and one alone.
- `gpt-6-luna` is an alias, so OpenAI could change what it serves.
- The coding agent that wrote this file has read the earlier studies' results on the same manifest.

## First results, with the baseline cut short

> **The baseline was later rerun in full. The [final results](#final-results) replace this section's comparison with `gpt-5.4-mini`.** The Luna and nano results below stand.

Run on 2026-12-27, after the deadline, at `3867608` with a clean tree. The pilots allowed three repetitions for every model. Aggregates: [results/2026-12-27-model-comparison-stopped-baseline.json](results/2026-12-27-model-comparison-stopped-baseline.json). Trial receipts and claims stay private.

**`gpt-6-luna` and `gpt-5.4-nano` completed all 126 trials. The `gpt-5.4-mini` baseline did not.** From 07:51 UTC OpenAI refused its calls for lack of quota (`provider_quota_exhausted`, 63 journeys). Stop rule R4 halted it after repetition 2, at 84 of 126 trials. Every journey of trials 64 to 84 was lost to it. **The planned comparison with the baseline is therefore not valid**, and no claim that one model beats another is made here.

### The two completed models

| Measure | Luna, 1 agent | Luna, 3 agents | nano, 1 agent | nano, 3 agents |
|---|---|---|---|---|
| Seeded defects detected (journey-level) | 28/36 | 29/36 | 28/36 | 28/36 |
| Defects found in all three repetitions | 8/12 | 7/12 | 8/12 | 8/12 |
| Clean trials with a published finding | 0/27 | 0/27 | 0/27 | 0/27 |
| Candidate raised on journeys with the seeded defect | 31/36 | 32/36 | 29/36 | 30/36 |
| Candidate raised on journeys with no seeded defect | 90/153 (59%) | 87/153 (57%) | 56/153 (37%) | 50/153 (33%) |
| Published findings with the right oracle | 28/31 | 29/32 | 28/29 | 28/30 |
| Reliable trials | 63/63 | 63/63 | 63/63 | 63/63 |
| Median / 95th percentile trial time | 27.4 / 34.9 s | 11.7 / 17.9 s | 37.3 / 51.2 s | 14.5 / 20.1 s |
| Cost at list price | $0.18 | $0.19 | $0.59 | $0.58 |

One agent against three, matched pairs: Luna 3 and 4 discordant (p = 1.0), nano 2 and 2 (p = 1.0). Neither model ever found `search.drops_last_result`.

### Read detection together with the false alarms

**Both models raise candidates on many healthy journeys**: 57 to 59% for Luna and 33 to 37% for nano. In the first study `gpt-5.4-mini` did so on 1 to 2%, but with other test plans, so the difference is not the model's alone: in this study's partial baseline it was 21/75 and 19/71. Under journey-level credit, a detector that reports often is credited often, so the detection rows above are inflated.

A check made after seeing the results, not planned: how many credited detections cite a page identical to one that some model also cited on a journey with no seeded defect? Such a page does not show the defect by itself.

| | Credited | Cited page also cited on a healthy journey | Cited page seen only with a defect |
|---|---|---|---|
| Luna, 1 / 3 agents | 28 / 29 | 13 / 15 | 15 / 14 |
| nano, 1 / 3 agents | 28 / 28 | 12 / 12 | 16 / 16 |

So about half of the detections have evidence that stands on its own. The others may still be real: a login page after correct credentials is a symptom that looks like a normal page.

**The verifier rejected every false alarm.** All 283 findings that Luna and nano raised on healthy journeys were stopped: 271 did not reproduce, 12 were inconclusive, and none reached a report.

### The baseline, and what it can still say

As planned, every attempted trial stays in the denominator: `gpt-5.4-mini` detected 14/24 and 12/24, with 29/42 and 27/42 reliable trials. The preregistered test then gives Luna 16 to 3 against it (Holm p = 0.009) and nano 15 to 6 (p = 0.078). **These p-values measure the quota failure, not the models, and should not be quoted as results.**

The first 60 trials (30 match groups) ran before any refusal. On those alone, chosen after the fact:

| First 30 match groups | 1 agent | 3 agents | Reliable trials | Against `gpt-5.4-mini`, both arms |
|---|---|---|---|---|
| `gpt-5.4-mini` | 13/18 | 12/18 | 54/60 | |
| `gpt-6-luna` | 13/18 | 15/18 | 60/60 | 6 to 3, p = 0.51 |
| `gpt-5.4-nano` | 13/18 | 13/18 | 60/60 | 6 to 5, p = 1.0 |

There is no detectable difference in detection. All six unreliable `gpt-5.4-mini` trials in this window were replies that our decoder refused (`malformed_provider_response`), which neither other model produced in 6,107 study requests.

### Predictions

- No finding published on a clean trial: held, 0/54 for Luna and 0/54 for nano. The partial baseline had 0/36, some of them trials that never ran a journey.
- nano detects fewer defects than mini: **not supported.** They were level before the quota failure.
- Three agents not significantly better than one: held on both completed models.
- Three agents have the lower median time: held on every model.

### What this shows

- The first study's main result carries over to two more models: three specialists find about as many defects as one agent, in about 40% of the time.
- The verifier matters more with these models, because they raise far more false alarms, and it still published none.
- The two cheaper models were more reliable in this harness than `gpt-5.4-mini`, and cost much less.
- It does not rank the models on detection.

### Spend

Settled usage comes to $4.97 at list price: Luna $0.46, nano $1.22 and `gpt-5.4-mini` $3.28, pilots included. Counting every unanswered call at its largest possible charge gives $7.67, under the $15 cap. OpenAI's own billing records were not checked.

### Deviations

1. The baseline stopped at 84 of 126 trials, so the main comparison could not be made as planned.
2. The check on cited pages and the 30-group window were added after seeing the results.
3. The pilot of `gpt-5.4-mini` used a $1 cap on the same ledger, and its study run a $13 cap, set from what the other two left.

## Baseline rerun: rules set before it started

Written on 2026-12-27, after the results above were known and before any call of the rerun. Elad added OpenAI credit and approved a full rerun of the `gpt-5.4-mini` baseline inside the same $15 cap.

- **Same design:** all 126 trials from the start, with the same manifest, seed, plans, code and stop rules. No trial of the stopped run is reused.
- **If it completes**, it is the baseline of the planned comparison, whatever it shows. The stopped run stays reported above.
- **If it stops early**, there is no third run and the planned comparison stays invalid.
- **Spend:** the ledger cap is $10.50. A watchdog also stops the run if the total for the whole comparison could reach $14.90, counting every unanswered call at its largest possible charge.
- **Limit:** the decision to rerun was made after seeing results, and the baseline runs hours after the other two models.

**First attempt, 2026-12-27, 11:19 UTC: no data.** OpenAI refused all 92 calls because the account had no credits (`credit_balance_exhausted`). No model replied and no tokens were used. The coding agent stopped the run by hand after 30 empty trials.

**Changes to the rules above, made because of it.** Read strictly, they allow no further run. An attempt without a single model reply gives nothing to choose between, so one more start is allowed, and only after a one-call check succeeds. Once that run has received a model reply, the "stops early" rule applies to it in full. The spend watchdog will leave out calls that OpenAI refused for lack of credits, because they produced no usage. It still counts every other unanswered call at its largest possible charge.

## A light check of mixed models: design

Written on 2026-12-27, before any paid call of this check. Elad asked for it as a quick test, separate from the comparison above.

- **Question:** does the system work when its three specialists run on different models? This is a check that it runs, not a measurement of which team is best.
- **Team, fixed in advance:** Login on `gpt-6-luna`, Search on `gpt-5.4-nano`, Cart on `gpt-5.4-mini`. The one-agent arm switches model in the same way at each journey.
- **Scenarios:** 8 of the 21 hidden ones, drawn with seed 20261227: two with a defect in each journey and two clean. One repetition, so 16 trials.
- **Same as before:** plans, harness, limits, verifier, gate and journey-level credit. Every call is charged at its own model's rate. Stop rules R5 and R6 are off.
- **Spend:** a separate ledger with a $1.00 cap, inside the same $15. It starts only after the baseline rerun has ended.
- **What will be reported:** reliable trials, defects detected, false findings published, cost and time, in counts and without a significance test.
- **Limit:** each journey has one model, so a difference between journeys cannot be told apart from a difference between models.

## Final results

The rerun of `gpt-5.4-mini` completed all 126 trials on 2026-12-27, 11:22 to 12:46 UTC, at `83d1d13` with a clean tree. Luna and nano are the runs reported above. Aggregates: [results/2026-12-27-model-comparison.json](results/2026-12-27-model-comparison.json).

| Measure (1 agent / 3 agents) | `gpt-5.4-mini` | `gpt-6-luna` | `gpt-5.4-nano` |
|---|---|---|---|
| Seeded defects detected, of 36 | 23 / 25 | 28 / 29 | 28 / 28 |
| Defects found in all three repetitions, of 12 | 5 / 5 | 8 / 7 | 8 / 8 |
| Clean trials with a published finding, of 27 | 0 / 0 | 0 / 0 | 0 / 0 |
| Candidate raised on journeys with no seeded defect | 34% / 28% | 59% / 57% | 37% / 33% |
| Credited detections whose cited page was seen only with a defect | 17 / 18 | 15 / 14 | 16 / 16 |
| Reliable trials, of 63 | 54 / 54 | 63 / 63 | 63 / 63 |
| Median trial time, seconds | 53.2 / 23.7 | 27.4 / 11.7 | 37.3 / 14.5 |
| Cost at list price, settled calls | $2.76 / $2.95 | $0.18 / $0.19 | $0.59 / $0.58 |

**Planned test, against `gpt-5.4-mini` over both arms (72 pairs):**

| Model | Only this model detected | Only `gpt-5.4-mini` detected | Exact p | Holm p |
|---|---|---|---|---|
| `gpt-6-luna` | 13 | 4 | 0.049 | 0.098 |
| `gpt-5.4-nano` | 13 | 5 | 0.096 | 0.098 |

**Neither difference is significant after the planned correction.** Both cheaper models detected more, not fewer, but this study does not establish that they are better.

- **Failed trials do not explain the gap.** Leaving out the 7 seeded trials where `gpt-5.4-mini` was unreliable gives 13 to 4 for both models.
- **False alarms might.** Counting only detections whose cited page was never cited on a healthy journey, `gpt-5.4-mini` has 35, nano 32 and Luna 29. That check was not planned.

**One agent against three:** no significant difference on any model (`gpt-5.4-mini` 5 to 7, p = 0.77; the other two p = 1.0). Three agents took 39 to 45% of the time.

**`gpt-5.4-mini` failures.** 18 of 126 trials were unreliable. 14 journeys ended in a reply our decoder refused, 2 in a provider timeout, and 4 in a quota refusal in the first 12 seconds, while the new credit took effect. The quota refusals hit only the first two trials, both on a clean scenario, so they did not affect detection. They did cost `gpt-5.4-mini` two reliable trials that were not the model's fault.

**The gate.** It published no false finding in 162 clean trials across the three models.

### Predictions, final

- No finding published on a clean trial: held, 0/54 on every model.
- nano detects fewer defects than `gpt-5.4-mini`: not supported. It detected more, not significantly.
- Three agents not significantly better than one: held on every model.
- Three agents have the lower median time: held on every model.

### Conclusion

The project's main finding, that three specialists find about as many defects as one agent in less than half the time, holds on three models. The verifier kept false findings out of every report, whichever model ran. The cheaper models were more reliable here and cost about a fifth or less, but raised as many false alarms or more.

## Mixed models: result of the light check

Run on 2026-12-27, 12:46 to 12:55 UTC, at `0e59f1b` with a clean tree. Aggregates: [results/2026-12-27-mixed-models.json](results/2026-12-27-mixed-models.json).

| | 1 agent, switching model | 3 agents, one model each |
|---|---|---|
| Reliable trials | 8/8 | 8/8 |
| Seeded defects detected | 6/6 | 6/6 |
| Clean trials with a published finding | 0/2 | 0/2 |
| Candidate raised on journeys with no seeded defect | 9/18 | 7/18 |
| Median trial time | 39.8 s | 20.3 s |

**A team of three different models runs end to end**, with every call charged at its own model's rate and the ledger equal to the receipts. The verifier rejected all 16 false alarms.

**This does not show that a mixed team is better.** The draw happened to pick defects that are easy to find: across three repetitions, the single models found the same six in 14 to 17 of 18 trials. Eight scenarios run once cannot separate those rates from 6 of 6.

## Total spend on 2026-12-27

Settled usage was $11.0 at list price: Luna $0.46, nano $1.22, `gpt-5.4-mini` $9.00 and the mixed check $0.31, pilots and the stopped run included. Counting every unanswered call at its largest possible charge gives at most $12.33, under the $15 cap. Calls that OpenAI refused for lack of credits are left out of that figure, as set above. OpenAI's own billing records were not checked.

## Deviations, final

1. The first `gpt-5.4-mini` baseline ran out of quota, and a full rerun replaced it after results were known.
2. The rerun's first attempt returned nothing, and the rule against another run was changed to allow the one that completed.
3. The rerun started while four calls were still being refused. Those trials stay in the results.
4. The check on cited pages, the 30-group window and the analysis without failed trials were added after seeing results.
5. Tests and a dry run of the mixed check ran on the same computer during the first 20 or so trials of the rerun, so its times may be slightly high.
