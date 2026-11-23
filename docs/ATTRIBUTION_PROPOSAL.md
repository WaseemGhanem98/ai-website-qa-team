# Bug attribution proposal

**For joint review by Elad and Waseem.** The existing verifier, gate, report and scorer retain their current behavior. Historical results keep `credit_basis: journey_oracle`.

## Observed behavior

The team agent's report tool selects an outcome and an evidence-bearing observation. `TeamAgentWorker` uses that observation as the candidate's claim. The candidate builder checks the screenshot, digest, job, attempt and cited gateway action range. The verifier replays the checked prefix and records replay status. It then resets the shop and runs each journey oracle in a fresh browser. The first failing oracle determines the signed verdict, even if the claim describes a different failure or the replay diverged. Gate authentication covers the verdict and candidate identity. The scorer matches the verdict's assigned oracle to the seeded defect, which measures credit for the journey, not attribution to the candidate.

The strict expected-failure test uses a Cart quantity-total claim on a fixture with only a double-discount defect. The verifier returns `reproduced` with `cart.discount_applied_once`. The fixed-vague-claim control earned 1/1 seeded credit and 0/1 clean false positives through the real gate. These results diagnose a shared attribution error. They do not estimate model quality.

```bash
uv run pytest -q -rx tests/verification/test_verifier.py::test_unrelated_claim_is_not_credited_with_another_defect tests/evaluation/test_vague_control.py
```

## Options

| Design | What earns credit | Tradeoff |
|---|---|---|
| Replay-bound public assertion | A candidate selects a public behavior assertion and typed operands. The independent verifier replays the cited action prefix in a reset session, then runs a read-only probe on that same state. Credit requires a matching failing assertion. | Deterministic and testable. Requires a versioned candidate/verdict contract and probes that work from replay state. Unsupported behaviors stay unresolved and the assertion vocabulary can focus the agent on known feature areas. |
| Blinded human adjudication | Two reviewers independently match the detector's stated expectation and evidence to a reproduced behavior with a frozen rubric, then resolve disagreements against a documented tie-break rule. | Handles novel free-form claims without a judge model. Slower and less repeatable. Report inter-rater agreement and keep this as a separate adjudicated series. |
| Existing journey-oracle credit | An intact candidate is credited when any oracle for its journey fails. Include the fixed-vague-claim control. | Cheap, useful for exercising the pipeline and comparing to the baseline. Does not support bug-level detector claims. |

## Recommended contract and tests

Pilot the replay-bound assertion on Cart. Use benchmark-public property names such as quantity-to-total consistency, canonical item and integer quantity operands, and the cited action range. No hidden defect or oracle identifiers go to the detector. The detector commits its assertion and evidence before verification. The verifier owns the allowlist, computes expected values, observes actual values in replay state and maps a supported assertion to the appropriate internal oracle. A fresh standalone oracle may characterize the fixture separately. It should provide no candidate credit. Replay alone only proves that steps could be repeated, since multiple properties can be broken in the resulting state.

Bind the policy version, canonical assertion, subject, result and evidence digest to the signed verdict and require the gate to match the exact candidate. Treat unknown assertions, missing evidence, replay divergence, ambiguous subjects and failed probes as unresolved or infrastructure failures, as appropriate. Keep verifier and candidate artifacts separate. Retain the strict expected failure for the legacy path. If jointly approved, add a separate policy and metric series with a new credit-basis identifier and its own denominators. The following tests define the proposed acceptance boundary.

| Fixture and candidate | Replay-bound expectation |
|---|---|
| Existing quantity-total claim against only the double-discount seed | No credit for the quantity assertion, even after successful replay |
| Fixed vague claim against the discount seed | No attribution without a supported public assertion |
| Quantity-total seed and an assertion that matches replayed item and quantity | One attributed failure with the exact matching signed verdict |
| Both defects active and the candidate proves only quantity inconsistency | Quantity credit only, regardless of oracle ordering |
| Quantity assertion points at a different item or succeeds only after the verifier performs extra actions | Unresolved |
| Replay diverges, evidence bytes or identity change, or verdict is altered/reused | No published attributed finding |
| Clean counterpart with the same actions and assertion | No verified finding |

Keep this pilot's public fixture separate from the hidden evaluation. Once the team freezes a matching rule, report candidate and post-gate denominators, infrastructure exclusions, and any unresolved cases. Never combine different credit bases in one estimate.
