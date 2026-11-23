# Agent development log

Only actual episodes are recorded. Human corrections remain **not yet supplied**; this log is not evidence that a human has reviewed or accepted generated code.

## Episode 1 — foundation bootstrap (2026-11-21)

**Specification supplied:** the user's “Bootstrap Our Agentic Engineering Final Project” brief requested read-only Studio 6 inspection, a private repo and access/workflow setup, all product/course documents, a minimal FastAPI + persistent queue + worker contract, a real controlled Login browser flow, tests/CI, owner-assigned issues and an honest handoff. No paid calls or original-submission modifications were authorized.

**Agent:** Codex in this session; no subordinate agents invoked. Human input is the original specification, not subsequent review/correction.

**Reference inspection:** read the course repository's AGENTS and Studio 6 instructions, runtime/provider/budget/runner code, test definitions, README/EXPLANATION/VALIDATION and stored research/evaluation summaries. Source commit `530afbffef43b321720b2e6becdb14c48caba9c7`. Identified research coupling, missing L4 capabilities and older validation text. No Studio source was copied or changed.

**Generated changes:** typed request/job/result contracts; SQLite transactional queue and traces; serial dispatcher, cooperative timeout/cancel/restart retry; Worker protocol; deterministic Playwright Login adapter with sandboxed Chromium and local request restriction; healthy/defect fixture; API endpoints; CLI demo; meaningful tests; lockfile, CI, project instructions and product/course/security/evaluation documentation.

**External setup actually performed:** created private `WaseemGhanem98/ai-website-qa-team`, invited Elad with write permission, verified subsequent collaborator membership/no pending invitations, confirmed Waseem admin permission, enabled main protection (one PR approval, checks, admins included), created eight milestones and twelve labeled dependency-linked assigned issues. See `github_setup_receipt.json`. Assignment is not evidence of acceptance.

**Failures and corrections by the agent:**

- Sandboxed GitHub CLI/network checks initially reported inaccessible network/invalid auth; network-enabled GitHub CLI verified the actual authenticated identity. The connector also returned repository-not-found before creation. No credentials were printed or replaced.
- FastAPI/Playwright dependencies and Chromium were initially absent. Installed a local venv and downloaded Chromium, then generated a frozen lockfile.
- Initial mypy run found two optional-string type errors in configuration defaults; agent changed defaults to explicit non-optional fallbacks. Subsequent mypy passed.
- Initial restricted-sandbox pytest invocation did not progress through the TestClient/socket environment; interrupted it. Re-ran with local socket/browser permission; this succeeded without disabling the Chromium sandbox.
- Ruff corrected two import issues and formatted generated Python. `git diff --check` detected Markdown trailing whitespace; agent removed it.
- Agent code review found a cancel/resume race: a new attempt could be requeued before the cancelled coroutine settled. Resume now rejects active attempts with `attempt_still_stopping`; the cancellation test verifies rejection followed by successful resume after acknowledgement. This was an agent correction, not human feedback.
- Test suite emits one upstream Starlette deprecation warning for its httpx TestClient integration. Tests pass; future dependency maintenance should revisit this. It is not hidden or treated as a failure.

**Executed validation:**

- `.venv/bin/pytest -q`: **20 passed, 1 warning**, Python 3.12.12; includes real healthy/broken browser cases, API endpoints, structured output, dispatch/state, failures, timeout, persistence, cancellation/resume, concurrent unique claims/FIFO and orderly shutdown.
- `.venv/bin/ruff check .`: passed.
- `.venv/bin/ruff format --check .`: passed (run again before commit).
- `.venv/bin/mypy`: no issues in 14 source files.
- `git diff --check`: passed after whitespace correction.
- Actual loopback HTTP demo uses the README's benchmark/API servers and `scripts/demo.py` in healthy and broken modes. Compact outcomes and screenshot/trace hashes are in `LOCAL_SMOKE_EVIDENCE.json`; raw generated evidence stays ignored under `var/`.

**Human review/corrections:** none yet. Waseem and Elad should review the PR, record an actual correction request with its rationale, and link the follow-up change and validation. Do not fabricate a feedback episode to satisfy the rubric.

**Final verified local state:** real local execution works with no paid calls. Neither real harness, independent verifier, full shared cost ledger, human escalation, frontend, external-target defense nor repeated agent evaluation exists yet. GitHub Actions results are recorded in the handoff after the PR run completes.

## Future episode template

