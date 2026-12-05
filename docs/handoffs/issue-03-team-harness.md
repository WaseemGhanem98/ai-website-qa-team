# #3: Team-built agent harness

Read [README.md](README.md) first. It has the rules, the branch to start from and the open decisions.

## Goal (from the issue)

> Worker start/status/cancel/resume contract tests pass; prompt injection cannot expand tools; no paid calls without explicit provider/model/cap approval.

The instructor accepted "our newly written agent loop" as the team-built harness (`docs/INSTRUCTOR_APPROVAL.md`, question 1).

## What exists (at `389bff7`)

- **`src/harnesses/agent.py`: `AgentHarness`.** A bounded turn loop with one validated tool call per turn and `observe()` / `activate(control)` tools only. There is no navigation, selector, typed input or shell. Unknown tools, unknown controls and extra arguments stop the attempt. `docs/TEAM_HARNESS.md` describes it.
- **`src/harnesses/team_worker.py`: `TeamAgentWorker`.** Wraps the harness as a V1 `Worker`. It already does the things the Nov 22 handoff listed as missing:
  - per-journey objectives for login, search and cart;
  - `Finding` on `bug_candidate`;
  - cost and token projection.

  Its name was `team-agent-login` at `389bff7`. #53 renamed it to `team-agent`.
