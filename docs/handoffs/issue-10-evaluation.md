# #10: Matched single/multi evaluation runner

Read [README.md](README.md) first. It has the rules, the branch to start from and the open decisions.

## Goal (from the issue)

> Independent trials, matched aggregate budgets, hidden labels unavailable to workers, all requested metrics and failed runs exported.

The plan is `docs/EXPERIMENT_PLAN.md`. The instructor accepted 1, 3, 5 and 7 agents under equal budgets, with at least 10 trials per condition per scenario (`docs/INSTRUCTOR_APPROVAL.md`, question 5).

## What exists (at `389bff7`)

- **`src/evaluation/runner.py`: `run_experiment(Experiment(...), prepare, output_root)`.**
  - `Experiment` has the manifest path, journeys, repetitions, seed, `Budget`, provider and model labels, configuration, and `Arms(widths=(1, 3, 5, 7), vague_control=False)`.
  - `prepare(scenario)` is a trusted async context manager that yields an `Executor`, which takes a `WorkerAssignment` (trial, slot, seed, journeys, budget share, `fixed_claim`) and returns a `WorkerReceipt`.
  - The runner randomizes order reproducibly, splits budgets by integer division, shares one deadline, and writes receipts with a manifest hash, never its contents.
  - `docs/OFFLINE_EVALUATION_RUNNER.md` describes it.
