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
- **Not the isolated launch.** The worker process reads the key, nothing restricts its egress to OpenAI, and spend is metered by our rate card. This study's spend was never reconciled with OpenAI's records ([USAGE_RECONCILIATION.md](USAGE_RECONCILIATION.md) says why) ([FIRST_MODEL_LAUNCH_READINESS.md](FIRST_MODEL_LAUNCH_READINESS.md)).
- **Not jointly signed off.** Waseem is away. Elad decides joint questions in his absence, and this design is open to Waseem's review. Widths five and seven stay out, as [PREREGISTRATION.md](PREREGISTRATION.md) requires a joint decision on them.

## Results

Run `cd44cce4903941c5887f3f8170d9b729`, 2026-12-03 09:50–10:46 EST, on macOS, at `47cb357`.
- Manifest sha256 `f1fb1e8c…a284e`, configuration fingerprint `06469ec1…3307`, mode `live_model`, seed `20261203`, three repetitions.
- All 126 trials ran, and none was dropped or rerun.
- The aggregate is in [results/model-eval-hidden.json](results/model-eval-hidden.json). Trial receipts and claims stay private.

| Measure | One agent (`agents-1`) | Three specialists (`agents-3`) |
|---|---|---|
| Seeded defects detected (journey-level recall) | 24/36 (67%) | 26/36 (72%) |
| Post-gate precision (published findings with the right oracle) | 24/25 (0.96) | 26/26 (1.00) |
| Clean trials with a verified false positive | 0/27 | 0/27 |
| Bug candidate raised on journeys holding the seeded defect | 25/36 (69%) | 26/35 (74%) |
| Bug candidate raised on journeys holding no seeded defect | 3/149 (2%) | 2/146 (1%) |
| Candidates the verifier reproduced | 25/28 | 26/28 |
| Reliable trials (every assigned journey completed and scored) | 59/63 (94%) | 55/63 (87%) |
| Failure rate, exact one-sided 95% upper bound | 0.139 | 0.217 |
| Journeys that failed | 4: `invalid_report_evidence` 3, `malformed_provider_response` 1 | 8: `invalid_report_evidence` 3, `malformed_provider_response` 5 |
| Infrastructure failures | 0 | 0 |
| Median / 95th percentile trial time | 32.6 s / 41.2 s | 17.0 s / 20.3 s |
| Model requests | 1,770 | 1,769 |
| Spend at our rate card, settled + uncertain | $2.75 + $0.04 | $2.73 + $0.21 |

**Matched comparison.** Of the 36 matched seeded pairs:
- 22 were found by both arms;
- 2 by one agent only;
- 4 by the specialists only;
- 8 by neither.

Exact McNemar p = 0.69. There is no detectable difference in detection between the arms.

| Defect | One agent | Three specialists | Scripted reference |
|---|---|---|---|
| `cart.total_ignores_quantity` (the Cart plan was tuned on it) | 3/3 | 3/3 | found |
| `cart.negative_quantity_accepted` | 3/3 | 3/3 | found |
| `cart.not_persisted` | 3/3 | 3/3 | found |
| `cart.remove_wrong_item` | 3/3 | 2/3 | found |
| `cart.discount_applied_twice` | 1/3 | 0/3 | missed |
| `login.valid_rejected` | 3/3 | 3/3 | found |
| `login.wrong_password_accepted` | 0/3 | 3/3 | found |
| `login.logout_keeps_session` | 0/3 | 0/3 | found |
| `search.empty_query_error` | 3/3 | 3/3 | found |
| `search.no_results_message_missing` | 3/3 | 3/3 | found |
| `search.case_sensitive` | 2/3 | 3/3 | found |
| `search.drops_last_result` | 0/3 | 0/3 | missed |

**Predictions.**
- Detection did not differ significantly: held.
- The specialists' median trial time was lower, 17.0 s against 32.6 s: held.
- `cart.total_ignores_quantity` was found in 6 of 6 trials: held.

