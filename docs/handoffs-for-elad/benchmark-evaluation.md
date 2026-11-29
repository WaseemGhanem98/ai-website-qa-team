# Benchmark and evaluation scoring

**Goal.** Keep the hidden manifest with the trusted evaluator, execute independent trials with matched aggregate caps, report failures and missing costs, and retain comparable denominators. Elad owns shop, hidden fixtures and scoring. Waseem owns runner and worker allocation. Credit basis and statistical policy are a **Joint Decision**.

**Starting branch.** Review `integration/round2-offline`, then #56 `eval/baseline-runner` at `ca49453` layered on #50 `520065f`. #56 stays out of the draft. GitHub reports overlapping changes with the updated #50 base. #53 supplies the explicit scripted label, and #51 supplies the three-journey supervision baseline.

| State | Evidence |
|---|---|
| **Done and verified** | The public reference verification reproduced 10/12 seeded scenarios, 0/9 clean false positives and 21/21 reliable trials. Width-one and width-three scripted smoke use matched aggregate action/time/token/cost budgets and fresh shop, DB, artifacts, reset and verifier per worker. |
| **Implemented but awaiting integration/review** | #56's committed private aggregate records 210/210 reliable trials, 10/12 detected in each repetition, 0/9 clean false positives and zero spend. This is Elad's result. The public run is independently observed. |
| **Confirmed missing or failing** | #56 pairs private scenario-order entries with sorted internal trial filenames and scores separately from the runner. This confirmed coupling risks drift. A wrong aggregate has not been demonstrated. Neither arm is evidence of real-model performance. |
| **Blocked by a joint decision** | Width-five and width-seven allocation, trial policy freeze, public control vocabulary, rerun policy and whether assertion credit is a separate formal condition. |

## Source and checks

- `benchmark/shop/manifest.py` `load_manifest`, `manifest_hash`; `benchmark/shop/scoring.py` `score_scenario`, `summarize`; `src/evaluation/runner.py` `run_experiment`, `TrialVerdict`, `WorkerAssignment`; `src/evaluation/shop_session.py` `baseline_shop`, `scripted_shop`; `docs/PREREGISTRATION.md`.
- On the assembled candidate run `uv run pytest -q tests/evaluation tests/benchmark/test_scoring.py`. On #56 run `uv run pytest -q tests/evaluation/test_run_baseline.py`.
- For public reproduction create an outside-checkout scratch directory with `mktemp -d`, then pass its paths to `uv run python -m scripts.make_manifest … --seed 17` and `uv run python -m scripts.run_baseline … --repetitions 1 --seed 17`. The latter command is in #56. Record hashes and aggregate counts. Use the candidate's `test_real_shop_width_three_scripted_team_plumbing` for public matched seeded and clean cases. Never copy the private manifest or label-bearing raw receipts into Git.
- In #56, inspect `scripts/run_baseline.py:_summary` for the ordered glob, and `_observing` for duplicate scoring. Design a test that drives an unscored/infrastructure trial through `on_trial` after deliberately changing artifact names in a fixture without altering the verdict. The aggregate should track the verdict and attempted denominator.

## In order

1. Agree on #50's optional trusted `on_trial(TrialVerdict)` as the #56 adapter and move scenario aggregation to that callback. Test failures, delayed observations and excluded scores before repinning reference results.
2. Keep manifest/oracles in trusted setup and verifier. Keep scripted receipt provenance end to end. Report intentional budget rejection and missing usage separately. Include all assigned eligible cases in headline recall; publish completed-only recall and clean/scored coverage separately with their denominators. Report rates with missing denominator as undefined.
3. Keep journey-oracle and assertion-bound counts in distinct outputs. Reject mixed credit and preserve historical scoring. Use at least ten repetitions per agreed scenario and condition when frozen.
4. Ask Waseem to choose jointly whether wider runs rotate repeated journey assignments, split within-journey public objectives, or change the experimental condition with course approval. Review deduplication and per-slot cap fairness before allowing wider runs.

**Do not modify** hidden manifests, historical receipts, the signed gate or credit defaults during this task. No width-five or width-seven execution and no provider use before separate approval.

**Done means** scores can be reproduced from a frozen manifest hash and a private trusted callback, refusal and missing data survive reporting, and all numbers carry the correct scripted provenance and credit basis. Both owners review the experimental interpretation.

**Focused agent task.** On an authorized #56 review branch, test callback adaptation and honest missing-data handling. Post the public aggregate and joint freeze checklist without exposing hidden labels.

## Shared deadline follow-up

The Waseem follow-up makes fixture setup and detector execution consume one absolute trial deadline. On expiry the typed verdict has no score, the worker usage observation is missing, and assigned eligible cases remain in their denominator. Cleanup still runs. When adapting #56 to `on_trial`, add a setup-plus-worker expiry case to confirm it does not become a completed or clean observation. Review the balanced wider-arm proposal in `docs/PREREGISTRATION.md`; wider runs await both owners.