- **`src/control_plane/isolated_team.py`: `IsolatedCartWorker`.** Runs the agent in a bwrap sandbox with a mock broker, **Cart only** (`isolated_cart_scope_denied` for anything else). It isn't registered by `create_app`. `docs/ISOLATED_MOCK_EXECUTION.md` describes it.
- **Browser side (Elad's).** `src/browser/tools.py: gateway_factory(scope, artifacts, secrets, controls)` is the only browser. Named controls come from `benchmark/shop/controls.py: SHOP_CONTROLS[journey]`.
- **Tests.** `tests/harnesses/test_team_agent.py` covers:
  - dispatch, cancel, resume and timeout (`test_worker_dispatch_and_resume_after_cancel`, `test_direct_worker_cancel`, `test_attempt_timeout_releases_gateway`);
  - rejections that never reach the browser (`test_rejections_do_not_reach_browser`);
  - budget before each call and mock OpenAI transport.

  `tests/integration/test_pipeline.py` drives it through the gateway and verifier with a scripted model.

## Start here

**Read first:** `docs/TEAM_HARNESS.md`, `src/harnesses/contracts.py`, `src/harnesses/agent.py`, `src/harnesses/team_worker.py`, `tests/integration/test_pipeline.py`.

**Interfaces you'll use:**

```python
# src/harnesses/agent.py
AgentHarness(*, model: Model, browser: BrowserFactory, origin: str,
             controls: tuple[str, ...],        # 1-16 unique names
             limits: Limits, trace_root: Path,
             assertion_properties: tuple[PropertyOffer | str, ...] = ())  # see VERIFICATION.md
await harness.run(Assignment(job_id=UUID, attempt=int, origin=str,
                             objective=str, timeout_seconds=float))  # -> AttemptResult

# src/harnesses/contracts.py
Limits(turns=8, actions=6, cost_microusd=0)
Model: has .pricing (Pricing) and async call(system, history, tools) -> ModelCall
ModelCall(name=..., arguments=..., input_tokens=..., output_tokens=...)

# src/browser/tools.py (Elad's): the only browser
gateway_factory(*, scope: Scope, artifacts: Path, secrets: Mapping[str, str],
                controls: Mapping[str, tuple[ActionRequest, ...]], isolate_network=False)

# src/harnesses/base.py: the V1 Worker every worker implements
start(Job) -> Result; status(job_id); cancel(job_id); resume(job_id)
```

**Test doubles that already exist:**
- `FakeModel(*script)` in `tests/harnesses/test_team_agent.py` replays canned replies at zero price.
- `ScriptedModel(*calls)` in `tests/integration/test_pipeline.py::test_runs_inside_the_team_harness_when_available` drives the real gateway on a real shop.
- `shop(*defects)` in the same file starts the shop and its admin port with `tests.conftest.benchmark_server`.

Copy these, don't reinvent them.

**Focused tests:**

```bash
uv run pytest -q tests/harnesses tests/integration/test_pipeline.py tests/benchmark/test_detector.py
```

**Pitfalls:**
- `ProcessWorker` only accepts factory strings matching `module.path:function` (`_FACTORY` in `process_worker.py`). The child imports it with `python -m`, so run from the repo root.
- The factory signature is `(origin: str, artifacts: str) -> Worker`. Both arguments are strings.
- Job IDs are 32-character hex. The gateway uses `assignment.job_id.hex`.
- `TeamAgentWorker` refuses a model with a nonzero reservation unless `gateway_artifacts` is set (`v1_result_requires_zero_cost`). Keep the scripted model at zero price.

## Round 2 (2026-11-25): continue on #53

Work on [#53](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/53), branch `milestone/03-team-harness`, from `fbd6463`. The Round 1 tasks it finished are ticked below. Elad reviewed it at `fbd6463`. The review is a comment on the PR, and the confirmed findings are the tasks here. Use the gstack loop for each task (README, "Test-first with gstack"), and record in the dev log which skill ran.

- [ ] **Label scripted receipts (needed by #10).** `ScriptedShopModel` encodes the expected outcomes (`Total: $24.00` and the rest), so it is the baseline detector driven through the harness. #10 plans to use it for the 3-, 5- and 7-worker conditions until a model is approved. Test first: a receipt from a scripted-team job carries a label such as "scripted, knows expected values", from the worker through to the receipt. Say the same in the class docstring.
- [ ] **A transitive import guard.** The AST test catches only direct `benchmark.shop.*` imports. Nothing leaks today: Elad checked in a fresh interpreter. Add a subprocess check so it stays that way:

  ```python
  subprocess.run(
      [
          sys.executable,
          "-I",
          "-c",
          "import src.harnesses.scripted_shop, sys; "
          "assert not [m for m in sys.modules if m.startswith('benchmark.shop.') and m != 'benchmark.shop.controls']",
      ],
      check=True,
  )
  ```

  Mutation check: add an indirect import of `benchmark.shop.oracles`, and the test must fail.
- [ ] **The conflict with #54 in `src/api/app.py`.** Both PRs add a `create_app` keyword argument in the same place. Whichever lands second takes the other by merge (never rebase) and keeps both. Add a test that `create_app` accepts both arguments together.
- [ ] **Flag the contract change on the PR.** `BrowserTools.observe` and `activate` now return `Observation | dict`. Elad is fine with it, since the harness validates right after, but it's on the joint list.

## Round 1 tasks (written at `389bff7`)

- [x] **Registration for every journey, offline.** Done in #53 (`shop_detector="scripted-team"` or `QA_SHOP_DETECTOR`). `create_app` registers only `benchmark.shop.detector:baseline_factory` in shop mode. Add an opt-in factory string (for example `src.harnesses.team_worker:scripted_factory`, signature `(origin: str, artifacts: str) -> Worker`) that builds `TeamAgentWorker` with a **scripted, zero-cost model**, so the API can run the team agent on Search and Cart without a provider. Test first: a shop-mode `create_app` with that factory completes a Cart job and gets a verified report for `cart.total_ignores_quantity`.
- [x] **Prompt-injection test on the real shop page.** Done in #53. Elad's mutation check confirmed it. The allowlist is the enforcement. Add a test where page text instructs the model to call an unlisted tool or control (an adversarial fixture page, or a scripted model that obeys the injection). Assert the attempt stops and the gateway logged no action. `tests/security/test_adversarial.py` (Elad's) has fixtures to reuse. Add the new test in `tests/harnesses/`.
- [x] **Hidden-knowledge guard.** Done in #53 for direct imports. The transitive check is in Round 2. Copy `test_detector_never_imports_hidden_knowledge` (`tests/benchmark/test_detector.py`) for `src/harnesses/team_worker.py` and `agent.py`. They must never import `benchmark.shop.oracles`, `.defects`, `.manifest`, `.scoring` or `.app`.
- [x] **Rename** Done in #53 (`team-agent`). `TeamAgentWorker.name` from `team-agent-login` now that it runs all three journeys. Check stored worker names in tests first.
- [x] **Refresh `docs/TEAM_HARNESS.md`.** Done in #53. It still says "No gateway implementation … is included here", and the gateway is now wired.

## Don't

- Don't construct `OpenAIModel` with a real key or remove its mock-transport guard. Constructing it alone authorizes nothing, but a live run is out of scope.
- Don't add model-supplied selectors, URLs or input values. The fixed named controls are an open joint decision (README, decision 2).

## Done means

The four checks pass. The new tests have red and green runs in the dev log, and the allowlist mutation is recorded: removing the unknown-control check fails the injection test. The PR goes into `readiness/first-model-preflight` or its successor.
