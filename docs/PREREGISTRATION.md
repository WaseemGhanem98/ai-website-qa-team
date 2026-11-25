# Matched evaluation preregistration draft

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

The matched 3-, 5- and 7-agent real-shop experiments still need the approved specialist allocation and scripted harness integration. Freeze the final commit, manifest hash, attribution basis, numeric budgets and provider permissions jointly before any formal study.

## Round 2 worker allocation proposal

The offline plumbing condition uses three specialists, one each for Login, Search and Cart. It requires #53's scripted worker and exact result provenance. Width one covers the same three journeys sequentially with the same aggregate caps. This diagnostic uses isolated fixtures per worker, a shared deadline and journey-oracle credit. Its receipts say “scripted, knows expected values”. The replay-bound Cart pilot is a separate attribution condition.

Widths five and seven are unfrozen. Options are repeated seeded workers, fixed within-journey objectives, or a redefined condition approved by the team and instructor if it changes the course spec. Recommend a preregistered rotation of additional workers across journeys with unique deterministic seeds, fixed budgets and explicit deduplication, subject to agreeing that repetition is the experimental question. Fixed within-journey objectives would instead measure specialization and need a reviewed public task taxonomy. Do not pool those questions or treat repeated candidates as independent trial observations. Freeze allocation, rotation, report deduplication and denominator before collecting any formal observations. #51 still supports only three distinct journeys and the real scripted specialist policy rejects five and seven.

Elad's #56 reports 10/12 seeded scenarios detected on each repetition, 0/9 clean false-positive scenarios, 210/210 reliable trials and zero model cost. The checked-in aggregate identifies itself as a benchmark-aware scripted reference. Keep it separate from the width diagnostic and future agent runs. For joint review, replace the filename-order coupling with #50's optional trusted `on_trial(TrialVerdict)` callback. Its typed outcome includes the final runner reliability, score and private scenario identity for trusted aggregation. Never serialize the callback payload as a public artifact. Count a rejected verdict as unscored while retaining attempted and missing-data counts.
