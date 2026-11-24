# Handoff: Elad's side to Waseem and his agents (2026-11-22)

This file is for Waseem and any coding agent working for him (Claude Code, Codex). It covers what Elad's side built, where it sits, how your pending work plugs into it, and what is still undecided. Elad is pausing new development until you have reviewed. Code it describes lives on open PR branches, not on `main`, so check out the branch named in each section before reading the code.

Repository rules in `AGENTS.md` still come first. Nothing here grants new authority: no paid model calls, no non-loopback targets, and no pushes to someone else's branch without asking.

## 1. If you read nothing else

- **Everything passes CI.** All 13 open PRs (#15–#27) are green. Nothing of Elad's is merged; each one needs your review.
- **Merge order matters**, because most of Elad's PRs are stacked (section 2). Use **merge commits, not squash**, for stacked PRs. A squash makes every PR above it conflict.
- **Your #15 and #16 conflict.** After both merge, `tests/harnesses/test_team_agent.py`'s resume test fails, because #16 only replays a started job created with `retry_safe=True`. The one-line fix is in commit `fbc5543` on `integration/all-open-prs`. Apply it in whichever of the two you merge second.
- **Your agent harness (#15) cannot yet produce verified bugs.** `TeamAgentWorker` returns a `Result` with no `findings`, so the verification service has nothing to verify. Section 4.1 lists the exact changes.
- **Decide one thing before #10 freezes any numbers:** verification currently gives a vague claim credit for any bug in the same journey. See section 6, item 1.

## 2. PR map and merge order

```
main
├── #17 docs/test-first-gstack            AGENTS.md test-first section (docs only)
├── #22 issue-9/web-frontend               web tier (#9)
├── #18 issue-4/browser-gateway            browser gateway (#4)
│   ├── #23 browser/login-on-gateway       Login worker moved onto the gateway
│   └── #19 issue-2/shop-benchmark         shop + 12 seeded defects + oracles (#2)
│       └── #20 issue-8/verification-gate  verifier, signed gate, report (#8)
│           └── #21 issue-11/adversarial-tests  attack suite, 3 leaks fixed (#11)
│               └── #24 pipeline/harness-adapter  #15 tools adapter, candidates, demo
├── #15 issue-3/team-built-harness         (yours)
├── #16 issue-6/worker-lifecycle           (yours)
└── #25 integration/all-open-prs  DRAFT: every PR above merged together. Do not merge.
    └── #26 v2/contract-and-verification   v2 contract, baseline detector, verification service
        └── #27 eval/scoring               scorer for #10, attribution xfail
```

Suggested order:

1. #17, #18, #22 (they don't depend on each other).
2. #23, #19, #20, #21, #24, each up the stack. GitHub retargets the next PR to `main` when its base branch is deleted after merge. If it doesn't, change the base by hand.
3. Your #15 and #16, with the `retry_safe=True` fix from section 1.
4. Close #25 unmerged. Retarget #26 to `main`, then merge #26, then #27.

Each step is safe to stop at. #26 is the first PR that edits your files (section 3).

## 3. Files of yours that Elad's side changed (all in #26)

Elad took these over to unblock Search/Cart jobs and verified reports, and said so on #16 first. Review them as you would your own code. Revert or rework anything you disagree with.

| File | Change |
|---|---|
| `src/control_plane/models.py` | `Journey = Literal["login","search","cart"]`. `JobRequest.journey` (default `"login"`). New `Finding` model. `Result` gains `journey`, `findings` (max 50), `cost_microusd`, `input_tokens`, `output_tokens`, and severities `low`, `medium`, `critical`. Old saved results still load. |
| `src/api/app.py` | `create_app(..., benchmark="login-fixture"\|"shop")` or env `QA_BENCHMARK_KIND`. Shop mode registers `benchmark.shop.detector:baseline_factory`. The login fixture rejects non-login journeys with 422. New `GET /jobs/{id}/report`. A verifier task runs beside the dispatcher, and `/health` returns 503 if it dies. |
| `tests/harnesses/test_team_agent.py` | Only the `retry_safe=True` line (on the integration branch). |

Contract v2 is a **minimal subset**. `docs/CONTRACTS_V2.md` ("Implemented subset") says what is in and what is still open.

## 4. How your issues plug in

### 4.1 #3 / #5: agent harnesses on the shop

What exists:

- **The trusted browser factory.** `src/browser/tools.py: gateway_factory(scope, artifacts, secrets, controls)` returns the `BrowserFactory` your `AgentHarness` expects.
  - `observe()` and `activate(control)` return dicts `{"text", "evidence_ref"}`, which your harness already validates into `Observation`.
  - `evidence_ref` is `"<job>/<attempt>/<NNN>-<label>.png#actions=<first>-<last>"`. It is `None` when a control was blocked or failed.
  - Text is capped at 1500 characters, secrets are redacted, and the text is untrusted.
- **Named controls per journey.** `benchmark/shop/controls.py: SHOP_CONTROLS[journey]` has 7 login, 7 search and 12 cart controls. Every set fits your harness's limit of 16 controls with names matching your regex. Pass `tuple(SHOP_CONTROLS[journey])` as `controls` and `SHOP_CONTROLS[journey]` to `gateway_factory`.
- **The synthetic secret.** `{"qa_password": "demo-password"}`. Controls reference it by name, and the gateway fills it only into `input[type=password]`.
- **Working proof.** `tests/integration/test_pipeline.py` (#24) drives your `AgentHarness` with a scripted model through the gateway and verifier. It skips until #15 is importable, and passes on #25.

What `TeamAgentWorker` (`src/harnesses/team_worker.py`) still needs before its results can be verified:

1. **An objective per journey.** It is hard-coded to login. Use `task.request.journey`.
2. **Controls per journey,** as above, instead of the login-only set.
3. **Findings.** When the outcome is `bug_candidate`, emit `Finding(finding_id="f1", journey=task.request.journey, title=<short>, claim=<observed[:500]>, evidence_ref=result.evidence_ref)`. `AttemptResult.evidence_ref` is already in gateway format, so it passes straight through. Without a finding, the report is empty.
4. **Cost.** `v1_result_requires_zero_cost` predates v2. `Result.cost_microusd`, `input_tokens` and `output_tokens` now exist, so carry them through, ideally after #7 reserves them. `AttemptResult` has no token counts yet.
5. **A factory string,** like `benchmark.shop.detector:baseline_factory`, so `create_app` can register it through `ProcessWorker`. The factory signature is `(origin: str, artifacts: str) -> Worker`.
6. **The hidden-knowledge rule.** A worker must never import `benchmark.shop.oracles`, `.defects`, `.manifest`, `.scoring` or `.app`. Copy `test_detector_never_imports_hidden_knowledge` (`tests/benchmark/test_detector.py`) for each new worker module.

For #5, the production harness (Codex CLI is the proposed candidate, and instructor approval is pending): the gateway must be its only browser. No shell, filesystem or provider credentials may go into its tools (`AGENTS.md`). A real run needs explicit provider, model and budget approval.

### 4.2 #6: supervision (your #16)

`ProcessWorker(name, factory="module:function", config={"origin", "artifacts"}, artifacts=root)` is how `create_app` registers both the login worker and the shop detector. The shop detector returns `status`, `cancel` and `resume` like the login worker. Verification is not a worker: `VerificationService` is a plain asyncio task beside your dispatcher. It reads `jobs` read-only and writes its own `reports` table (ADR-011).

### 4.3 #7: cost ledger and escalation

- `Result.cost_microusd`, `input_tokens` and `output_tokens` exist and default to 0. The baseline detector and the verifier cost nothing (deterministic oracles), so the ledger only has to cover model workers.
- `src/harnesses/contracts.py: Pricing.reservation` is your existing hook for reserving before a call.
- **Escalation views.** Elad owns the web tier (`frontend/web/app.py`) and will build the approval views once your API exists. The web tier needs:
  - a list of pending approvals per tenant, with action, scope, amount and expiry;
  - approve and deny endpoints. The web tier adds login and CSRF; the API should still record who decided and when.

  Propose the shape on the PR and Elad will build the web side.

### 4.4 #10: evaluation runner

- **Scorer.** `benchmark/shop/scoring.py` (#27), documented in `docs/EVALUATION_SCORING.md`.
  - `score_scenario(scenario, journeys_run, reports)` returns a `ScenarioScore`.
  - `summarize(scores)` returns recall, post-gate precision, clean false-positive rate and reproduction rate, each with its numerator and denominator. A rate is `None` when its denominator is 0.
  - `reports` are the dicts `ReportStore.get(job_id, attempt)` returns.
  - It raises `ScoringError` on unknown oracles, findings outside the scored journeys, malformed reports and duplicate scenarios. It never skips them silently.
- **Hidden manifest.** `uv run python -m scripts.make_manifest ~/qa-private/manifest.json` writes 9 clean scenarios and 12 single-defect ones. `load_manifest` refuses a path inside the repo. Put only `manifest_hash(path)` in receipts.
- **Per trial.** Build a shop with that scenario's defects: `create_shop(frozenset(scenario.defects))`, or the `BENCHMARK_DEFECTS` env var with `scripts.run_shop`. Reset through the admin port (`POST {admin}/reset`) between trials.
  - Offline evaluation should construct `Verifier` with a real reset, as `scripts/demo_pipeline.py` does.
  - The API's verifier deliberately does not reset (ADR-011).
- **Baseline arm.** The no-cost `BaselineDetector` finds 10 of 12 seeded defects with 0 false positives on the clean shop. It misses `search.drops_last_result` and `cart.discount_applied_twice`, and the tests pin that as `MISSED`. It makes a fair floor or control arm. It is not evidence of agent quality.
- **No paid calls** without explicit approval (`AGENTS.md`). The scorer and all fixtures run offline.

### 4.5 #12: demo

```bash
uv run python -m scripts.demo_pipeline
```

```bash
BENCHMARK_DEFECTS=cart.total_ignores_quantity uv run python -m scripts.run_shop --port 8001 --admin-port 8002
```

```bash
QA_BENCHMARK_KIND=shop uv run uvicorn src.api.app:app --host 127.0.0.1 --port 8000 --workers 1
```

```bash
uv run python -m frontend.web.users alice --tenant team-a
```

```bash
uv run python -m scripts.run_web --port 8003 --api http://127.0.0.1:8000
```

- Run every command from the repository root. `ProcessWorker` starts workers with `python -m` and an env allowlist that drops `PYTHONPATH`, so from another directory jobs fail with `worker_failed` within milliseconds.
- `run_web --target` defaults to `http://127.0.0.1:8001`, the same as the API's `QA_BENCHMARK_URL`. If you move the shop, change both, or the API refuses every job.
- `demo_pipeline` runs the whole chain offline, once seeded and once clean, and writes Markdown reports.
- The next two commands start the shop and the API in shop mode (from the #26 branch).
- `frontend.web.users` creates a web user; it prompts for a password.
- `run_web` starts the web tier, which shows verified findings once a job's report exists.

## 5. Gotchas that cost time

- **Slow-CI browser races.** Timing bugs that only show up in CI reproduce locally in a CPU-limited Linux container. Use `mcr.microsoft.com/playwright/python:v1.65.2-noble` with `--cpus 0.5 --user pwuser --security-opt seccomp=unconfined`, install uv with `pip --user`, then run `uv sync --frozen --python 3.12`. That's how the gateway redirect race was found and fixed (#18, commit `15793ea`).
- **Redirects.** Never return a raw 3xx to Chromium from a route handler. The next hop bypasses routing (ADR-010, `docs/BROWSER_GATEWAY.md`).
- **Scripts** run as modules (`python -m scripts.X`), so repo imports resolve.
- **Ruff.** "N unsafe fixes available" can hide real errors such as F841 in the same output. Read the whole output.
- **Job ids** are 32-character hex (`uuid4().hex`). `Candidate` rejects anything else, and `gateway_factory` uses `assignment.job_id.hex`.
- **Test time.** The full suite takes about 3 minutes locally, because many tests drive real Chromium.
- **Dev log conflicts.** `docs/AGENT_DEVELOPMENT_LOG.md` conflicts on almost every merge. Resolve by keeping both sides.

## 6. Open decisions (both of us)

1. **Claim attribution in verification** (blocks freezing #10's numbers). The verifier runs every oracle of the journey and credits the first failure to the claim. Strict xfail: `tests/verification/test_verifier.py::test_unrelated_claim_is_not_credited_with_another_defect`. The options are in `docs/EVALUATION_SCORING.md`. Elad recommends labeling recall "journey-level" now, adding a fixed vague-claim control arm, and moving to replay binding later.
2. **Named controls vs discovered elements.** Hand-written controls encode test design and overlap with what the oracles exercise. Discovered-element mode is the alternative (`docs/CONTRACTS_V2.md`). This affects how fair the single vs multi comparison is.
3. **The rest of Contract v2:** everything listed as open in `docs/CONTRACTS_V2.md`.
4. **OS-level egress isolation review.** The gateway is application-level only (`docs/BOUNDARY_OF_TRUST.md`). External targets stay out until this is reviewed.
5. **Verification isolation for targets with global server state** (ADR-011 limit).

## 7. Working agreement

- **Test-first, per #17:** write the test, watch it fail for the expected reason, implement, and log the red and green runs. A review finding needs a failing test or a reproduction.
- **Elad's branches:** to change one, comment on the PR or ask. Don't push to it. Elad does the same for yours.
- **Shared branches:** fixes on lower stacked branches are merged upward, never rebased.
- **Dev log:** record your episodes in `docs/AGENT_DEVELOPMENT_LOG.md`, including "Human review: none yet" when that's true.
