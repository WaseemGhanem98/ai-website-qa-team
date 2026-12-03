# Matched AI-model evaluation: five and seven rotating specialists

**Preregistered 2026-12-03, before any paid trial.** This file's first commit fixes the design below. Results are added in a later section, along with any deviations. Nothing in this section changes after data collection starts.

## Question

The instructor-approved plan calls for matched trials with 1, 3, 5 and 7 agents under equal budgets ([INSTRUCTOR_APPROVAL.md](INSTRUCTOR_APPROVAL.md)). [MODEL_EVALUATION.md](MODEL_EVALUATION.md) measured widths one and three with a real model. This study adds five and seven. Three journeys can't be split seven ways, so the extra workers need a job. [PREREGISTRATION.md](PREREGISTRATION.md) left that as a joint decision, and its recommended option is used here:

- **Rotating specialists.** Worker *i* runs journey *i* mod 3. Width five runs Login, Search, Cart, Login, Search, and width seven runs Login, Search, Cart, Login, Search, Cart, Login. Each worker has its own seed, shop, database, verifier and signing key. A defect that two workers find counts once, because the scorer deduplicates by oracle. The duplicate count is reported.

It asks:

1. **Detection.** With the same model, plans, verifier and trial budget, do five and seven rotating specialists find different defects? How do they compare with the one- and three-agent arms measured earlier?
2. **Discrimination.** Do the extra workers raise more bug candidates where there is no seeded defect, and does the gate still keep every false alarm out of the reports?
3. **Reliability, time and cost.** What does a wider trial cost, how long does it take, and does a thinner per-worker budget start to bind?

## Approval

Elad approved OpenAI `gpt-5.4-mini` on 2026-12-03 at $0.50 per check and $10 in total. All live work so far cost $6.26 at our rate card. Later the same day he chose rotating specialists for widths five and seven and approved up to **$15 more** for a three-repetition study. This study uses a new ledger with a run cap of **$15.00**, shared by the pilot and the study, so all live spend stays at or below $21.26. Every request is reserved against the cap before it is sent.

## Fixed design

