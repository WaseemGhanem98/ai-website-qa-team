# Final demo and documentation

**Goal.** Make the December 11 presentation reproducible on the intended host. Show the localhost web workflow, a seeded verified Cart finding, a clean counterpart, independent evidence, and the actual supervisor, ledger and escalation capabilities. Elad owns UI, gateway/verifier evidence and corresponding PRD rows. Waseem owns the scheduler, harness and budget walkthrough. Release claims are a **Joint Decision**.

**Starting branch.** Use `integration/round2-offline`. The baseline is #44. The draft contains #52's rehearsal gate and the unique deltas from #39 and #46. Check #45 `docs/prd-elad-status` at `b9ff773` separately before updating PRD rows. #47's protocol is present. #48 and #49 remain separate review/reference sources; #56 and #57 remain review-gated.

| State | Evidence |
|---|---|
| **Done and verified** | The documented localhost browser session verifies one quantity-total Cart finding on the seeded shop and shows hashed evidence. The clean pipeline confirms no published finding. The rehearsal writes structured pytest evidence and prints the exact Git SHA and dirty status. |
| **Implemented but awaiting integration/review** | Draft composition with #39 stable service markers, distinct ports and early exit, #46 report labels, and #47 protocol. #45's PRD updates still need wording reconciled with authorized loopback scope. |
| **Confirmed missing or failing** | The completed operator route demo is scripted via CLI. The browser approvals journey remains outstanding. Outside-user evidence and teammate reflections have not been recorded. Under Round 1 the rehearsal could silently pass required skips; the current JUnit gate has a mutation-proven regression. |
| **Blocked by a joint decision** | Browser approval readiness, credit basis, Production Harness design, and any departure from the offline presentation scope. |

## Source and checks

- `scripts/demo_check.py` `rehearse`, `_check_pytest_evidence`; `scripts/demo_pipeline.py` `run_demo`; `scripts/demo_escalation.py` `run_demo`; `scripts/run_shop.py`, `scripts/run_web.py`; `docs/WEB_FRONTEND.md`, `DEMO_PLAN.md`, `PRD.md`, `COURSE_REQUIREMENTS.md`, `INSTRUCTOR_APPROVAL.md`.
- Run `uv run --offline --no-sync python -m scripts.demo_check --isolated` on the final compatible Ubuntu host. Run `uv run --offline --no-sync python -m scripts.demo_escalation` for scripted approve/deny/expiry.
- Reproduce skip policy with `uv run pytest -q tests/control_plane/test_demo_check.py`. In default mode the explicitly named macOS parent-death exception reports missing evidence. Isolated mode accepts zero skips. Reproduce #39 behavior via `tests/integration/test_documented_quickstart.py`.
- For the live browser, use the exact `WEB_FRONTEND.md` quickstart with disposable credentials. Verify the status pane and evidence thumbnail after the seeded report, then make clear which output was independently reproduced and which was only detector context.

## In order

1. Compare #45's PRD patch to actual current evidence. Update Elad's rows while retaining the original course spec and loopback qualification. Cite current tests, name the narrow attribution pilot, and keep claims about unrun outside-user or provider tests pending.
2. Approve the presentation candidate with Waseem. Pin its SHA and hostname class, ensure no dirty changes, rehearse all commands, and record both successful and blocked steps with dates.
3. Rehearse timing with the clean and seeded fixture. Prepare a sanitized fallback receipt for an actual previous run and disclose it if a live step fails. Use #54's offline escalation receipt while waiting on #57. Do not add ambiguous metrics or demonstrate a blocked capability as live.
4. Schedule the participant protocol and have each teammate write their own reflection. Cite sources for final instructor scope, readiness, and review. Instructor project-spec scope does not grant provider spending authority.

**Do not modify** Elad's original findings or Waseem's PRD rows without their review, the strict expected failure, source PR histories, browser sandbox, or live-provider gates. Keep generated browser evidence outside Git.

**Done means** the exact candidate has a clean rehearsal, a credible short presentation, artifact references and denominator labels, recorded human decisions, and an explicit offline fallback. Both humans review the final submission claims.

**Focused agent task.** Compare #45 and #46 to the verified candidate, revise only Elad-owned presentation claims with cited evidence, and produce a pinned offline rehearsal record. Leave personal and outside-user work to humans.
