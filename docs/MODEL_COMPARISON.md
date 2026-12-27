# Model comparison: the same evaluation on three models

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
