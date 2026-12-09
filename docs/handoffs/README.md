# Handoffs for Waseem's coding agents

**Product implementation:** [Multi-agent product and UI handoff for Elad](multi-agent-product/HANDOFF.md).

**Latest: [Round 4 (2026-12-06), model-side reliability](round-4-reliability.md).** Five test-first tasks (W1 to W5). Waseem completed all five; they were merged in #159 on 2026-12-08.

**Before it: [Round 3 (2026-12-04), close the evaluation's weak spots](round-3-evaluation-gaps.md).** Elad's side did about 90%; Waseem had three small tasks.

Below is the historical Round 2 handoff. See [the consolidation inventory](../REPOSITORY_CONSOLIDATION.md) for current integration status and [the current demo plan](../DEMO_PLAN.md) for the supported workflow.

Waseem asked for these on 2026-11-24, for his Codex agents. There is one brief per issue he owns. Each one has the same sections:

- **Goal:** the issue's acceptance criteria, quoted.
- **What exists:** files, functions and tests at `389bff7`.
- **Start here:** files to read first, the exact interfaces, existing test doubles to copy, a focused test command, and pitfalls.
- **What's left:** test-first tasks, in order.
- **Don't** and **Done means.**

Each brief can be given to an agent on its own:

```text
Read AGENTS.md, then docs/handoffs/README.md, then docs/handoffs/issue-07-escalation.md. Check out the branch its "Round 2" section names. Do the first unchecked Round 2 task, test-first, using the gstack skills in "Test-first with gstack".
```

## Round 2 (2026-11-25): one agent per PR

Round 1 produced #50–#55, one PR per issue. Elad reviewed each one (comments, not approvals). Each brief now has a **Round 2** section with the PR's branch, the Round 1 tasks it finished, and the next tasks. The tasks are Elad's confirmed findings, each with its reproduction or the test to write first. Continue on the PR's own branch. Don't start again from #44.

| Order | Brief | Continue on | First task | Blocked on |
|---|---|---|---|---|
| 1 | [#7](issue-07-escalation.md) | #54 | Fix: a legacy grant stays usable after its attempt times out (confirmed) | Nothing |
| 1 | [#12](issue-12-demo.md) | #52 | Fix: `demo_check` passes when tests are skipped (confirmed) | Nothing |
| 2 | [#5](issue-05-production-harness.md) | #55 | Answer Elad's four isolation questions in the design note | Nothing. The transport after it waits on the joint design decision |
| 3 | [#3](issue-03-team-harness.md) | #53 | Carry a "scripted, knows expected values" label into receipts | Nothing |
| 3 | [#10](issue-10-evaluation.md) | #50 | Review Elad's #56 (scripted reference on the hidden manifest) | Width rule for 5 and 7 workers (decision 8) |
| 4 | [#6](issue-06-supervision.md) | #51 | Copy specialist requests with `model_copy`, with a field-coverage test | Widths 5 and 7 wait on decision 8 |

**Why this order.** The two confirmed bugs come first. #5 is next because it is the longest path to a second finished harness before 2026-12-11. #3's label unblocks #10's multi-worker arms. #6's remaining work waits on the width rule.

**New since Round 2 was written.** Elad's [#57](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/57) adds the web Approvals views on top of #54, and the #7 brief now has two API tasks it needs.

**Merge conflicts to expect.** #53 and #54 both add a `create_app` keyword argument in `src/api/app.py`. Whichever lands second takes the other by merge, never rebase.

**What the agents have not done yet.** None of the #50–#55 dev-log entries records a gstack skill. Install gstack (below) before Round 2, and log which skill ran at each step.

| Issue | Brief | Where it stood at `389bff7`, before Round 1 |
|---|---|---|
| #3 Team-built harness | [issue-03-team-harness.md](issue-03-team-harness.md) | Built and tested offline. Needs review and merge, plus an opt-in way to register it for every journey. |
| #5 Production harness | [issue-05-production-harness.md](issue-05-production-harness.md) | Instructor accepted Codex CLI by default. Only a mock-backed adapter exists. The isolation design is the next step. |
| #6 Supervision | [issue-06-supervision.md](issue-06-supervision.md) | Mostly done (#16). Specialist fan-out and fan-in for the multi-worker arm is missing. |
| #7 Cost and escalation | [issue-07-escalation.md](issue-07-escalation.md) | Ledger and approvals are done as Python services. Missing: API routes, cancel wiring, web views. |
| #10 Evaluation | [issue-10-evaluation.md](issue-10-evaluation.md) | Runner is done offline. Missing: real arms on the shop, preregistration, attribution decision. |
| #12 Demo and assessment | [issue-12-demo.md](issue-12-demo.md) | `DEMO_PLAN.md` predates the shop, verifier and web tier. Missing: an updated script, a rehearsal and the reflections. |

The deadline is **2026-12-11** (`docs/INSTRUCTOR_APPROVAL.md`).

## Rules every brief inherits

These come from `AGENTS.md` and the team's working agreement. The repo's rules win if anything here disagrees.

- **Test-first, with gstack** (next section). Write the test, run it, confirm it fails for the expected reason, then implement. Record the red run (command and failing test names) and the green run in `docs/AGENT_DEVELOPMENT_LOG.md`. Write "Human review: none yet" when that's true.
- **Mutation-check key protections.** Break the protection on purpose and confirm a test fails. Record it.
- **Before finishing,** run all four: `uv run pytest -q` (about 4 minutes, real Chromium), `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`. Read the whole ruff output: "unsafe fixes available" can hide real errors such as F841.
- **Scripts run as modules:** `uv run python -m scripts.X`.
- **No paid model calls.** None is approved. A live run needs an explicit provider, model and budget from both of you, and `docs/FIRST_MODEL_LAUNCH_READINESS.md` currently says "NOT READY FOR API KEY". Unit tests use no network and no paid API.
- **Loopback targets only.** Don't widen URL support.
- **Elad's branches and files.** Don't push to Elad's branches. Comment on his PR, or open a PR into his branch. Elad owns `benchmark/`, `src/browser/`, `src/verification/`, `src/reporting/`, `frontend/` and the end-to-end tests. Changes to API schemas, integration or security boundaries need joint review.
- **Stacked branches** take fixes by merge, never rebase. The dev log conflicts on nearly every merge: keep both sides.
- **Never commit** `var/`, `.env`, traces, raw sessions, the hidden manifest, or `.claude/` and `.serena/`.
- **No automatic merges.** `main` needs one approval plus CI.

## Test-first with gstack

`AGENTS.md` has both teammates' agents use the same [gstack](https://github.com/garrytan/gstack) loop. As of 2026-11-25, none of the dev-log entries for #44 or #50–#55 records a gstack skill, and #44's says the skills were unavailable. So install them before starting a brief:

```bash
git clone --single-branch --depth 1 https://github.com/garrytan/gstack.git ~/gstack
cd ~/gstack && ./setup --host codex
./setup --status
```

Codex support is experimental in gstack. The skills install under `~/.codex/skills/` with a `gstack-` prefix, so in Codex call `$gstack-verify` (or ask for `gstack-verify` by name). Claude Code calls `/verify`. For each brief task:

| Step | Skill | What to record in the dev log |
|---|---|---|
| Before coding, plan the task and its test list | `$gstack-plan-eng-review` | The test list it settled on |
| Write the failing test, run it, implement | (no skill) | Red run: command, failing test names, failure reason. Then the green run |
| Break the key protection on purpose | (no skill) | The mutation and the test that failed |
| Run lint, format, mypy and the tests until green | `$gstack-verify` | The four results, with platform and Python version |
| Review your own diff before asking for human review | `$gstack-review` | Each finding, and whether it's fixed or why not |
| Push and open the PR | `$gstack-ship` | The PR link. Skip any version or changelog bump it proposes |

A finding without a failing test or a reproduction script is labeled unconfirmed. Run `$gstack-qa` and `$gstack-qa-only` only against the loopback benchmark. If a skill can't run, say so in the log and say what you did instead. Don't log it as done.

## Gotchas for every brief

- **Python 3.12 in every new worktree.** Run `uv sync --frozen --python 3.12` first. Without it, `uv run` can pick a newer interpreter (3.14 did, on 2026-11-24), and results from that run don't count.
- **macOS can't run the broker tests.** On this branch, 18 tests in `tests/control_plane/test_mock_broker.py` fail on macOS (Python 3.12.12, 2026-11-24) with `OSError: AF_UNIX path too long`. macOS limits Unix socket paths to 104 bytes, and pytest's temp directory plus the socket name exceeds that. CI on Ubuntu passes them. Run those tests on Linux, or treat a macOS failure with that message as environmental. Any other error is real.
- **Namespace tests skip** where bubblewrap or user namespaces aren't available. A skip is not a pass. See the #5 brief.
- **The full suite drives real Chromium** and takes about 4 minutes. Use each brief's focused command while iterating, and the full four checks before a PR.

## Which branch to start from

Start from **`readiness/first-model-preflight` (#44)**. These briefs were written against its head, `389bff7`. It contains #32, #40 and #42, plus the changes from Elad's #34–#36, #38, #41 and #43. Those were replayed, so their commit hashes differ from the PRs'.

Elad's PRs that are **not** in #44 yet:

| PR | What it adds | Base |
|---|---|---|
| #39 (latest commits) | Quickstart readiness checks: each server must answer with its own marker, distinct ports, stop early when a server exits | `web/login-rate-limit` |
| #45 | PRD rows for Elad's requirements, each citing a test | `integration/release-readiness` |
| #46 | Web report drops the "not independently verified" banner once the verifier has reported | `web/rejected-claims` |
| #47 | Outside-user session protocol (`docs/OUTSIDE_USER_SESSION.md`) | `e2e/documented-quickstart` |
| #48 | Tests for nine security checks nothing exercised | `integration/release-readiness` |
| #56 | Scripted-reference runner (`scripts/run_baseline.py`) and its hidden-manifest result | `milestone/10-shop-evaluation` (#50) |

## Current PR map

Open PRs as of 2026-11-25. Nothing has merged to `main` since #13 and #14 on 2026-11-22.

```text
main
├── #32 integration/release-readiness   Waseem: the integrated offline demo candidate
│   ├── #33 readiness/verification-attribution   Waseem
│   ├── #34 #35 #36 #43 #45 #48                 Elad: each one small and independent
│   │   └── #36 → #38 → #39 → #47               Elad: web journeys → login limit → quickstart → protocol
│   │             #38 → #41 → #46               Elad: rejected claims → detector label
│   └── #40 → #42 → #44                         Waseem: drafts (attribution → mock broker → first-model preflight)
│                     └── #49–#55               into #44: these briefs (#49, Elad) and Round 1 (#50–#55, Waseem)
│                         └── #50 → #56         Elad: scripted-reference runner, into #50's branch
├── #37 docs/instructor-approval        Elad: records the instructor's approval
├── #15 #16 #17 #18 #22 #28             component PRs; #32 already contains them
├── #19–#21 #23 #24 #26 #27 #29–#31     the same, stacked; #32 contains them too
└── #25 integration/all-open-prs        draft preview; #32 excludes it. Close unmerged.
```

The merge strategy is still a joint decision: land #32 as one PR, or land the component PRs one by one. If you take #32 as one PR, merge the small Elad PRs that target it first, then #32; the component PRs it already contains can then be closed. If you go PR by PR, #32's "Future incorporation" section gives the order. Either way, close #25 unmerged.

## Decisions still open (both of you)

An agent must not settle these on its own. Raise them on the PR instead.

1. **Claim attribution.** Journey-level credit versus replay-bound assertion credit (#34, `docs/ATTRIBUTION_PROPOSAL.md`). This blocks freezing #10's numbers.
2. **Named controls versus discovered elements.** This affects whether the single-versus-multi comparison is fair.
3. **The rest of Contract v2** (`docs/CONTRACTS_V2.md`, "open").
4. **OS egress isolation** for anything beyond loopback.
5. **ADR-011,** verification isolation for targets with global server state.
6. **Who owns the Assertion contract** that #40 added.
7. **First model run:** provider, model, budget and run, after the gates in `FIRST_MODEL_LAUNCH_READINESS.md`.
8. **Width rule for 5 and 7 workers.** `submit_specialists` takes one to three journeys. Options: repeated journeys with different seeds, objectives split within a journey, or a redefined condition. It must be frozen in `PREREGISTRATION.md` before data collection.
9. **Web-tier delegation to the operator routes (#54).** Elad built his proposal in [#57](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/57): one bearer token per web operator identity, only the listed operators may decide, and CSRF covers the decision POST. Accept it or change it there.