Everything except the arms, the allocation, the seed and the ledger is the same as in [MODEL_EVALUATION.md](MODEL_EVALUATION.md#fixed-design).

| Item | Value |
|---|---|
| Benchmark | The same hidden manifest, sha256 `f1fb1e8c7d8d74a536f739461cdc71f8275e4262217ddb74852b6f5aaf2a284e`: 21 scenarios, 12 with one seeded defect and 9 clean. It stays outside the repository. |
| Detector | Unchanged: team harness, `gpt-5.4-mini-2026-03-17`, Responses endpoint, low reasoning, the same per-call, per-journey and per-job limits, and the same test plans (`TEST_PLANS`, sha256 `62aca631…b2889c`). |
| Configuration fingerprint | `c1950b7323197f11776515c7715a7c8a55dbe3ab6695bde7ac1e5a46202eb75f`: the 1-vs-3 settings plus `rotate_specialists`. The 1-vs-3 fingerprint `06469ec1…` is unchanged by this code. |
| Arms | `agents-5` and `agents-7`, rotating specialists as above, all running at the same time. |
| Trial budget | Unchanged: $0.60, 192 gateway actions, 1,536,000 input and 98,304 output tokens, 600 s. It is split equally among a trial's workers: $0.12 each at width five and $0.0857 each at width seven. |
| Verification | Unchanged: the default verifier and signed gate with journey-oracle credit. |
| Order | Seed `20261257`. Scenario order is shuffled per repetition, and arm order per scenario. |
| Command | `scripts/run_model_eval.py --widths 5,7`, with `--repetitions` set by the pilot rule below. Ledger `~/qa-private/model-eval-wide/ledger.sqlite3`, `--run-cap-usd 15.00`. |

## Pilot and the number of repetitions

1. **Dry run, no cost.** Run the full hidden manifest once with the provider mocked in-process (`--dry-run --widths 5,7`). It must finish with no budget-exceeded receipt and no infrastructure failure. The 1-vs-3 dry run showed that the mock's fixed Cart script cites an action that fails on one seeded Cart shop (`invalid_report_evidence`). Trials that fail only for that reason are expected and don't block the study.
2. **Priced pilot.** One repetition of the same public three-scenario manifest as before (sha256 `b5856a12…f111`: two clean scenarios and `cart.total_ignores_quantity`), through the paid worker, on this study's ledger and cap. Only its cost and any plumbing failure are recorded. Its results are not evidence.
3. **Repetitions.** Let *c* be the pilot's mean cost per trial, uncertain holds included. Choose the largest *R* of 3, 2 or 1 such that *R* × 42 × *c* × 1.25 ≤ $15.00 minus the pilot's spend. If not even *R* = 1 fits, stop and report.

Nothing about the model, plans, limits, credit, allocation or analysis may change after the pilot. Only a plumbing bug may be fixed, and any such fix is reported as a deviation.

## Stopping and missing data

These are the same as in [MODEL_EVALUATION.md](MODEL_EVALUATION.md#stopping-and-missing-data):
- No trial is rerun or dropped.
- Failed journeys are reported by reason and stay in the denominators.
- At the run cap, further journeys are refused before sending.
- A plumbing bug is the only other reason to stop.

## Measures, per arm

All measures from the 1-vs-3 study, computed the same way:
- journey-level recall over every attempted trial;
- verified false positives on clean trials;
- discrimination, the share of completed journey runs that raise a candidate, on journeys with and without the seeded defect;
- per-defect detections;
- reliability, with an exact one-sided 95% upper bound on the failure rate;
- p50 and p95 trial time;
- settled and uncertain spend, and requests.

Two measures are added:
- **duplicate verified findings:** findings dropped because another worker in the same trial verified the same oracle;
- **journey failures by reason**, with `cost_budget_exhausted` read as the thinner per-worker budget binding.

**Primary comparison.** Matched seeded trials, the same scenario and repetition in both arms, are tested between `agents-5` and `agents-7` with an exact two-sided McNemar test at α = 0.05.

**Secondary, descriptive only.** A four-width table puts these arms beside `agents-1` and `agents-3` from the 1-vs-3 run, on the same manifest, plans and credit. Those trials ran in a different run hours earlier, so no paired test is done across the two runs.

**Predictions, written before any paid trial and after seeing the 1-vs-3 results:**
- **No difference between the wide arms.** Detection will not differ significantly between `agents-5` and `agents-7`.
- **At least as good as three specialists.** Each wide arm will detect at least 26 of 36 seeded defects, as `agents-3` did. Rotation gives Login and Search a second worker at width five, and gives every journey at least two workers at width seven. A trial counts a defect if any of its workers finds it.
- **The gate still holds.** No finding will be published on any clean trial. On journeys without the seeded defect, at most 5% of completed journey runs will raise a candidate. The 1-vs-3 study measured 1–2%.
- **Faster than one agent.** Both wide arms will have a median trial time below `agents-1`'s 32.6 s, because their journeys run in parallel.
- **Cost grows with width.** Mean spend per trial will be higher for `agents-7` than for `agents-5`, and both will be higher than `agents-3`'s ($0.047).
- **The budget will rarely bind.** In the 1-vs-3 study, a specialist journey cost a median of $0.014 and at most $0.056, so a width-seven worker's $0.0857 share covers a normal journey. An unanswered request keeps its $0.042 hold, though, and then a width-seven worker can't afford another call. That affected 5 of 189 specialist journeys there. `cost_budget_exhausted` failures will be rare (at most 5% of journey runs) and more frequent at width seven than at width five.

**Claim audit.** As before, the coding agent reads the cited pages for credited detections and records its judgement. This audit is not a measurement.

## Limits known in advance

- **Uneven rotation.** At width five, Cart has one worker while Login and Search have two each. At width seven, Login has three. Defects on journeys with more workers get more tries.
- **The comparison across runs is not matched in time.** The one- and three-agent arms ran hours earlier, so provider behaviour may have drifted.
- **The predictions were written after the 1-vs-3 results were seen.** They use those results, and they say so.
- **Inherited limits.** All the limits of the 1-vs-3 study still apply:
  - journey-level credit;
  - a Cart plan tuned on one Cart defect;
  - small samples;
  - a fixed control vocabulary;
  - not the isolated launch;
  - not jointly signed off. Waseem is away, and Elad decided the allocation in his absence. It is open to Waseem's review.

## Deviation after the pilot, before the study

Recorded on 2026-12-03, before the first study trial. The preregistered sections above are unchanged.

**Dry run** (no cost, hidden manifest, one repetition). It met the criterion:
- 20 of 21 trials were reliable in each arm.
- The only failures were the expected `invalid_report_evidence` from the mock's Cart script: one trial per arm, which is two journey runs at width seven.
- There was no budget-exceeded receipt and no infrastructure failure.
- No clean trial published a finding.

**Pilot** (13:30–13:32 EST, configuration fingerprint `c1950b73…` as preregistered):
- **Spend:** $0.521 ($0.478 settled and one $0.042 uncertain hold), so *c* = $0.0868 per trial.
- **Repetitions:** the rule gives *R* = 3, since 3 × 42 × $0.0868 × 1.25 = $13.67 ≤ $14.48.
- **Width five:** 2 of 3 trials were reliable. One Login journey ended with `malformed_provider_response`.
- **Width seven:** 1 of 3 trials was reliable. The runner rejected 8 of the 21 width-seven workers as `budget_exceeded`: they used 28 to 32 gateway actions against a share of 27 or 28. Their cost and token use were far below their shares.

**Cause.** The trial's action and token ceilings were sized for three journeys (192 actions = 3 × 64). [MODEL_EVALUATION.md](MODEL_EVALUATION.md#fixed-design) set them at the worker's own per-journey limits, "so they are not expected to bind". Split seven ways, they do bind. The worker isn't told its action share, and the runner checks it only after the work is done, so it discards finished journeys. That would measure our way of splitting the budget, not the agents.

**Change.** Elad chose to match the wide arms on dollars:
- The trial's cost budget stays $0.60, split equally: $0.12 per worker at width five and $0.0857 at width seven.
- The action and token ceilings become seven journeys' worth: 448 actions, 3,584,000 input tokens and 229,376 output tokens. Every worker at width five or seven gets at least one journey's ceilings (64 actions, 512,000 input and 32,768 output tokens), which don't bind.
- `scripts/run_model_eval.py` adds `WIDE_BUDGET`. The test `test_every_wide_worker_gets_a_whole_journeys_ceilings_and_the_trial_keeps_its_cost` failed before the change (39 actions against 64 at width five) and passes after it.
- The configuration fingerprint doesn't include the budget, so it is unchanged. Each run records its budget in `run.json`.

Nothing else changes: model, plans, worker limits, credit, allocation, analysis, seed, cap and number of repetitions. No prediction is changed; the budget prediction is about cost and still stands.
