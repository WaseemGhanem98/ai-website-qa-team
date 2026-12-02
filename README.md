# AI Website QA Team

Columbia University · Agentic Engineering · TischTeam
Waseem Ghanem and Elad Hirsh

The local web application runs Login, Search and Cart checks against a synthetic shop. A FastAPI control plane dispatches supervised workers, and an independent verifier checks candidates in a fresh Chromium context. The signed gate controls which findings appear in the report. The supported demo uses scripted detectors and requires no provider credentials.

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

## Test a real open-source shop (Django Oscar)

The same pipeline can check the Cart of an unmodified [Django Oscar](https://github.com/django-oscar/django-oscar) 4.2.1 shop on loopback. Install it once. This downloads the packages pinned in `benchmark/oscar_site/requirements.txt` from PyPI into the git-ignored `var/oscar`, and seeds three products and the SAVE10 voucher:

```bash
uv run python -m scripts.setup_oscar
```

```bash
./start.sh --site oscar
```

Oscar mode runs the Cart journey only. Its controls, checks and oracles in `benchmark/oscar/` were written for Oscar's pages, so this is still a scripted, site-specific run, not arbitrary-URL support. Nothing in Oscar is changed to plant a defect, so the expected result is "No problem confirmed". A finding here would be a real Oscar bug, or a false alarm by the tool.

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
