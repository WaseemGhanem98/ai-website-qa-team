# Evaluation scoring

`benchmark/shop/scoring.py` scores gate reports against the hidden manifest. It is the piece #10's evaluation runner calls after each scenario. It is pure data: no browser, no network, no model. Workers never import it, and a test enforces that for the baseline detector.

## Inputs

- A manifest `Scenario` (id and seeded defects), loaded with `load_manifest` from outside the repository.
- The journeys the run actually executed in that scenario.
- The reports `ReportStore` saved for those jobs (the gate report plus `attempt` and `invalid_findings`).

## Matching rule (frozen)

A verified finding detects a seeded defect when its gate-assigned `oracle_id` equals that defect's catalog oracle. Findings are deduplicated by oracle within a scenario. A verified oracle with no active defect behind it is an incorrect report. A defect counts as eligible only when its journey was run. Unknown oracles, findings outside the scored journeys, and malformed reports raise `ScoringError` rather than being silently skipped.

**Decoys.** A decoy property (`docs/VERIFICATION.md`) maps to a `decoy.<property>` oracle id that no seeded defect uses. A verified finding with a decoy oracle is an incorrect report for the decoy's journey:
- it's listed in `incorrect_oracles` and counted in `unique_reported`, so it lowers `post_gate_precision`;
- it's never in `detected`, so it can't raise recall;
- on a clean scenario it's a clean false positive;
- its journey is the one in its id, such as `cart` in `decoy.cart.prices_match_catalog`. That journey must be scored, and the finding must be filed under it, or scoring raises `journey_not_scored`.

Only the five listed decoy ids count. Any other id, including one that merely starts with `decoy.`, still raises `unknown_oracle`.

## Metrics (matching `EXPERIMENT_PLAN.md`)

| Field | Numerator / denominator |
|---|---|
| `recall` | `detected` / `eligible` |
| `post_gate_precision` | `correct_unique` / `unique_reported` |
| `clean_false_positive_rate` | `clean_with_false_positive` / `clean_scenarios` |
| `reproduction_rate` | `reproduced` / `candidates` (findings that reached the verifier) |

Each rate is `None` when its denominator is zero, and every numerator and denominator is reported. `invalid` counts findings rejected before verification (bad evidence references). They are kept apart from `candidates`.

## Open decision: claim attribution

`credit_basis` is `"journey_oracle"`. The verifier runs every oracle of the journey and credits the first one that fails. A claim that describes the wrong bug, or no bug, is still verified when the journey has some seeded defect. `tests/verification/test_verifier.py::test_unrelated_claim_is_not_credited_with_another_defect` reproduces this as a strict expected failure: a "total ignores quantity" claim on a shop seeded only with the double-discount bug is verified against the discount oracle.

With one defect per scenario, as `make_manifest` lays them out, this inflates recall: one vague finding per journey would score every seeded scenario. It must be settled before #10 freezes its numbers. Options:

1. **Replay binding.** An oracle counts only if it also fails when started from the candidate's replayed state, so the detector's own steps must lead to the bug.
2. **Claim matching by a judge model.** This is a paid call, so it needs provider, model and budget approval, and the judge becomes a new trust boundary.
3. **Keep journey-level credit, and report it as such.** Label recall "journey-level", and add a control arm that submits one fixed vague claim per journey, which gives the floor any detector gets for free.

The recommendation is 3 now (cheap, honest, unblocks #10) and 1 later. Changing the rule changes `credit_basis`, so old and new numbers cannot be mixed.

## Pilot: replay-bound assertions (`credit_basis: replay_assertion`)

This follows Waseem's design in `docs/ATTRIBUTION_PROPOSAL.md`. It sits beside the legacy path rather than replacing it.

- **Contract.** A candidate may carry an `Assertion`: a public property name plus the typed operands that property takes (`item`, `quantity`, or none). Every seeded defect in Login, Search and Cart has one public property; `docs/VERIFICATION.md` lists them. Five more are decoys that no seeded defect breaks. No oracle or defect id reaches the detector. The property-to-oracle mapping lives in `benchmark/shop/assertions.py`, on the trusted side.
- **Verifier.** `Verifier(credit_basis="replay_assertion", assertions=SHOP_ASSERTIONS)` resets the shop and replays the candidate's checked actions in a fresh context. It then probes that same page read-only. The probe never acts, so a failure that needs extra verifier actions earns nothing.
  - Credit is given only when the asserted property fails.
  - These cases are `inconclusive` with a reason, never credited:
    - a missing or unsupported assertion, or the wrong operands for its property;
    - replay divergence;
    - a replayed step the probes can't follow (`unmodeled_action`);
    - a subject that doesn't match the replayed state (`subject_not_found`, `subject_mismatch`);
    - an ambiguous state, which another defect could also explain;
    - a page the probe can't read, or a truncated observation.
  - The verdict signs the credit basis, exact assertion and candidate digest (identity, text, cited action IDs and evidence references).
- **Gate.** `Gate(signer, credit_basis=...)` publishes only verdicts of its own basis, whose signed assertion equals the candidate's.
- **Scoring.** Reports and scores carry `credit_basis`. `score_scenario(..., credit_basis=...)` rejects reports of another basis, and `summarize` rejects mixed bases.
- **Tests.** `tests/verification/test_replay_assertion.py` follows the proposal's acceptance table. The quantity claim against the discount-only seed gets no credit. Two active defects credit only the asserted one. The legacy strict xfail is unchanged.

The AI harness is offered each journey's public properties when `live_factory` is built with `credit_basis="replay_assertion"`, and commits every finding to one of them (`docs/VERIFICATION.md`, "What the harness is offered"). `run_model_eval --credit-basis replay_assertion` passes that option to its worker, builds each worker's verifier and gate on this basis with `SHOP_ASSERTIONS`, and the scorer rejects any report of the other basis (`scoring_rejected`). With `--isolated` the broker offers the same properties and applies the same checks. The original brokered Cart attempt and the Codex worker still offer only the Cart total property. No scored run should pass it before the decoy properties are in the catalog: until then each journey's offered list is exactly the behaviors that can be broken there. The verification service transfers it from the stored finding when configured for replay attribution. The default API and web quickstart, and every evaluation result recorded so far, use journey-level credit. Carts too long for the 1,500-character observation remain inconclusive. Elad reviews and decides pilot promotion and shared-contract changes.