Record date/agent, exact specification link, generated changes/commit, actual commands/results, failed approaches, human reviewer request (or explicitly none), resulting corrections and final verified state. Keep secrets/raw sessions out of this record.

## Episode 2 — hosted CI portability (2026-11-21)

**Specification:** verify the pushed foundation in GitHub Actions; preserve browser sandboxing and record unsuccessful attempts.

**Observed failure:** initial PR CI run [44953204054](https://github.com/WaseemGhanem98/ai-website-qa-team/actions/runs/44953204054), commit `dc37ef494129795322101154ea16f03dba24300d`, passed install/lint/format/mypy but failed both browser integration cases (18 passed, 2 failed). Hosted resolution selected Python 3.14; the API correctly retained only `worker_failed`, so logs did not expose the underlying browser exception. Local Python 3.12 tests and direct HTTP demo had passed. Do not claim the exact hosted root cause from this generic error.

**Agent changes:** pinned CI to Python 3.12 and Ubuntu 22.04, and added `scripts/check_browser.py` as a direct sandbox-enabled browser launch preflight. This keeps launch diagnostics in a credential-free CI step rather than exposing raw errors through the application API. No sandbox-disabling flags or OS policy bypass was added. Chromium documents Ubuntu AppArmor/user-namespace compatibility constraints [here](https://chromium.googlesource.com/chromium/src/+/main/docs/security/apparmor-userns-restrictions.md); this was a plausible environment issue, not a proven diagnosis of that run.

**Human corrections:** none supplied. The preflight passed locally. Hosted corrected implementation passed all checks in [run 44953369483](https://github.com/WaseemGhanem98/ai-website-qa-team/actions/runs/44953369483), commit `72d8ec7998635c391c36e399eef15eda4646ab2e`, including all 20 tests. A preflight formatting check initially flagged a missing blank line; an additional formatting-only commit corrected it before this successful run. The precise original environment failure remains unproven.

## Episode 3 — PR #13 review corrections

**Specification and review input.** The user narrowed work to three unresolved Codex findings on PR #13 and requested regression tests, a push to the same branch, and fresh code and security reviews. The review threads on commit `af4f984` supplied the three failure cases. This episode records Codex review feedback and agent corrections. No human code correction was supplied.

**Reproductions and corrections.**

| Finding | Evidence on the original implementation | Correction and regression coverage |
|---|---|---|
| P1 HTTP redirect escapes the benchmark origin | Chromium followed the benchmark's redirect and the second loopback server recorded the request. | Fetch the allowed GET with redirect following disabled. Abort 3xx responses before passing them to Chromium. The integration test checks that the benchmark served the redirect, the destination received no request, and the job failed without a result. |
| P1 Cancellation after worker completion stops dispatch | An already-finished worker was cancelled before dispatch recorded its outcome. The late terminal write conflicted with CANCELLED and the next queued job did not run. Reproduced for successful, failed, and malformed worker results. | Check for a persisted cancellation inside the same SQLite transaction as the terminal write. Preserve CANCELLED and run the next queued job in all three cases. |
| P2 Shutdown during cancelled worker cleanup hangs | After explicitly cancelling the job and starting cleanup, the dispatcher swallowed its own cancellation and remained active past the test deadline. | Distinguish dispatcher cancellation from worker cancellation and propagate dispatcher shutdown even when the job state is already CANCELLED. The test checks that the next job stays pending. |

**Verification.** The five added cases failed against the original implementation. After the corrections, the full local suite passed 25 tests and the separate integration run passed all 3 cases. Both runs reported the existing Starlette TestClient deprecation warning. Sandboxed Chromium preflight, Ruff lint and format checks, mypy on 14 source files, and `git diff --check` passed. The redirect fixture used only loopback servers. The review fixes preserve the single-process, cooperative worker lifecycle and the local benchmark scope.

## Episode 4: v2 contract proposal (2026-11-21, Elad, Claude Code)

**Specification.** Elad reviewed PR #13 at `3caa98f` and approved it with non-blocking notes. He then asked for a contract proposal covering the browser, benchmark, verifier and reporter needs before #2, #4 and #8 start.

**Generated change.** `docs/CONTRACTS_V2.md` on branch `contract/result-v2`, stacked on `foundation/bootstrap`. The document is a proposal only. It changes no code and no `src/control_plane/` files. It lists the v1 constraints that block the next issues and proposes shapes for a multi-journey request, a findings list, a gateway action log, verifier verdicts and benchmark toggles. Five decisions are left to Waseem.

**Human review.** None yet. Awaiting Waseem's review on the PR.

## Episode 4 — Issue #3 team-built harness

**Specification.** The user asked for a bounded LLM/tool QA runtime behind the existing Worker contract, restricted browser injection, zero-network tests, Studio 6 attribution and an unmerged PR. They reserved the gateway, benchmark, verifier, frontend and security testing for Elad and required shared-contract agreement before incompatible changes.

**Reference and design.** Inspected Issue #3, the green and merged PR #13, the V2 proposal from `contract/result-v2`, the Worker/dispatcher and browser fixture, and Studio 6's runtime, traces, adapters and spending. Branched from merged `origin/main` at `24e312e`. V1's zero-cost literal prevents honest serialization of paid usage. The V1 bridge rejects paid configuration before dispatch. The standalone harness preserves usage and costs until the team agrees on the shared contract. The OpenAI documentation identified GPT-4.1 mini as deprecated, so the initial uncommitted draft pin was replaced with the supported GPT-5.4 mini snapshot. No provider calls were used to choose or verify the model.

**Generated work.** Added the model/action/observation loop, restricted control capabilities, attempt traces and limits, pinned OpenAI adapter, zero-cost compatibility bridge and sandbox-independent harness tests. The runtime prompt is the `SYSTEM` constant in `src/harnesses/agent.py`. It tells the model to exercise the approved journey, select actions based on untrusted observations, and report a pass or candidate only with evidence. The dispatcher and shared API/schema were left as before.

**Validation.** The 25 new tests passed with browser doubles, mock provider transport and network socket guards. The full suite passed all 50 tests, including the existing real-Chromium cases. Sandboxed Chromium preflight, Ruff format and lint, mypy on 18 source files, and diff whitespace checks passed. Pytest emitted the existing Starlette TestClient deprecation warning. There were no failed test runs in this episode and no live model evidence.

**Human corrections.** None supplied for Issue #3 during implementation. Elad's published contract proposal informed the injection point and evidence mapping questions. It is design input awaiting agreement, rather than approval of the change. See `TEAM_HARNESS.md` for the precise decisions to review.

## Overnight session — integration triage and Issue #7

The user requested a test-first session across Issues #7, #10 and #5 with no merges, external targets or provider calls. Inspected Elad's handoff and PRs #15–#27. Their check suites were passing when inspected. On a detached worktree, the #15 resume case failed with `retry_not_authorized` at `fbc5543^` and passed at `fbc5543`. The commit only tags the deterministic test job replay-safe. It is sufficient and makes no production policy change. No duplicate fix was applied. The handoff's statement that `AttemptResult` lacks token counts is stale for #15. Its missing v2 finding projection and v1 zero-cost constraint still need integration decisions.

Issue #7 red evidence: `uv run pytest -q tests/control_plane/test_governance.py` failed to collect on missing policy modules. After adding them, six tests passed. The added priced-harness test then failed because an unbound model was invoked before the durable-budget check. The harness now denies that path before opening the gateway. The metering anomaly test subsequently failed because a sibling reservation could still be placed despite an overrun. The ledger now holds the actual amount and freezes affected accounts. No credentials or provider responses were used.

Human review of this change: none yet. Elad's handoff and `fbc5543` are prior human-authored integration evidence. Operator HTTP identity, live-attempt cancellation binding, and V2 result semantics require joint review.

Issue #7 green evidence: 33 focused policy/harness cases and 58 full-suite tests passed, including existing real Chromium integrations. Ruff lint, format, mypy, and diff checks passed. The existing Starlette deprecation warning remains.

Additional integration evidence: applied this branch's source/test diff to a detached `4c783a9` checkout (the full #27 stack) without publishing or merging it. The combined harness, policy and scorer selection passed 45 tests, including the corrected resume case. A separate artifact-path probe showed that an existing file resolves with `Path.resolve(strict=True)` while the same reference with `#actions=1-3` raises `FileNotFoundError`. #24 emits the decorated reference, #15 includes it verbatim in `Result.artifacts`, and #16 requires a real file there. This is a pre-integration contract mismatch, not a failure of #24's existing direct-harness demonstration. Agree with Elad on carrying the scoped reference in `Finding.evidence_ref` and the plain resolved file in result artifacts, while preserving both provenance and file containment.
