# Web frontend

`frontend/web/` implements the part of Issue #9 that does not depend on unsettled backend contracts. It is a server-rendered web tier in front of the control-plane API.

## Why not Next.js yet

The issue says to introduce Next.js after the backend contracts stabilize. They haven't: #15 and #16 are open, Contract v2 is undecided, and escalation (#7) doesn't exist. The security-relevant part is needed either way: accounts, sessions, job ownership and artifact gating. This tier owns it. A Next.js client can later call it, or replace its pages, without moving those checks.

## What it does

- **Accounts:** PBKDF2-SHA256 password hashes with per-user salts, and equal work for unknown usernames. Add users with `uv run python -m frontend.web.users <name> --tenant <tenant>`, which prompts for the password.
- **Sessions:** random tokens stored only as SHA-256 hashes, cookies `HttpOnly` and `SameSite=Strict` (`--secure-cookies` behind HTTPS), and an 8-hour expiry. Every form carries a per-session CSRF token.
- **Tenancy:** the web tier records which tenant owns each job it created. Any job, status, cancel or artifact request for another tenant's job returns 404, never 403, so IDs cannot be probed. The control plane stays tenant-blind and is reachable only on loopback.
- **Workflow:**
  - *New job:* an authorization attestation is required. The target is the operator's configured origin and is never read from the form.
  - *Job page:* state, attempt, a timeline, a cancel button while active, and automatic refresh every 2 seconds until done.
  - *Journeys:* the form offers the journeys the runner was started with. `scripts.run_web` defaults to every journey `QA_BENCHMARK_KIND` runs (shop: Login, Search, Cart; login fixture: Login). `--journeys` narrows it.
  - *Verified report:* reproduced findings come first, each with its oracle, expected and observed values, replay steps, the detector's claim marked untrusted, and its own screenshots. Those are the detector screenshots the finding cites and the verifier's replay and oracle-failure screenshots.
  - *Detector result:* the detector's outcome, steps and last screenshots follow, under a "Not independently verified" banner.
- **Artifacts:** only `.png` screenshots that the job's own result lists, resolved inside that job's artifact directory. Traces are never served, because they record typed values.
- **Finding evidence:** `/jobs/{id}/findings/{n}/evidence/{m}` addresses evidence by its index in the job's report, never by path. It serves only non-sensitive screenshots, inside the detector or verifier artifacts root (`<artifacts>/verification`, as the API writes it). A detector reference must belong to the same job, and the file's SHA-256 must still match the report, so a screenshot changed after verification is not shown.
- **Headers:** a strict Content-Security-Policy, `X-Frame-Options: DENY`, `nosniff`, `no-referrer` and `no-store`.

## Run it

The shop with one seeded defect, the API in shop mode, then the web tier (each in its own terminal):

```bash
BENCHMARK_DEFECTS=cart.total_ignores_quantity uv run python -m scripts.run_shop --port 8001 --admin-port 8002
QA_BENCHMARK_KIND=shop QA_BENCHMARK_URL=http://127.0.0.1:8001 uv run uvicorn src.api.app:app --host 127.0.0.1 --port 8000 --workers 1
uv run python -m frontend.web.users alice --tenant team-a
QA_BENCHMARK_KIND=shop uv run python -m scripts.run_web --port 8003 --api http://127.0.0.1:8000
```

Open http://127.0.0.1:8003, log in and start a Cart job. Without `QA_BENCHMARK_KIND=shop`, the API runs the Login fixture (`benchmark.demo_website.app`) and the form offers only Login.

## Not done

- **Escalation views:** need #7's approval API routes.
- **Login rate limiting and an outside-user onboarding test:** not done yet.
- **Next.js:** later, per the issue.
