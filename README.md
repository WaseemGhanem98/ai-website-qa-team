# AI Website QA Team

Columbia University · Agentic Engineering · TischTeam
Waseem Ghanem and Elad Hirsh

The local web application runs Login, Search and Cart checks against a synthetic shop. A FastAPI control plane dispatches supervised workers, and an independent verifier checks candidates in a fresh Chromium context. The signed gate controls which findings appear in the report. The supported demo uses scripted detectors and requires no provider credentials.

**Demo video:** [ai-model-segment.mp4](docs/demo/ai-model-segment.mp4) (64 seconds, on-screen captions, no sound). A live OpenAI `gpt-5.4-mini` run finds a seeded cart bug and the verifier confirms it. It was recorded on 2026-12-03 and added to the repository after the 2026-12-11 deadline.

## Start the offline web application

Set up the locked environment and browser once, then launch the shop, API, and web tier together.

```bash
uv sync --frozen --python 3.12
uv run playwright install chromium
uv run --offline --no-sync python -m frontend.web.users alice --tenant team-a
./start.sh --seed-cart
```

Open the URL printed after the service health checks pass. By default it is
[http://127.0.0.1:8003](http://127.0.0.1:8003). The user setup command is needed only once for
each account. The seeded Cart demo uses the scripted detector. Omit `--seed-cart` for a clean shop.

The launcher runs in the foreground. Press Ctrl-C to stop its services. Logs and persistent data
are under `var/` by default. If a port is occupied, the launcher reports the port and leaves the
existing process alone. Use `./start.sh --help` to choose other ports and a separate `--state-dir`
for a parallel smoke run. Provision any account for that run using the same directory's
`web.sqlite3` through the user setup command's `--db` flag.

### Run all three journeys at once (Swarm)

```bash
./start.sh --seed-cart --concurrency 3
```

On the launch page, confirm authorization and choose **Swarm**. The standard launch form
offers **Run all three (Swarm)**. The Authentication Agent tests Login, the Search Agent tests
Search, and the Commerce Agent tests Cart. The Swarm page shows one card per job with its state and verified result, refreshes itself while any job is
running, and has a **Cancel all** button. `--concurrency` takes 1 to 3 and defaults to 1, which
runs the three jobs one after another. The Swarm runs on the benchmark shop only. With
`--ai-model`, a Swarm makes three paid checks, each under the per-check cap.

A Swarm is three independent jobs, not a team: the specialists share no context, there is no
combined or deduplicated report, no spend fence for the Swarm as a whole beyond the run cap, and
Cancel all is the existing per-job cancel applied three times, with no new mid-call process
cancellation. Those are the larger handoff in PR #136.

## Test a real open-source shop (Django Oscar)

The same pipeline can check the Search and Cart of an unmodified [Django Oscar](https://github.com/django-oscar/django-oscar) 4.2.1 shop on loopback. Install it once. This downloads the packages pinned in `benchmark/oscar_site/requirements.txt` from PyPI into the git-ignored `var/oscar`, and seeds three products and the SAVE10 voucher:

```bash
uv run python -m scripts.setup_oscar
```

```bash
./start.sh --site oscar
```

Oscar mode runs the Search and Cart journeys. Search types queries into the search box in Oscar's page header. There is no Login journey for Oscar: it would need Oscar's `/accounts/` pages, which the scope denies. Its controls, checks and oracles in `benchmark/oscar/` were written for Oscar's pages, so this is still a scripted, site-specific run, not arbitrary-URL support. Nothing in Oscar is changed to plant a defect, so the expected result is "No problem confirmed". A finding here would be a real Oscar bug, or a false alarm by the tool.

## Deep Scan one journey with three agents

Deep Scan assigns the same Login, Search or Cart journey to three agents. **Explorer**
prioritizes functional testing of the standard flow, **Challenger** tests edge cases and recovery,
and **Inspector** checks consistency across equivalent inputs, navigation, or session changes.
Each chooses its own actions with a separate sandboxed detector, browser session and OpenAI
conversation. The **Independent Verifier** replays every candidate, and the report groups
verified duplicates while retaining each agent's evidence.

After approval for OpenAI gpt-5.4-mini and the intended spending limits, launch on a Linux host
that supports the existing bubblewrap detector sandbox and sandboxed Chromium. Supply both
Deep Scan limits explicitly alongside the normal [AI setup](#run-with-an-ai-model-paid-opt-in).

```bash
./start.sh --ai-model --concurrency 3 \
  --deep-scan-cap-usd APPROVED_SCAN_CAP --deep-scan-total-cap-usd APPROVED_DEEP_SCAN_TOTAL
```

On **New check**, select **Deep Scan**, pick a journey and launch the three-agent fleet. The
shared cap includes outstanding provider holds. The Deep Scan total persists across launches
and restarts using the same state directory. Solo and Swarm use their existing AI limits.
Results show settled costs and outstanding holds separately. The Jobs page links to past scans.

The dashboard compares same-target, same-journey AI Solo runs launched through this version with
Deep Scan. These are informal comparisons. A controlled comparison requires equivalent scenarios,
model versions and verification rules, repeated trials, and equal total budgets.

## Run with an AI model (paid, opt-in)

`--ai-model` replaces the scripted detector with OpenAI `gpt-5.4-mini-2026-03-17` on the benchmark shop. The model gets the journey's objective and the shop's named controls, chooses which to use, and reports a pass or a bug candidate. The independent verifier then replays any claim in a fresh browser, as it does for the scripted detectors ([ADR-012](docs/DECISIONS.md)).

1. Create a new OpenAI API key for this project. Never reuse a key that has been pasted into chat, email or a repository. Copy it, then save it without it entering your shell history:

   ```bash
   pbpaste > var/openai-api-key
   ```

   ```bash
   chmod 600 var/openai-api-key
   ```

2. Start the app with the seeded Cart defect:

   ```bash
   ./start.sh --ai-model --seed-cart
   ```

   The launcher refuses to start if the file is missing, shared with other users or not a single line.

**Spending.** The defaults are $0.50 per check and $5.00 in total, the caps approved for the demo (`--ai-job-cap-usd`, `--ai-total-cap-usd`, at most $20). The model is called through OpenAI's Responses endpoint with low reasoning effort, because OpenAI allows reasoning with function tools only there. Before each call, its worst case (32,000 input tokens at $1 per million and 2,048 output tokens, reasoning included, at $5 per million, about $0.042) is reserved in the budget ledger in `var/qa.sqlite3`. A check that would exceed either cap stops before the call. Calls are settled at that rate card, which is above OpenAI's list price of $0.75 and $4.50, so the ledger overstates spend. The job page shows each check's spend. Restarting with the same total cap keeps counting against it. In the 2026-12-03 live runs, a Cart check cost $0.01 to $0.03.

**What is sent to OpenAI:** the system prompt, a general test plan for the journey (`TEST_PLANS` in `src/harnesses/live_shop.py`), the control names and the text of the benchmark pages the model observes (synthetic data). The key travels only in the request header. The test password is never offered to the model, and the model has no way to choose a URL.

**Limits.** This is a demonstration path on your own machine. The worker process reads the key, and nothing restricts its network to OpenAI, so it is not the isolated launch described in [FIRST_MODEL_LAUNCH_READINESS.md](docs/FIRST_MODEL_LAUNCH_READINESS.md), which is still not ready. Spend is metered by our rate card. One day, 2026-12-04, has been checked against OpenAI's usage export and matched exactly; the $17.55 spent before that has not ([USAGE_RECONCILIATION.md](docs/USAGE_RECONCILIATION.md)). A model's choices vary between runs, so a few runs are not an evaluation. The Cart test plan was tightened after watching live runs on this same seeded defect, so those runs are not held-out evidence (see the development log, 2026-12-03). The Oscar shop still uses the scripted detector.

**Evaluate it.** `scripts/run_model_eval.py` runs a preregistered matched comparison on a hidden manifest, with the same model, plans, verifier and trial budget in both arms: one agent against three journey specialists by default, or five against seven rotating specialists with `--widths 5,7`. Use `--dry-run` first: it mocks the provider and costs nothing. The 2026-12-03 run (126 trials, $5.74) found 24/36 and 26/36 seeded defects, published nothing on 54 clean trials, and showed specialists finishing in half the time with no difference in detection ([MODEL_EVALUATION.md](docs/MODEL_EVALUATION.md)). The 2026-12-03 run at widths five and seven (126 trials, $10.74) found 26/36 and 27/36. That is no significant gain over three specialists, with more duplicate findings and a higher cost per defect ([MODEL_EVALUATION_WIDE.md](docs/MODEL_EVALUATION_WIDE.md)).

## Run the supported offline demo

Use the protected `main` branch for development and the offline demo. [PR #67](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/67) consolidated the supported implementation. From the repository root, with Python 3.12, uv and a working Chromium sandbox:

```bash
uv sync --frozen --python 3.12
uv run playwright install chromium
uv run --offline --no-sync python -m scripts.demo_check --isolated
```

Use an unprivileged Linux account. The isolated rehearsal needs working Linux namespaces, bubblewrap and Chromium system libraries. The script stops if preflight or a required test fails. See [web setup](docs/WEB_FRONTEND.md#run-it) for the three loopback services and browser sign-in. The seeded Cart run verifies a quantity-total finding. The clean counterpart reports zero verified findings.

The web job list, detail and status endpoint show `VERIFYING` while the independent report is pending. The raw API's `COMPLETED` is the detector lifecycle state. The original Login-only fixture has no independent verifier. The web report says so for that mode.

## Boundaries and experiments

- Keep the shop, API and web service bound to loopback. The web tier authenticates users and scopes job access to their tenant. The raw job API trusts its local caller. The operator API requires explicit per-operator configuration. Web approval delegation needs separate review.
- The signed report distinguishes findings, rejected claims and undecided claims. Evidence captions show whether the detector or verifier captured each screenshot. Keep raw traces and artifacts local.
- The opt-in fake-executable Cart comparison runs with `uv run --offline --no-sync python -m scripts.demo_check --isolated --experimental`. It validates the same offline contract with synthetic usage. The supported web demo runs without the experimental executable.
- **NOT READY FOR API KEY.** See [first-model launch readiness](docs/FIRST_MODEL_LAUNCH_READINESS.md) for the missing production controls. Scripted and fake-executable results provide offline system evidence only.

## Development

```bash
uv run --offline --no-sync pytest -q
uv run --offline --no-sync ruff check .
uv run --offline --no-sync ruff format --check .
uv run --offline --no-sync mypy
```

See [architecture](docs/ARCHITECTURE.md), [demo plan](docs/DEMO_PLAN.md), [course approval](docs/INSTRUCTOR_APPROVAL.md) and [development evidence](docs/AGENT_DEVELOPMENT_LOG.md). Use branches and PRs. GitHub requires current passing checks before merging to `main`. Shared security and live launch decisions still require agreement from both owners.
