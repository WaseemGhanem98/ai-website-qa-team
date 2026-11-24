# AI Website QA Team

Columbia University · Agentic Engineering · TischTeam
Waseem Ghanem (`WaseemGhanem98`) and Elad Hirsh (`Eladhirsh`)

A proposed autonomous website QA product with an L4 control plane coordinating team-built and production agent harnesses. The workload and updated course spec approvals are recorded in [Instructor approval](docs/INSTRUCTOR_APPROVAL.md).

## Current scope

Implemented: FastAPI API, SQLite persistent FIFO queue, transactional dispatch, worker registration, status/attempt traces, cancellation, timeout, sanitized failure records, explicit restart-from-step-one resume, structured results, and a deterministic Playwright Login worker against a controlled local website. Healthy and seeded broken login both produce screenshots and Playwright traces. A completed job means execution completed; a bug candidate is **not independently verified**.

Planned: AI harnesses, parallel specialists, production adapter, independent reproduction gate, shared cost reservations, escalation UI, Search/Cart, web frontend, evaluation. This is a development foundation, not the complete L4 deliverable or a public testing service. No paid API calls are needed. See [architecture](docs/ARCHITECTURE.md) and [requirements](docs/COURSE_REQUIREMENTS.md).

## Setup

Python 3.12 and [uv](https://docs.astral.sh/uv/) are required. On Linux, Chromium may require system libraries. Run as an unprivileged user with a working Chromium sandbox; do not disable it to bypass launch failures.

```bash
git clone https://github.com/WaseemGhanem98/ai-website-qa-team.git
cd ai-website-qa-team
git checkout foundation/bootstrap
uv sync --frozen
uv run playwright install --with-deps chromium
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run mypy
```

In terminal 1:

```bash
uv run uvicorn benchmark.demo_website.app:app --host 127.0.0.1 --port 8001
```

In terminal 2:

```bash
uv run uvicorn src.api.app:app --host 127.0.0.1 --port 8000 --workers 1
```

In terminal 3:

```bash
uv run python scripts/demo.py
```

To show the defect, stop terminal 1 and restart it with:

```bash
BENCHMARK_BROKEN_LOGIN=1 uv run uvicorn benchmark.demo_website.app:app --host 127.0.0.1 --port 8001
```

Run the demo again. Expect `COMPLETED` with `outcome: bug_candidate`, observed `Login rejected`, and verification `not_independently_verified`. Healthy mode produces `passed`. The account `qa-user` / `demo-password` is synthetic, public fixture data.

API docs: http://127.0.0.1:8000/docs. `POST /jobs` accepts `target_url`, `authorized: true`, `journey: login`, and optional `timeout_seconds`. `GET /jobs/{id}`, `GET /jobs/{id}/result`, and `POST /jobs/{id}/{cancel,resume}` expose execution state. Resume only applies to failed, timed-out, or cancelled attempts. Results are unavailable (409) until successful execution completion; unknown IDs return 404.

## Operations and boundaries

Only the exact configured `http://127.0.0.1:8001` benchmark is accepted. This is an explicit local development exception, not a general SSRF policy. Bind both servers to loopback; there is no authentication or tenant isolation. Do not point this service at sensitive local applications or expose it remotely. Browser requests are restricted to one GET benchmark document; external requests, downloads and service workers are blocked at the application layer. OS-level egress isolation remains planned.

`QA_DB`, `QA_ARTIFACTS`, `QA_BENCHMARK_URL` and `BENCHMARK_BROKEN_LOGIN` are documented in `.env.example`; export them explicitly. SQLite state and screenshots/traces go to ignored `var/`. Artifacts may contain synthetic credentials; do not upload raw traces. Retain locally only as long as needed. Run one API process per database on POSIX. Set `QA_CONCURRENCY` to configure the maximum number of concurrent Login subprocesses (default 1, allowed 1–32). Pending jobs survive restart. Expired RUNNING attempts are marked inconclusive and quarantined. Explicit resume is supported for retry-safe fixture attempts with a confirmed stop. See [worker lifecycle](docs/WORKER_LIFECYCLE.md).

No Docker Compose is introduced yet: two local processes suffice and preserve the host Chromium sandbox. No license is granted yet: this private academic repository contains graded work; both authors should agree on distribution terms before adding a license. No Studio 6 source or datasets were copied.

## Collaboration and documentation

Use branches and PRs; `main` requires one approval and the `checks` CI job, including for administrators. Elad’s write access is confirmed; issues are assigned to both confirmed collaborators. Proposed ownership is not evidence of acceptance. Follow [AGENTS.md](AGENTS.md), [team responsibilities](docs/TEAM_RESPONSIBILITIES.md), [roadmap](docs/ROADMAP.md), and [development evidence](docs/AGENT_DEVELOPMENT_LOG.md). The initial PR must be reviewed and merged by humans.
