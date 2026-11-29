# Round 2 offline integration readiness

**Draft for joint review. NOT READY FOR API KEY.** This draft is a reproducible offline review candidate. It was composed from #44 at `389bff7d06c067575473934585d2f894bd1375ab`; [the dependency map](DEPENDENCIES.md) identifies the source heads, history and exclusions. The verified executable source tree is `434265566537b9e0f29d836a93f4c584b2bb21e8`. Subsequent evidence and handoff commits are documentation only.

## Evidence

Execution used Ubuntu 24.04.3 x86_64, Linux 7.0.0-43-generic, bubblewrap 0.9.0, CPython 3.12.12 and the repository's locked dependencies with sandboxed Chromium. All destinations were loopback fixtures. Provider transports were mock or scripted.

| Slice | Evidence |
|---|---|
| Combined worker and web stack | 95 focused tests passed. Includes the scripted Login/Search/Cart app, unlisted-control refusal from a real page, transitive private-import guard, independent evidence, screenshot authorization, and both app-factory options active together. |
| Control Plane and budget | Focused supervision, operator and broker suites passed. Covers independent specialist crash/timeout, attempt fencing and cap, hold before transport, incomplete usage retention, synthetic credential refusal, cancellation, expiry and terminal revocation. |
| Verification | Focused replay tests passed for related assertion, clean counterpart, unrelated discount, vague claims and replay divergence. Signature, candidate and credit basis are checked. Legacy journey-oracle XFAIL remains. |
| Matched scripted evaluation | Width 1 and width 3 each scored 1/1 eligible seeded detections and 0/1 clean false positives across two reliable independent public trials, with identical aggregate limits and zero cost. Labels disclose the scripted expected-value knowledge. No 5/7 runs. |
| Documented rehearsal | `uv run --offline --no-sync python -m scripts.demo_check --isolated` printed clean source SHA above, passed sandboxed Chromium and 31 selected tests with zero skips, and generated a seeded Cart report verifying `cart.total_reflects_quantity` and a clean report with zero verified findings. |
| Approval demo | `uv run --offline --no-sync python -m scripts.demo_escalation` consumed the approved action, denied the rejected one, and blocked the expired action. Web delegation remains separate. |
| Static verification | Ruff lint and format, mypy across 62 source files and the whitespace check passed. |

Full local pytest and hosted checks are recorded with the draft PR. Hosted namespace skips are distinct from the zero-skip isolated rehearsal. The default report and evaluator use journey-oracle scoring; the isolated mock Cart route exercises signed replay-bound attribution. These are separate claims. The private full-manifest #56 aggregate is attributed to Elad; the earlier public independent reference reproduced its rates.

## Security decision and known blockers

| Boundary | Current evidence | Remaining condition |
|---|---|---|
| Browser and worker | Named capabilities, native Chromium, isolated mock Cart namespaces and endpoint canaries. Default web mode has gateway policy rather than blanket namespace evidence. | Pin the presentation host. Review #48 test delta and support claims. |
| Identity and escalation | Opt-in loopback API has bearer-bound actor and tenant, audit, protected file loading, expiry and terminal revocation. | #57 needs identity checks, fixed origin, proxy and redirect behavior, private token provisioning and real browser E2E on the reviewed contract. |
| Evidence and scoring | Signed replay Cart pilot, cross-tenant and digest checks, clear evidence rejection information. | Jointly decide default attribution, Assertion ownership, and ADR-011; preserve historical score interpretation. |
| Provider and ledger | Durable mock reserves, complete settlement, uncertain holds, no automatic retry. | Separately confined credential broker, verified broker-only OS egress, aggregate PID/CPU/memory limits and authenticated receipt reconciliation. |
| Production Harness | Proposed CLI isolation in #55. | Both humans approve the design before fake-binary work; provider enablement is separately gated. |
| Evaluation | Public scripted matching and historical reference. | Agree on width 5/7 allocation, denominators, attribution policy and budgets. #56 typed interface needs joint review. |
| Human validation | Operator rehearsal and protocol. | Actual consenting participant, teammate reflections, final pinned presentation SHA, and human review. |

Provider execution remains disabled. Do not provision a key from this draft. An exact provider, model, benchmark, cap, and run require explicit human approval after the technical gates pass on the selected host. The course spec and workload approval cover the controlled benchmark.

## Reproduce the shortest presentation check

Prepare the locked dependencies and pinned Chromium before going offline. Check out the approved revision, inspect `git status --short`, run the isolated rehearsal above and use the documented loopback Web UI commands in `docs/WEB_FRONTEND.md`. Keep raw artifacts outside Git. Confirm the seeded finding and the clean result, and show CLI escalation until browser approvals pass. If a live demo step fails, label any fallback as a dated receipt from that exact earlier run.
