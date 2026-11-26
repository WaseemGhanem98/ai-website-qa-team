# Offline integration review for the December 11 demo

**NOT READY FOR API KEY.** The candidate keeps provider transport offline. It uses the bundled fake executable and synthetic credentials. Production architecture #55 and permission for a live experiment remain separate decisions.

## Verified source graph

| PR | Head reviewed | Direct PR base | Disposition |
|---|---|---|---|
| [#55](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/55) | `efb1422a2087e9910ec22153f86d8298802281f1` | #44 | Design only. No joint approval recorded. |
| [#58](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/58) | `f3529d48746fe964f8f181d5bf153df6b0053dbe` | #44 | Common baseline. Its November 26 conversation contains Elad's latest handoff. |
| [#59](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/59) | `5c7abd3868918f499b1394bc57fab322b43c6142` | #58 | Already inherited. Fences late tool observations and projects trusted token usage. |
| [#61](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/61) | `73e10a53ff78bb53c718f42dc466295313de90e9` | #59 | Already inherited. Completion receipt write requires a valid attempt in the Store transaction. |
| [#62](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/62) | `76c165ea220a15d3126c5addbbad48f499f14753` | #61 | Draft base. Explicit fake-only executable, structured event validation and process cleanup. |
| [#60](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/60) | `f18454c75233d4865820024b3f69b0fca2b0f47a` | #58 | Included via existing two-parent review commit `818099898115674a65c66ecb8a13d5f37189b5fc`. |
| [#56](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/56) | `7dd477058c878971784cef689678a41b29c72b3c` | #50 at `520065f56e135d5591b383562843996b3201e1aa` | Included in merge `638cc73`. #50 is already in #58. |
| [#57](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/57) | `d36d1708d553c33e63a01185158f9fc853ce9305` | #54 at `46eaf46df3facdaad53a00152fb44e07f218ef31` | Separate review at detached `23acca8b512c8bd581f316faffb5ae6aa689a47f`. |
| [#63](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/63) | `0cc5cb6355f74448bd868f032056375c47fec857` | #58 | Included in merge `d8affb9`. |
| [#64](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/64) | `4015a8a951a727d46ada7770828f2d6fea361963` | #58 | Included in merge `2d8ad60`, with narrower deployment wording. |
| [#65](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/65) | `c6c3e976a69d6f4a88381019617086387e67334c` | #58 | Included in merge `191f807`, with fresh rehearsal workspace guidance. |

Each listed source head had green Actions at refresh. None of those results supplies joint approval. Source branches stay independently reviewable.

## Independent findings

| Severity or disposition | Source | Evidence and follow-up |
|---|---|---|
| Medium, confirmed test flake | `tests/control_plane/test_lifecycle.py::test_parallel_workers_respect_limit`, `src/control_plane/store.py::Store.renew` | A 230 ms event-loop pause after observing the active batch caused the old 200 ms lease test to time out on renewal. This reproduces the lease-sensitive failure class. The test now controls the Store clock and requires renewal for every started attempt. It still exercises the real heartbeat and SQLite, at widths two and three. Runtime expiry behavior is unchanged. |
| Joint decision | #57, `frontend/web/app.py::_approval_routes.bound` | Every list, history and decision first checks the API token's actor and tenant against the current session. Decisions check session CSRF; API scopes reads and decisions by the bearer. The actor is the exact web username. Both owners need to agree on that identity and rotation contract. |
| Low, confirmed UI ambiguity | #65, `frontend/web/app.py::_job_summary` and `_report_body` | Detector completion renders `COMPLETED` before the independent service has a report. In a seeded Cart quickstart, look at the status and the independent verification message while the report is pending. The evidence images carry provenance in alt text without visible captions. Inspect the seeded report's three images. Elad owns proposed wording and captions. |
| Low, confirmed docs gap, corrected | #64, `docs/PRD.md` | The current job form uses a fixed loopback target, and `src/api/app.py::create_app` rejects any other target. FR-07 correctly limits default credit to journey-level and describes the opt-in replay pilot. FR-13 now identifies loopback as a deployment requirement for unauthenticated job routes. The API app itself does not enforce bind address. |
| Coverage accepted | #63, `tests/browser/test_gateway.py`, `tests/frontend/test_web.py`, `tests/verification/test_verifier.py` | Covers malformed gateway data, artifact identities, web session expiry and invalid accounts, unsafe candidate IDs and exact verifier rejection reasons. Elad reported 14 detected guard mutations in the source log. The separate OS-level suite supplies listener and namespace evidence. Consider a signed-candidate identity check at each publication transition when the replay contract changes. |
| Interface accepted | #56, `scripts/run_baseline.py::_observer`, `_summary`, `src/evaluation/runner.py::run_experiment` | Only the typed trusted verdict supplies scoring. Receipt name reordering has no effect. A score on an unreliable verdict earns no credit. Unscored attempts count and incomplete scenario repetitions cannot count as fully scored. The report refuses a callback/attempt-count mismatch. The published private aggregate remains 10/12 seeded, 0/9 clean false positives and 210/210 reliable as reported by Elad. This review uses public fixtures exclusively. |

For #57, `ControlPlaneClient` uses a literal loopback origin when sending bearer credentials, an empty proxy handler and a no-redirect handler. Tests compare identities before reads and decisions, check actor/tenant mismatches and exercise the HTTP transport with synthetic tokens. Restart both processes to rotate the configured mapping. The protected credentials stay server-side.

## Remaining ownership and demo order

1. **Waseem** runs both isolated rehearsals on the presentation host at the chosen SHA. Keep the existing signed-gate evidence and strict legacy attribution XFAIL visible. Use public clean and seeded fixtures. Keep the experimental harness opt-in.
2. **Elad** reviews the integrated tests, confirms the visual wording and evidence provenance, and records a consented session using [the seven-task protocol](OUTSIDE_USER_SESSION.md). The two existing rehearsals are operator-only. Set the task-five screenshot rule before the participant session.
3. **Joint Decision** confirms the #57 actor mapping and rotation, the default attribution basis, and the 5/7 specialist allocation. Use width one and three and keep benchmark-aware scripted results separate from independent discovery. Review #55's actual host and isolation design separately.
4. **Waseem and Elad** leave live execution disabled until a separately confined credential broker, provider-only egress, authenticated charge reconciliation, aggregate process limits and exact-host verification are all demonstrated. Both owners must explicitly authorize the specific run. See [first-model readiness](FIRST_MODEL_LAUNCH_READINESS.md).
