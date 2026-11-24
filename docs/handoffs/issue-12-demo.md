# #12: Final demo, reflections and honest assessment

Read [README.md](README.md) first. It has the rules, the branch to start from and the open decisions.

## Goal (from the issue)

> Both harnesses, lifecycle/gate/ledger/escalation shown; measured comparison/reliability and failures documented; each member writes own reflection.

The submission is due **2026-12-11**, with no required format.

## What exists (at `389bff7`)

- **`docs/DEMO_PLAN.md`** is out of date. Its "current foundation demo" is the Nov 21 Login fixture (`scripts/demo.py`, `BENCHMARK_BROKEN_LOGIN=1`). It doesn't mention the shop, the verifier, the signed gate or the web tier.
- **What can be shown today, offline, at no cost:**
  - `uv run python -m scripts.demo_pipeline` runs detector → verifier → signed gate, once seeded and once clean, and writes Markdown reports.
  - The browser flow in `docs/WEB_FRONTEND.md` ("Run it"): shop, API in shop mode, a web user, the web tier. A logged-in user starts a Cart job and sees the verified finding with the verifier's screenshot. `tests/integration/test_documented_quickstart.py` runs exactly those commands.
  - The supervisor's cancel, kill and restart behavior, through the lifecycle tests.
  - The isolated mock Cart run (`tests/integration/test_isolated_mock_broker.py`). Linux x86_64 only; Elad found the sandbox fails closed on arm64 (comment on #44).
- **The outside-user session** (Elad's, #47): `docs/OUTSIDE_USER_SESSION.md` has the script, consent wording and a results table. No session has been run yet. Elad is finding the participant.

## Start here

**Read first:** `docs/DEMO_PLAN.md`, `docs/WEB_FRONTEND.md` ("Run it"), `docs/OUTSIDE_USER_SESSION.md` (on #47's branch, `docs/outside-user-protocol`), `docs/FIRST_MODEL_LAUNCH_READINESS.md`, `docs/PRD.md`, `docs/COURSE_REQUIREMENTS.md`, `tests/integration/test_documented_quickstart.py`.

**The live browser demo, as documented and tested.** Run each in its own terminal, from the repo root:

```bash
BENCHMARK_DEFECTS=cart.total_ignores_quantity uv run python -m scripts.run_shop --port 8001 --admin-port 8002
QA_BENCHMARK_KIND=shop QA_BENCHMARK_URL=http://127.0.0.1:8001 uv run uvicorn src.api.app:app --host 127.0.0.1 --port 8000 --workers 1
uv run python -m frontend.web.users alice --tenant team-a
QA_BENCHMARK_KIND=shop uv run python -m scripts.run_web --port 8003 --api http://127.0.0.1:8000 --target http://127.0.0.1:8001
```

Then open http://127.0.0.1:8003, log in and start a Cart job. The detector finishes in about 2 seconds, and the verifier takes about 10 more. The report shows the verified quantity-total bug with the verifier's screenshot (two $12.00 ceramic mugs, with the total still $12.00).

**Focused tests:**

```bash
uv run pytest -q tests/integration
```

**Pitfalls:**
- `--target` must equal the API's `QA_BENCHMARK_URL`, or the API refuses the job.
- A job on this benchmark finishes in under a second, too fast to cancel by hand. Show cancellation through the tests (`test_owner_can_cancel_a_pending_job`) or by stopping the API's dispatcher.
- On macOS the isolation tests skip. Run the isolated mock Cart demo on Linux x86_64, or say it wasn't shown.

## What's left

- [ ] **Rewrite `docs/DEMO_PLAN.md`** against what exists. For each item the issue names, say whether it is **shown live**, **shown by a test run**, or **not done**:
  - two harnesses;
  - lifecycle;
  - gate;
  - ledger;
  - escalation;
  - measured comparison;
  - reliability.

  Today the honest answers include: the production harness is not done (#5); the escalation API is not done (#7); and there is no model-backed comparison. Don't write planned items as shown.
- [ ] **A rehearsal script,** `scripts/demo_check.py` (or a pytest marker), that starts every demo step from a clean checkout and fails loudly if a step doesn't come up. Reuse the readiness pattern from Elad's #39: each server must answer with its own marker, distinct ports, and stop as soon as a server exits. Rehearse once and record the commit and result in the dev log.
- [ ] **Assessment section.** One table of every final claim, each pointing to its receipt:
  - a test name;
  - a CI run URL;
  - a commit;
  - or an experiment receipt from #10.

  Unbacked claims are removed or marked planned. Include the failures and limits:
  - "NOT READY FOR API KEY";
  - the arm64 sandbox;
  - journey-level attribution;
  - ADR-011;
  - no OS egress isolation.
- [ ] **Reflections.** Each member writes their own. **An agent must not draft Waseem's or Elad's reflection.** Make a template with headings only, at `docs/reflections/README.md`. Optionally add a factual timeline from `docs/AGENT_DEVELOPMENT_LOG.md` (human corrections, failures, reversals) for each person to draw on.

## Don't

- Don't use any third-party website as a fallback target (`DEMO_PLAN.md`, "Rehearsal and fallback").
- Don't show a simulated live success if a browser or model step fails. Show the failure.
- Don't claim outside-user evidence until a real session is recorded in `OUTSIDE_USER_SESSION.md`.

## Done means

The demo plan matches the code. A rehearsal from a clean checkout passes, with the commit recorded. Every claim in the assessment has a receipt. The reflection template exists, and the reflections themselves are left to the people.