- **Scorer (Elad's, #27).** `benchmark/shop/scoring.py`: `score_scenario` and `summarize`. They report recall, post-gate precision, clean false-positive rate and reproduction rate, each with numerator and denominator, and `None` when a denominator is 0. `docs/EVALUATION_SCORING.md` describes them.
- **Hidden manifest (Elad's).** `uv run python -m scripts.make_manifest ~/qa-private/manifest.json` writes 9 clean and 12 single-defect scenarios. `load_manifest` refuses paths inside the repo.
- **Tests.** `tests/evaluation/test_runner.py` and `test_vague_control.py` (8 tests). They use synthetic fixture sessions and mock reports, except one sandboxed loopback case with scripted Cart actions and the real verifier.

## Start here

**Read first:** `docs/EXPERIMENT_PLAN.md`, `docs/OFFLINE_EVALUATION_RUNNER.md`, `docs/EVALUATION_SCORING.md`, `src/evaluation/runner.py`, `benchmark/shop/scoring.py`, `scripts/demo_pipeline.py`, `tests/evaluation/test_vague_control.py`.

**Interfaces you'll use:**

```python
# src/evaluation/runner.py
Experiment(manifest: Path, journeys: tuple[Journey, ...], repetitions: int (1-100), seed: int,
           budget: Budget, provider: str, model: str, configuration: Mapping, arms=Arms())
Arms(widths=(1, 3, 5, 7), vague_control=False)
type Executor = Callable[[WorkerAssignment], Awaitable[WorkerReceipt]]
type Prepare  = Callable[[Scenario], AbstractAsyncContextManager[Executor]]
await run_experiment(experiment, prepare, output_root) -> dict

# Elad's verifier, as tests/integration/test_pipeline.py::verify builds it
Verifier(scope=Scope(origin=site), detector_artifacts=..., verifier_artifacts=..., secrets=SECRETS,
         oracles=SHOP_ORACLES, reset=<async POST {admin}/reset>, signer=VerdictSigner.generate())
Gate(signer).publish(job_id_hex, [candidate], [verdict])

# benchmark/shop/app.py
create_shop(defects: frozenset[str]) -> Benchmark   # .app and .admin; serve with tests.conftest.benchmark_server
```

**Focused tests:**

```bash
uv run pytest -q tests/evaluation tests/benchmark/test_scoring.py tests/verification
```

**Pitfalls:**
- `benchmark.shop.oracles`, `SHOP_ORACLES` and `create_shop` are hidden knowledge. Only the trusted `prepare` side may import them, never a worker module. The import guard tests enforce this for the detector. Add the same guard for anything new on the worker side.
- `load_manifest` refuses paths inside the repository. Keep the manifest in `~/qa-private/` and pass it as an argument.
- Without a reset, state leaks between the detector's run and the verifier's replay. Always build the offline verifier with `reset=`.
- Each trial starts browsers. Keep CI trials small (one scenario, one repetition) and run the full matrix locally.

## Round 2 (2026-11-25): continue on #50

Work on [#50](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/50), branch `milestone/10-shop-evaluation`, from `10c993a`. The Round 1 tasks it finished are ticked below. Elad reviewed it at `10c993a`. The review is a comment on the PR, and the confirmed findings are the tasks here. Use the gstack loop for each task (README, "Test-first with gstack"), and record in the dev log which skill ran.

- [ ] **Review #56 before anything else on this branch.** Elad's [#56](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/56) targets your branch. It runs the baseline task (Round 1, task 2) on the hidden manifest: 10 of 12 seeded scenarios found in every one of 10 repetitions, 0 of 9 clean scenarios with a false positive, 210 of 210 trials reliable, zero cost. It's labeled a **scripted reference**, not a floor, and isn't frozen. One coupling needs your call: `scripts/run_baseline.py` reads the runner's `trial-{run_id}-NNNNNN.json` files and their `reliable` flag to line its scores up with the runner's verdicts. If you'd rather `run_experiment` return per-trial verdicts in its result, add that test-first and say so on #56. Elad will switch. Waseem decides whether #56 merges. An agent doesn't.
- [ ] **Write down how 5 and 7 workers map onto 3 journeys (joint decision).** `submit_specialists` (#51) takes one to three distinct journeys, so widths 5 and 7 have more workers than journeys. Add an open item to `docs/PREREGISTRATION.md` with the options:
  - repeated journeys with different seeds;
  - objectives split within a journey;
  - a redefined condition.

  Give a recommendation and raise it on the PR. Don't pick one alone (README, decision 8).
- [ ] **Multi-worker arms, offline.** After #53 carries the "scripted, knows expected values" label into receipts (#3 brief, Round 2), run width 3 with the scripted team worker. Run 5 and 7 once the width rule is agreed. Test first, with one scenario and one repetition in CI. The receipts must say the numbers measure plumbing, not agents.
- [ ] **Nit: keep the pipeline demo independent of #10.** `scripts/demo_pipeline.py` imports `serve_loopback` from `src.evaluation.shop_session`, which also loads the oracles and the manifest code. Move `serve_loopback` into a small shared module both can import. Add a test that importing `scripts.demo_pipeline` loads no `src.evaluation` module.

## Round 1 tasks (written at `389bff7`)

- [x] **A real `prepare` for the shop.** Done in #50 (`src/evaluation/shop_session.py`). Write `src/evaluation/shop_session.py` (the name is up to you). It is a trusted context manager that, per trial:
  - starts `create_shop(frozenset(scenario.defects))` on free loopback ports;
  - yields an executor that runs the assigned worker through the gateway;
  - submits candidates to a `Verifier` constructed **with a real reset** (as `scripts/demo_pipeline.py` does; the API's verifier deliberately doesn't reset);
  - returns the gate's reports in the receipt;
  - tears everything down.

  Test first: one clean and one seeded scenario, with one repetition and width 1, gives 0/1 clean false positives and 1/1 recall.
- [x] **A baseline arm that needs no model.** Done in Elad's #56 (`scripts/run_baseline.py`). The result is labeled a scripted reference and isn't frozen. `benchmark.shop.detector:baseline_factory` finds 10 of the 12 seeded defects and has 0 false positives on the clean shop (tests pin `search.drops_last_result` and `cart.discount_applied_twice` as missed). Run it as the floor or control arm through the real `prepare`, and commit the receipt summary as **deterministic baseline numbers, not agent results**.
- [ ] **Multi-worker arms.** Moved to Round 2. Widths 3, 5 and 7 need the specialist fan-out from #6. Until a model is approved, exercise them with the scripted team agent from #3. The numbers measure the plumbing, and the receipt must say so.
- [x] **Preregistration.** Draft in #50. The width rule (Round 2) and attribution are still open. Before any paid trial, write `docs/PREREGISTRATION.md`:
  - frozen benchmark commit and manifest hash;
  - arms and per-trial budget;
  - matching and missing-data rules;
  - trial count;
  - which recall is reported (journey-level, or assertion-bound per #34).

  The attribution choice is a **joint decision** (README, decision 1). Leave it as an explicit open item if it's still open.

## Don't

- Don't let a worker import `benchmark.shop.oracles`, `.defects`, `.manifest`, `.scoring` or `.app`, or read the manifest. Only the trusted `prepare` side may.
- Don't commit the manifest, its path or per-defect labels. Put only `manifest_hash` in receipts.
- Don't run paid trials, or present scripted or baseline numbers as agent results.
- Don't change the scorer or the strict attribution xfail (`test_unrelated_claim_is_not_credited_with_another_defect`) without Elad.

## Done means

A real-shop offline experiment runs end to end with the baseline arm and produces receipts and a summary with denominators. The preregistration draft is up for joint review. The four checks pass with red and green runs logged.
