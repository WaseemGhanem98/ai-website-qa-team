# Evaluation scoring

`benchmark/shop/scoring.py` scores gate reports against the hidden manifest. It is the piece #10's evaluation runner calls after each scenario. It is pure data: no browser, no network, no model. Workers never import it, and a test enforces that for the baseline detector.

## Inputs

- A manifest `Scenario` (id and seeded defects), loaded with `load_manifest` from outside the repository.
- The journeys the run actually executed in that scenario.
- The reports `ReportStore` saved for those jobs (the gate report plus `attempt` and `invalid_findings`).

## Matching rule (frozen)

A verified finding detects a seeded defect when its gate-assigned `oracle_id` equals that defect's catalog oracle. Findings are deduplicated by oracle within a scenario. A verified oracle with no active defect behind it is an incorrect report. A defect counts as eligible only when its journey was run. Unknown oracles, findings outside the scored journeys, and malformed reports raise `ScoringError` rather than being silently skipped.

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
