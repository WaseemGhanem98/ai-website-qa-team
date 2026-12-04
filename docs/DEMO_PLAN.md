# December 4 demonstration plan

Elad presents on December 4. Waseem is out of reach that week, so Elad is responsible for the demo and for the decisions below. The final project is still due December 11.

The course workload is the approved localhost website QA benchmark. The presentation shows the working offline system, its evidence and its release limits. Keep the demo on localhost with synthetic credentials. **NOT READY FOR API KEY.**

## Operator rehearsal

Use a clean checkout of `main` at a rehearsed commit and the locked Python 3.12 environment. Install the repository's pinned Playwright Chromium before going offline. Run these commands from the repository root:

```bash
uv run --offline --no-sync python -m scripts.demo_check
# On the validated Ubuntu host, require the isolated mock demonstration too:
uv run --offline --no-sync python -m scripts.demo_check --isolated
```

The command prints the rehearsed Git revision and dirty status, then checks pytest JUnit evidence before running the pipeline. An unexpected skip fails the rehearsal. On macOS only, the default rehearsal may omit the named Linux parent-death test and explicitly prints that the evidence is absent. Isolated mode accepts zero skips. The quickstart test drives the documented service commands and browser session. The later #39 delta improves service-specific readiness, distinct ports and early failure reporting. The consolidated `main` carries those checks and preserves the login-throttle browser test. Rehearse the final approved presentation SHA before the demo. The namespace-dependent tests require a compatible Linux host. Read their results and treat each skip as missing evidence.