**What it shows.**
- **The model discriminates; it doesn't just report everything.** It raised a candidate on 69–74% of journeys holding the seeded defect, against 1–2% of journeys holding none. So journey-level recall here is not mostly credit inflation, the risk this design was built to check.
- **Held-out detection.** On the eleven defects the plans were never tuned on, one agent found seven in at least two of three trials, and the specialists found eight. Neither arm reliably found `discount_applied_twice` (1/3 and 0/3), `logout_keeps_session` or `drops_last_result` (0/3 each). The scripted reference also misses the first and last of these.
- **The verifier did its job.** No finding was published on a clean shop. Each of the five candidates raised on journeys without a seeded defect was rejected. Two cited the home page, and two cited a cart that correctly refused an invalid quantity. One was raised in the Cart journey on a search page where a seeded Search defect had broken the "find" step: a real symptom, reported against the wrong journey.
- **Specialization buys time, not detection, at this budget.** The budget did not bind: the most expensive trial was well under its $0.60 cap. Splitting the work therefore changed wall time but not what was found.
- **Reliability is decent, not perfect.** Every unreliable trial was a journey the model itself failed. Six times it cited an action with no evidence, which the harness refuses. Six times our strict decoder refused the provider's reply (a reply that was not a single completed function call). Each of those six left its $0.042 hold counted as uncertain, as designed. Six refused replies out of 3,539 requests is 0.17%.
- **One defect split the arms.** `login.wrong_password_accepted` was found in 0/3 one-agent trials and 3/3 specialist trials. In the one-agent trials, Login completed and the model reported a pass each time. The model's inputs are identical in both arms (the budget never reaches its prompt), and three trials per arm can't separate this from chance (p = 0.25 for that defect alone, one of twelve compared). It is an observation, not a finding.

**Claim audit.** The harness's report tool takes an outcome and an action number, not prose, so each "claim" is the page observation the model cited as evidence. I read the cited page for each of the 50 credited detections and the 5 rejected candidates; the judgments are mine, not a measurement. Results:
- **38 of 50 credited detections cite a page that plainly shows the seeded defect.**
  - Totals of -$5.50 after a negative quantity.
  - An `Internal Server Error` on an empty search.
  - "Signed in as qa-user" after a wrong password.
  - "No products found for 'mug'".
  - A Cart total that ignores the quantity.
  - The login error after valid credentials.
  - A no-match search with no message.
- **11 cite the same cart, holding only the Notebook at $6.50** (6 for `cart.not_persisted`, 5 for `cart.remove_wrong_item`). A mug that should be there is missing, the symptom of both defects, but the cited page alone can't tell which action caused it.
- **1 does not show its defect.** The one `discount_applied_twice` credit cites a cart at Subtotal $24.00 and Total $24.00, with no discount applied. It was credited only because the journey's oracle failed in the verifier's fresh browser. That is journey-level credit at work.
- **1 published finding carries the wrong label.** On a `search.drops_last_result` shop, the model cited "No products found for 'Ceramic'": the only match was dropped, which is a real symptom. The verifier credited it to `search.case_insensitive_match`, the first oracle in the journey to fail, so the scorer counted it as incorrect. That is the 24/25 precision.

**Spend.** This study cost $5.74 by our rate card ($5.49 settled, $0.25 in uncertain holds), and the pilot $0.26. With the earlier live runs, the total for the project is **$6.26** of the approved $10.

The pilot and the study together settled 4,666,920 input and 216,149 output tokens. That is about $4.47 at OpenAI's list price, so the rate card overstates spend by about a third, as intended.

**Deviations from the preregistration.**
1. The dry-run criterion "every trial reliable" was not met: 20 of 21 per arm. The cause was the scripted mock, not the plumbing (see the development log). Nothing was changed.
2. The claim audit reads cited observations, because the harness has no free-text claim.
3. Post-gate precision and the reproduction rate are reported from the runner's own summary, though the preregistration didn't list them.
4. Mapping trials back to scenarios for the paragraph on unreliable trials used the runner's reproducible order: seed `20261203`, replayed on the trusted side.

**Limits of these results.** The limits listed in advance still apply: journey-level credit, a Cart plan tuned on one defect, small samples, a fixed control vocabulary, and a path that is not the isolated launch. Three repetitions on 21 scenarios can show large effects only. The model ran with its default sampling, so another run would differ in detail.

**Later.** Widths five and seven were run afterwards with rotating specialists, on the same manifest, plans and trial budget in dollars: [MODEL_EVALUATION_WIDE.md](MODEL_EVALUATION_WIDE.md).
