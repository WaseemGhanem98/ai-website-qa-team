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

## What's left

- [ ] **A real `prepare` for the shop.** Write `src/evaluation/shop_session.py` (the name is up to you). It is a trusted context manager that, per trial:
  - starts `create_shop(frozenset(scenario.defects))` on free loopback ports;
  - yields an executor that runs the assigned worker through the gateway;
  - submits candidates to a `Verifier` constructed **with a real reset** (as `scripts/demo_pipeline.py` does; the API's verifier deliberately doesn't reset);
  - returns the gate's reports in the receipt;
  - tears everything down.

  Test first: one clean and one seeded scenario, with one repetition and width 1, gives 0/1 clean false positives and 1/1 recall.
- [ ] **A baseline arm that needs no model.** `benchmark.shop.detector:baseline_factory` finds 10 of the 12 seeded defects and has 0 false positives on the clean shop (tests pin `search.drops_last_result` and `cart.discount_applied_twice` as missed). Run it as the floor or control arm through the real `prepare`, and commit the receipt summary as **deterministic baseline numbers, not agent results**.
- [ ] **Multi-worker arms.** Widths 3, 5 and 7 need the specialist fan-out from #6. Until a model is approved, exercise them with the scripted team agent from #3. The numbers measure the plumbing, and the receipt must say so.
- [ ] **Preregistration.** Before any paid trial, write `docs/PREREGISTRATION.md`:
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
