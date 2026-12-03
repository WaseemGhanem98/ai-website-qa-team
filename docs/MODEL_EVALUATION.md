# Matched AI-model evaluation: one agent vs three specialists

**Preregistered 2026-12-03, before any paid trial.** The commit that adds this file fixes the design below. Results are appended in a later section, and any deviation is listed there. Nothing in this section is changed after data collection starts.

## Question

The course asks for a measured comparison of single- and multi-agent operation, and for reliability under repeated trials. Until now the only numbers came from the scripted reference, which knows the expected values ([PREREGISTRATION.md](PREREGISTRATION.md)). This study runs a real model as the detector on the hidden benchmark manifest and asks:

1. **Detection.** With the same model, test plans, verifier and total trial budget, does splitting Login, Search and Cart across three specialist agents change what is found, compared with one agent doing all three in turn?
2. **Discrimination.** Under journey-level credit, any bug candidate in a seeded journey is credited. Does the model raise candidates more often on journeys that have a seeded defect than on journeys that don't?
3. **Reliability and cost.** How often does a trial complete every assigned journey, how long does it take, and what does it cost?

## Approval

Elad approved OpenAI `gpt-5.4-mini` on 2026-12-03 at $0.50 per check and $5 in total, then allowed up to $10 in total, and asked for the project to be completed. Earlier live runs used $0.262 by our rate card ($0.220 settled plus one $0.042 hold whose outcome is unknown). This study's ledger has a run cap of **$9.00**, so the total stays at or below $9.27. Every request is reserved against the cap before it is sent, and the run stops spending when the cap is reached.

## Fixed design

| Item | Value |
|---|---|
| Benchmark | Hidden manifest, sha256 `f1fb1e8c7d8d74a536f739461cdc71f8275e4262217ddb74852b6f5aaf2a284e`: 21 scenarios, 12 with one seeded defect and 9 clean. The file stays outside the repository. |
| Detector | Team harness driven by `gpt-5.4-mini-2026-03-17` through the Responses endpoint (`src/harnesses/live_shop.py`), low reasoning effort, at most 32,000 input and 2,048 output tokens per call, 16 turns and 14 control activations per journey, 120 s per journey. Each journey's prompt is its fixed test plan (`TEST_PLANS`, sha256 `62aca631…b2889c`). The worker runs in its own process and reads the key file itself. |
| Configuration fingerprint | `06469ec15c1e9be546ba82aa0c825876fe796d8c1e9b8ab5336f5298c4a03307` (provider, model and every setting above) |
| Arms | `agents-1`: one worker runs Login, Search and Cart in that order with the whole trial budget. `agents-3`: three specialists, one per journey, run at the same time with a third of the budget each. |
| Trial budget | $0.60, 192 gateway actions, 1,536,000 input and 98,304 output tokens, 600 s. A width-one worker's later journeys get only what its earlier journeys left. These ceilings are set at the worker's own per-journey limits, so they are not expected to bind; a typical journey costs about $0.01 to $0.03. |
| Verification | The default verifier and signed gate with journey-oracle credit, a fresh browser per claim, a shop reset before each journey and each verification. Each worker has its own shop, database, artifacts and signing key. |
| Order | Seed `20261203`. Scenario order is shuffled per repetition and arm order per scenario (`src/evaluation/runner.py`). |
| Command | `scripts/run_model_eval.py`, with `--repetitions` chosen by the pilot rule below |

## Pilot and the number of repetitions

The earlier draft asked for at least ten repetitions. That would cost about $25 and is not approved.

1. **Dry run, no cost.** Run the full hidden manifest once with the provider mocked in-process (`--dry-run`). It must complete with every trial reliable and no budget-exceeded receipt. It checks plumbing only.
2. **Priced pilot.** One repetition of a public three-scenario manifest (two clean scenarios and `cart.total_ignores_quantity`, the defect the Cart plan was tuned on, so no held-out defect is seen early), through the paid worker, sharing the study's ledger and cap. Its results are not reported as evidence. Only its cost and any plumbing failure are recorded.
3. **Repetitions.** Let *c* be the pilot's mean cost per trial, including uncertain holds. Choose the largest *R* of 3, 2 or 1 with *R* × 42 × *c* × 1.25 ≤ $9.00 minus the pilot's spend. If even *R* = 1 doesn't fit, stop and report.

Nothing about the model, plans, limits, credit or analysis may change after the pilot. Only a plumbing bug may be fixed, and any such fix is reported as a deviation.

## Stopping and missing data

- No trial is rerun, and no trial is dropped.
- A journey that fails is reported by its reason. A worker with no completed journey is a behavioural failure, or a timeout if a journey timed out. A trial whose fixture fails is an infrastructure failure. All of them stay in the assigned denominators.
- If the run cap is reached, the remaining journeys are refused before sending and are reported as such. The run then finishes without spending more.
- The only other reason to stop is a plumbing bug. It is reported with the trials completed up to that point.

## Measures, per arm

- **Recall, journey-level:** detected defects over eligible defects, counting every attempted trial.
- **Verified false positives:** clean trials in which any finding was published.
- **Discrimination:** the share of completed journeys with at least one bug candidate, on journeys that hold the seeded defect versus journeys that hold none (clean scenarios, and the other two journeys of seeded scenarios). Under journey-level credit, a detector that always reports a bug would score full recall, so recall is read together with this pair of rates.
- **Per defect:** detections over trials for each of the 12 public defect names. Scenario identities are never printed.
- **Reliability:** trials that completed every assigned journey and scored, over attempted trials, with an exact one-sided 95% upper bound on the failure rate.
- **Latency and cost:** p50 and p95 trial seconds, settled and uncertain spend, and requests.

**Comparison:** matched seeded trials (the same scenario and repetition in both arms) are counted as found by both, by one arm only, or by neither. They are tested with an exact two-sided McNemar test on the discordant pairs at α = 0.05.

**Predictions, written before any paid trial:**
- Detection will not differ significantly between the arms: same model, same plans and a budget that doesn't bind.
- `agents-3` will have a lower median trial time, because its journeys run in parallel.
- `cart.total_ignores_quantity` will be found in most trials, because the Cart plan was tuned on it.
- There is no prediction for the other eleven defects.

**Claim audit:** after the run, the model's claims for each seeded defect are read, and each is judged on whether it describes that defect or something else. This is the coding agent's own reading, recorded as a judgement, not a measurement. It exists because journey-level credit can credit a claim about the wrong problem ([ATTRIBUTION_PROPOSAL.md](ATTRIBUTION_PROPOSAL.md)).

## Limits known in advance

- **Journey-level credit** gives a vague or wrong claim credit for any defect in the same journey. The discrimination rates and the claim audit are the checks on that.
- **The Cart plan was tuned on one Cart defect** during the 2026-12-03 demo runs. The Login and Search plans were not tuned on any seeded defect.
- **Small samples.** 21 scenarios and at most three repetitions give wide intervals, and only large differences can reach significance.
- **Fixed control vocabulary.** Both arms choose among the same human-written named controls, and some control names relate to defects (`search_mug_capitals`, `set_mug_quantity_negative`).
- **Not the isolated launch.** The worker process reads the key, nothing restricts its egress to OpenAI, and spend is metered by our rate card, not reconciled with OpenAI's records ([FIRST_MODEL_LAUNCH_READINESS.md](FIRST_MODEL_LAUNCH_READINESS.md)).
- **Not jointly signed off.** Waseem is away. Elad decides joint questions in his absence, and this design is open to Waseem's review. Widths five and seven stay out, as [PREREGISTRATION.md](PREREGISTRATION.md) requires a joint decision on them.