Last rehearsal: macOS, 2026-12-03, main at `17933c2` (after #106). [Receipt](results/2026-12-03-demo-rehearsal-17933c2.txt). It reran the scripts but not the live walkthrough. The 2026-11-29 rehearsals at `66282a1` ([receipt](results/2026-11-29-demo-rehearsal-66282a1.txt)), `ae4decf` ([receipt](results/2026-11-29-demo-rehearsal-ae4decf.txt)) and `876ccb7` gave the same results, and the one at `66282a1` included the live walkthrough.

- Later on 2026-12-03, at `d260b2b`, every segment of the run sheet, the optional ones included, was run over HTTP ([run-through receipt](results/2026-12-03-demo-run-through-d260b2b.txt)). It matched the sheet once the main stack was restarted with `--seed-cart`. Nobody watched it on screen.
- Later still, at `3e195cd`, the full demo ran again with the web segments in a visible Chromium window, and the paid AI segment found and verified the Cart bug for $0.0123 ([full demo receipt](results/2026-12-03-full-demo-3e195cd.txt)). Every segment matched the sheet.
- `scripts.demo_check` passed with 19 tests passed and only the approved Linux parent-death skip.
- At `66282a1`, the live run-sheet walkthrough with `./start.sh --seed-cart` matched the sheet, including `VERIFYING` on screen: one verified Cart finding with the verifier's screenshot, and a clean stop on Ctrl-C. It wasn't repeated at `17933c2`.
- In the pipeline, the seeded scenario was verified (`cart.total_reflects_quantity`), and the clean scenario stayed `not_reproduced`.
- `scripts.demo_escalation` showed an approved action run once with the job `COMPLETED`. A denied or expired approval blocked the action, and the job `FAILED`.
- `demo_check --isolated` was not run. It needs the Ubuntu host.
- On macOS, run the full suite with a short `--basetemp`, for example `uv run pytest -q --basetemp=/tmp/qa-t`. On `17933c2`'s tree that reported 672 passed, 58 skipped, 1 strict XFAIL and no failures. pytest's default temporary path is longer than the Unix-socket path limit, so the mock-broker tests fail on it with `AF_UNIX path too long`.

For the live UI, move any existing `var/` aside, create a disposable account with `uv run --offline --no-sync python -m frontend.web.users demo --tenant team-a`, and run `./start.sh --seed-cart`. Wait for "Web application ready at http://127.0.0.1:8003", which the launcher prints after its health checks. Press Ctrl-C afterwards to stop all services. [The web quickstart](WEB_FRONTEND.md#run-it) remains the fallback; with it, confirm the three service ports identify the right processes before opening the browser. If any step fails, show the actual failure and, where useful, a dated sanitized receipt from an earlier passing run. Preserve browser sandboxing.

## Presenter script

The [run sheet](DEMO_RUN_SHEET.md) turns these four steps into exact commands, expected screens and fallbacks.

1. **One minute — tenant and job.** Sign into the localhost web UI with a disposable account, start a Cart job and identify `VERIFYING` while the report is pending. Explain that the supported demo uses the scripted baseline.
2. **Two minutes — evidence and verification.** Show the expected $24.00 total and observed $12.00 total, independently repeated on the seeded shop. Open a screenshot with the visible Verifier caption. Show the clean counterpart by running `scripts.demo_pipeline` and inspect its unresolved or rejected claim.
3. **Two minutes — Control Plane and budget.** Show the lifecycle test receipts for queued work, process cancellation, timeout, restart and stale-attempt fencing. On the validated Ubuntu host, run or show the isolated mock Cart test. A trusted broker holds cost before each mock I/O and settles 44 micro-USD of synthetic usage for four mock turns. On the macOS laptop that test cannot run. Show the dated Ubuntu receipts in [EXACT_HOST_LIVE_PREFLIGHT.md](EXACT_HOST_LIVE_PREFLIGHT.md) instead (46 checks, zero skips, in a 256-task, 2 GiB, one-CPU scope), and say they come from Waseem's host. Then run `uv run --offline --no-sync python -m scripts.demo_escalation` to show approve, deny and expire.
4. **One minute — assessment.** Explain the separate journey-level and replay-bound policies. Show the evidence table and state which items still require human participation. Clearly label scripted and deterministic outcomes.

## Evidence and remaining work

| Claim | Evidence and source | Presentation |
|---|---|---|
| Local web job reaches a verified Cart report with screenshots | `tests/integration/test_documented_quickstart.py` | Show live after rehearsal |
| Clean fixture produces no verified finding | `scripts/demo_pipeline.py`; clean parametrization of `test_isolated_control_plane_launch_publishes_cart_assertion` | Show command and report |
| Unrelated seeded discount does not yield quantity-assertion credit | Discount parametrization of the isolated Cart test | Show test receipt |
| Lifecycle and stale attempts | `tests/control_plane/test_lifecycle.py` | Show test receipt; normal jobs finish too quickly for a reliable manual cancel |
| Ledger and conservative failed-request accounting | `tests/control_plane/test_mock_broker.py`, `tests/control_plane/test_first_model_policy.py` | Show test receipts and note synthetic usage |
| Escalation | Scoped Python approval and exact-run mock grant exist. #54 offers the offline escalation script and opt-in operator API. #57 proposes the web view. | Run `uv run --offline --no-sync python -m scripts.demo_escalation`. Web escalation awaits joint identity and client review |
| Offline harness conformance | Scripted TeamAgentWorker and opt-in bundled fake executable independently complete the same Cart task. The real production transport awaits joint review. | Optional isolated rehearsal with `--experimental` |
| Matched model comparison and reliability | Runner and public fixture tests exist in #50. Elad’s #56 records a scripted reference with 10/12 seeded detections, 0/9 clean false positives and 210/210 reliable trials under journey-oracle credit. | Label #56’s result as scripted reference and show its denominators. The matched real-model comparison ran on 2026-12-03 ([MODEL_EVALUATION.md](MODEL_EVALUATION.md#results)): one agent 24/36, three specialists 26/36, no published finding on 54 clean trials, specialists twice as fast. Widths five and seven ran the same day ([MODEL_EVALUATION_WIDE.md](MODEL_EVALUATION_WIDE.md#results)): 26/36 and 27/36, no significant gain over three specialists, at a higher cost per defect. Show the four-width table if asked |
| A real model as the detector (opt-in, local) | ADR-012; `tests/harnesses/test_live_model.py` (provider mocked); the 2026-12-03 live runs in the development log: 5/5 seeded Cart runs with the final plan verified `cart.total_reflects_quantity`, 0 verified findings in 5 clean runs with one false alarm rejected by the verifier, about $0.22 metered | Optional AI segment in the run sheet. Label it a demonstration: the Cart plan was tuned on the seeded shop, and it is not the isolated launch |
| Hosted check | [#44 Actions](https://github.com/WaseemGhanem98/ai-website-qa-team/actions/runs/45326475442) | Namespace cases skipped in hosted CI; use the Linux local evidence |

The default web verifier retains journey-level credit, whose strict expected failure illustrates unrelated-claim attribution. Replay-bound credit is an opt-in Cart pilot with a separate policy. The default API verifier uses fresh contexts and does not reset shared shop state (ADR-011). The validated Linux detector and Chromium namespaces protect the offline mock Cart path. The arm64 launcher limitation, verified provider egress, dedicated resource limits and credential brokerage remain open.

## Human participation before December 4

- Attribution policy and ownership, production isolation and the authenticated escalation frontend contract were joint decisions. With Waseem away, Elad decides them for the demo or presents them as open. #55 (production transport) and #57 (operator approval web view) are not on main.
- Rehearse the final integrated SHA on the presentation host and retain dated sanitized output. Keep outside-user onboarding separate. Use the [#47 consent and task protocol](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/47) and record results only after a real consented participant completes the session.
- Each teammate writes their own reflection using [the template](reflections/README.md). Waseem's reflection is his to write. No personal reflection has been supplied here.
- Elad runs the outside-user session himself, following [OUTSIDE_USER_SESSION.md](OUTSIDE_USER_SESSION.md) at the commit in its blank session record.
- Session P1 ran on 2026-11-30 at `5057cbd`. P1 completed all seven tasks unaided, but found the app's purpose unclear ([#98](https://github.com/WaseemGhanem98/ai-website-qa-team/issues/98)). See the [results](OUTSIDE_USER_SESSION.md#results).
- Any paid run of the isolated launch requires passing the [launch gates](FIRST_MODEL_LAUNCH_READINESS.md) and explicit approval for the exact run, provider, model and cap. The local opt-in AI path (ADR-012) is separate: Elad approved OpenAI `gpt-5.4-mini` at $0.50 per check and $5 in total for it on 2026-12-03.

## Historical source integration

| PR | Integration decision after review |
|---|---|
| #39 at `4c59bd7` | The draft ports the unique quickstart title/readiness deltas after `68ea434`. The original quickstart and #38 dependency already appear in #44. |
| #45 at `b9ff773` | Reconcile Elad's PRD rows with the current #44 evidence and leave Waseem's separately reviewed rows intact. |
| #46 at `8ce2712` | The draft ports the detector-section labeling delta and preserves #44's rejection wording. The quickstart passes with the new label. |
| #47 at `cb8a472` | The draft contains its unique outside-user protocol. A participant session still needs an actual operator and consent. |
| #48 at `d651d1c` | Review and apply the unique guard tests, preserving #44's assertion and report checks during test-file overlap resolution. |
| #49 at `911d222` | The briefs are documentation atop #44, with names and statuses pinned to that base. Keep factual implementation status in the milestone PRs and avoid reapplying #44. |

The historical base stack was #32 → #40 → #42 → #44. [PR #67](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/67) consolidated the reviewed offline stack into `main`. Start future demo work from `main`. Use the [source inventory](REPOSITORY_CONSOLIDATION.md) to check provenance before replaying historical work.

See [the Elad handoffs and integration evidence](handoffs-for-elad/README.md) for current owners and review dependencies.
