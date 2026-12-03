# Matched evaluation preregistration draft

> **2026-12-03.** The real-model comparison of widths one and three was preregistered and run separately, within Elad's approved budget. See [MODEL_EVALUATION.md](MODEL_EVALUATION.md). Widths five and seven were run later the same day with rotating specialists ([MODEL_EVALUATION_WIDE.md](MODEL_EVALUATION_WIDE.md)). That study lists where it departs from the wide-arm recommendation below. This draft and its scripted reference are unchanged.

**Joint sign-off pending. Offline checks only.** No paid trials were run. The programmatic `src.evaluation.shop_session.baseline_shop(scratch)` prepares real isolated localhost shop instances for the deterministic comparison arm.

| Parameter | Draft |
|---|---|
| Benchmark | Freeze the reviewed candidate commit and SHA-256 of the authorized hidden manifest before data collection. Current engineering work started from #44 at `389bff7d06c067575473934585d2f894bd1375ab`. Elad supplies the private manifest hash at freeze. Never copy the manifest into Git. |
| Arms | Matched 1, 3, 5 and 7-agent conditions. Report the no-model deterministic baseline separately. Fix one model snapshot, configuration, public control vocabulary and evaluation policy before comparison. |
| Trials | At least 10 independent repetitions per scenario and condition, with a preregistered seed and a reproducible shuffled order. Keep scenario identity on the trusted side. Match arms by the runner's run-local match group. |
| Budget | Identical aggregate action, input-token, output-token and cost caps per trial, with integer shares across workers, and a common deadline. Freeze numerical limits after offline calibration and before collecting results. No extra budget for retries. |
| Independence | Fresh shop, database and artifact roots for each baseline worker. Reset through the trusted admin port before detector jobs and during verification. Keep verifier evidence separate from detector evidence. |
| Missing data | Assigned eligible cases remain in the headline recall denominator. Conditional completed-only recall is reported separately. Avoid treating infrastructure failures, unobserved usage, or screened-out actions as clean passes. |
| Attribution | **Joint decision pending.** The deterministic baseline currently uses journey-level credit. Keep it separate from replay-bound Cart credit and retain the strict legacy expected failure. |
| Decision rules | Report metric numerators and denominators, zero-denominator outcomes, infrastructure errors, completion, known cost and uncertain usage. Label scripted/mock results as engineering evidence. |

## Verified public engineering check

`uv run --offline --no-sync pytest -q tests/evaluation/test_shop_session.py` runs one public clean Cart scenario and one public seeded Cart scenario at width one. The deterministic baseline detected **1/1 eligible** and produced **0/1 clean false positives**. It incurred zero model spend. This identifies a functioning comparison arm and reset/evidence path. It is a two-case public check, with no claim about hidden-set or model performance.

The matched width-one and width-three real-shop scripted diagnostic has run on public clean and seeded fixtures. Widths five and seven await a jointly approved allocation. Freeze the final commit, manifest hash, attribution basis, numeric budgets and provider permissions jointly before any formal study.

## Scripted reference on the hidden manifest (2026-11-25, not frozen)

`uv run python -m scripts.run_baseline <hidden manifest> <private output> --repetitions 10` ran the deterministic detector through the real shop, verifier, signed gate and scorer. That was one worker, all three journeys, and every scenario. The design is in [designs/scripted-reference-runner.md](designs/scripted-reference-runner.md). The summary is [results/scripted-reference-hidden.json](results/scripted-reference-hidden.json).

| | Result |
|---|---|
| Manifest sha256 | `f1fb1e8c7d8d74a536f739461cdc71f8275e4262217ddb74852b6f5aaf2a284e` (21 scenarios: 12 seeded, 9 clean) |
| Seeded scenarios detected in every repetition | 10 / 12 |
| Clean scenarios with any false positive | 0 / 9 |
| Scenarios identical across all 10 repetitions | 21 / 21 |
| Reliable trials | 210 / 210 (one-sided 95% Clopper-Pearson flake bound 0.0142) |
| Cost | 0 µUSD, no model |

This is a **scripted reference, labeled benchmark-aware with journey-level credit**. The detector's sequences were tuned against these pages, so it is not a lower bound for agents. Repetitions measure harness reliability, not detection: the detector is deterministic. A public twin made with the same layout (`--seed 20261124`, sha256 `9d5b893a…f7f09`) gave identical counts first, against an expectation logged before it ran. The numbers stay unfrozen until the attribution decision and joint sign-off.

## Round 2 worker allocation proposal

The offline plumbing condition uses three specialists, one each for Login, Search and Cart. It requires #53's scripted worker and exact result provenance. Width one covers the same three journeys sequentially with the same aggregate caps. This diagnostic uses isolated fixtures per worker, a shared deadline and journey-oracle credit. Its receipts say “scripted, knows expected values”. The replay-bound Cart pilot is a separate attribution condition.

Widths five and seven are unfrozen. Options are repeated seeded workers, fixed within-journey objectives, or a redefined condition approved by the team and instructor if it changes the course spec. Recommend a preregistered rotation of additional workers across journeys with unique deterministic seeds, fixed budgets and explicit deduplication, subject to agreeing that repetition is the experimental question. Fixed within-journey objectives would instead measure specialization and need a reviewed public task taxonomy. Do not pool those questions or treat repeated candidates as independent trial observations. Freeze allocation, rotation, report deduplication and denominator before collecting any formal observations. #51 still supports only three distinct journeys and the real scripted specialist policy rejects five and seven.

Elad's #56 reports 10/12 seeded scenarios detected on each repetition, 0/9 clean false-positive scenarios, 210/210 reliable trials and zero model cost. The checked-in aggregate identifies itself as a benchmark-aware scripted reference. Keep it separate from the width diagnostic and future agent runs. For joint review, replace the filename-order coupling with #50's optional trusted `on_trial(TrialVerdict)` callback. Its typed outcome includes the final runner reliability, score and private scenario identity for trusted aggregation. Never serialize the callback payload as a public artifact. Count a rejected verdict as unscored while retaining attempted and missing-data counts.

## Wide-arm allocation recommendation for joint review

Use a balanced rotation only if the research question is repeated independent coverage. Assign three distinct base journeys and distribute the extra slots over Login, Search and Cart with count vectors 2/2/1 at width five and 3/2/2 at width seven. Rotate which journey receives extra allocation by the trusted match-group ordinal, independent of hidden labels. For a complete balance, use a multiple-of-three number of repetitions and at least ten (proposed twelve). Keep the existing unique per-slot seed derivation and publish the layout rule, seed and order before running. Split one aggregate action, token and cost vector among slots using the existing quotient/remainder rule. Rotate slot/journey ordering with the layout so budget remainders do not systematically favor one journey. Use one absolute trial deadline for setup plus detector execution; cleanup is awaited separately to preserve process and fixture isolation.

If the research question is within-journey specialization, split only predeclared public objectives and test they have comparable action access. This needs additional fixture and attribution design. A third option is to retain only widths one/three for this demo and explicitly defer the wider question. Do not treat repeated candidates or partially scorable trials as independent measurements. Deduplicate per scenario and matched trial under the selected credit basis. Preserve assigned recall, conditional completed recall, clean and reliable denominators, and unavailable usage separately. Both owners must choose the layout, failure treatment and report policy before any 5/7 results are collected.
