# Integration dependency map

The latest common baseline is #44 at `389bff7d06c067575473934585d2f894bd1375ab`. Main was at `24e312e93b9f431b96241620e1c2b82c20ae58fe`. The existing stack is **#32 → #40 → #42 → #44**. The draft uses actual merge parents for the six Waseem milestones and source-attributed patch commits for compatible Elad deltas. No source PR was merged on GitHub.

| Source | Disposition | Dependency or conflict | Required evidence before landing |
|---|---|---|---|
| #54 Waseem escalation | Composed for review | Same `src/api/app.py` signature as #53. Retain both flags and safe defaults. Terminal handling also overlaps #51's Store edits. | Factory test, operator route/auth/expiry/terminal regressions, ledger tests, stale-attempt fence |
| #53 Waseem team harness | Composed after #54 | `shop_detector` coexists with `operator_tokens`. #50 depends on the trusted scripted receipt label. `BrowserTools` and Result contract need both owners. | Real Login/Search/Cart, prompt-injection, import isolation, digest/provenance, and composition tests |
| #51 Waseem supervision | Composed | Distinct three-journey specialist policy and attempt cap coexist with revocation. Width 5/7 is unfrozen. | Crash, hang, stop, lease, restart, bounded dispatch and exact copied fields |
| #50 Waseem evaluation | Composed after #53/#51 | `TrialVerdict` offers a typed trusted result API. #56 is a separate source PR and still uses internal filenames. | Matched 1/3 seeded and clean with caps, zero cost, absent or rejected data tests |
| #52 Waseem demo | Composed | Rehearse with #39. Exact SHA and no unapproved skips. | Sandboxed Chromium, structured evidence, seeded and clean, human rehearsal |
| #55 Waseem production design | Composed as documentation | No fake or real Codex transport. Joint release-host, relay, tool, event and resource review first. | Draft review before implementation, later fake-binary conformance and canary tests |
| #39 Elad quickstart | Unique test/title/readiness changes ported | Original quickstart and #38 login throttling already present. Preserve existing Chromium throttle test. | Documented quickstart, unique readiness markers, distinct ports and early exit |
| #46 Elad report labels | Unique patch ported | #41 rejected claims already present with #44 wording. Keep rejected/undecided/verified distinct. | Real report evidence shows detector raw output only after report, startup warning still shown |
| #47 Elad outside-user protocol | Unique doc ported | Inherited #39 only once. Human participant still needed. | Actual consented workflow and honest, private feedback record |
| #45 Elad PRD | Separate | Reconcile wording with current loopback evidence and course scope; avoid replacing Waseem's rows. | Both owners approve final factual status |
| #48 Elad guard tests | Separate | Security test overlap with #44/#46 needs a file-by-file comparison. No existing guard tests removed. | Unique guard coverage and appropriate mutation failure |
| #49 Elad handoffs | Reference | Exact source `8e4bb54`; these new Elad briefs complement it. | Leave the source brief history intact |
| #56 Elad scripted reference | Separate, review required | Stacked on #50 with overlapping doc/log hunks. Agree on typed trial-observer semantics; keep private labels out of public receipts. | Public rerun, honest missing-data tests, private aggregate provenance and joint review |
| #57 Elad browser approvals | Separate, review required | Stacked on #54, with overlapping doc/log hunks. Require both actor and tenant from live identity before forwarding; safe origin, files, CSRF and audit. | Real browser approval, denial, expiry, cross-tenant, incorrect actor and credential tests |

## Source decisions

- #32 brings in the earlier components #15–24 and #26–31, including #27's scorer, through original commits or source deltas. #15 and #16 have recorded formal approval on their historical PR heads, which does not approve #32 or the composed candidate. #25 is excluded. #28 is historical handoff context.
- #40/#44 already carry the selected #33/#34/#35/#36/#37/#38/#41/#43 work. #39's early quickstart is present. Do not reapply the rest of those stacks.
- #50–55 were green drafts with comments and no formal approvals in the checked snapshot. #56/#57 reviews are requests for changes in conversation, with no formal approval. Protected main and the draft stack require human action. The [open PR inventory](OPEN_PR_SNAPSHOT.md) pins the checked heads and CI.
- Keep journey-oracle numbers separate from assertion-bound Cart numbers. Jointly decide the default, Assertion ownership, accepted fixtures, and ADR-011 reset behavior. Preserve the strict legacy XFAIL.
- Preserve provider disablement. Jointly approve Production Harness isolation, exact host and verification plan. Separately require broker-only credentials, OS-restricted provider egress, aggregate cgroups, authenticated receipts and exact operator authorization. The current state is **NOT READY FOR API KEY**.

## Recommended order

1. Waseem and Elad review the existing #32 → #40 → #42 → #44 stack and decide its landing strategy. The candidate validates composition from #44 onward.
2. Review #54/#53 together and retain both app options, then #51/#50 and #52. #55 can be reviewed independently as a design. Land each accepted change once. Use the draft as a review/test surface and avoid applying component patches again if the approved candidate is used.
3. Elad prepares #57 and #56 fixes against their current Waseem bases, then runs the named acceptance checks. Keep their current source branches separate from the demo candidate until joint approval.
4. Pin and rehearse the approved offline presentation SHA. If approval UI is still pending, show the smaller offline escalation workflow and describe the exact gap. Finish the consented participant work and personal reflections without a provider.
