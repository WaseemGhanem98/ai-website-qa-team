# Verifier, signed gate and attribution

**Goal.** A specific supported Cart assertion earns credit only when trusted replay independently reproduces it. Missing, unrelated, vague, stale or rejected evidence must remain visible without publishing a finding. Elad owns verifier/report/scorer behavior. Assertion schema, proof policy, scoring policy and state isolation are a **Joint Decision**.

**Starting branch.** Review `integration/round2-offline` and the #44 baseline. #34's Cart pilot and #41's rejected-claims UI were already replayed by #40/#44. Use #34 and #41 as provenance for review. #46's unique presentation changes are in the draft. #48's new verifier assertions remain a separate review delta.

| State | Evidence |
|---|---|
| **Done and verified** | Attempt-bound evidence and digest validation, independent replay, signature and gate checks, rejection versus unresolved display, related Cart assertion and clean/unrelated controls. |
| **Implemented but awaiting integration/review** | Cart assertion-bound pilot, optional assertion passed through the Control Plane and isolated mock Cart route, and the composed #46 report labels. |
| **Confirmed missing or failing** | Historical journey-oracle mode still can credit an unrelated defect in the same journey. The strict expected failure names and demonstrates this limitation. Assertion coverage beyond the Cart pilot is absent. |
| **Blocked by a joint decision** | Default credit basis, ownership of `Assertion`, semantics for multiple findings and ADR-011 state isolation. |

## Source and checks

- `src/verification/candidates.py` `candidate_from_evidence`; `src/verification/verifier.py` `Verifier.verify`, `VerdictSigner`; `src/verification/gate.py` `Gate.publish`; `src/verification/service.py` `VerificationService.run_once`; `src/verification/models.py`; `src/control_plane/models.py`; `src/reporting/report.py` `build_report`; `benchmark/shop/scoring.py` `score_scenario`, `summarize`.
- `uv run pytest -q -ra tests/verification tests/benchmark/test_scoring.py tests/control_plane/test_release_boundaries.py`.
- Show the historical limit with `uv run pytest -q -rx tests/verification/test_verifier.py -k unrelated_claim`. It must remain XFAIL. On the same checkout, `uv run pytest -q tests/verification/test_replay_assertion.py` proves unrelated discount, vague claims, divergence, clean replay, signature and assertion-binding behavior. Add the namespace Cart test when running on the presentation host.
- Compare a rejected evidence report with a nonreproduced report and raw detector section in `tests/frontend/test_web.py`. The absence of a finding does not imply the site was clean after evidence was rejected.

## In order

1. Reconcile #48's rejection-reason assertions with the gate and #44's rejection display. Preserve existing regressions for swapped assertion, candidate mismatch, foreign credit basis and digest mismatch.
2. Ask Waseem to sign off ownership and exact policy/identity/evidence bindings. If either owner wants a schema change, write compatibility tests for stored historical receipts before altering it.
3. Freeze the two reporting bases and denominators before the formal evaluation. Use the public Cart tests to exercise pilot scope. Keep legacy journey-oracle numbers labeled and the known expected failure intact.
4. Review ADR-011 with Waseem. Offline evaluation explicitly resets fresh fixture instances. The shared web API relies on fresh browser contexts; adding a global reset during active jobs would change this trust boundary.

**Do not modify** the HMAC key path, signed-verdict checks, ledger scope, cross-tenant evidence ownership, public oracle exposure or historical metric interpretation without joint approval. Hidden data stays with the trusted verifier and scorer.

**Done means** the team can reproduce and explain the claimed guarantees, the unchanged historical limitation, and the new pilot's scope. Elad reviews semantics and display. Waseem reviews assignment, lifecycle, and contract bindings.

**Focused agent task.** Start with #48's verifier assertions and the named suites. Confirm test mutations detect the targeted changes, then propose exact contract decisions for both humans.
