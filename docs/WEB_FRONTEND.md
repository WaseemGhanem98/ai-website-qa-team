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
  - *Result:* outcome, expected and observed values, steps and screenshots, under a "Not independently verified" banner.
- **Artifacts:** only `.png` screenshots that the job's own result lists, resolved inside that job's artifact directory. Traces are never served, because they record typed values.
- **Headers:** a strict Content-Security-Policy, `X-Frame-Options: DENY`, `nosniff`, `no-referrer` and `no-store`.

## Run it

```bash
uv run uvicorn benchmark.demo_website.app:app --host 127.0.0.1 --port 8001
uv run uvicorn src.api.app:app --host 127.0.0.1 --port 8000 --workers 1
uv run python -m frontend.web.users alice --tenant team-a
uv run python -m scripts.run_web --port 8003 --api http://127.0.0.1:8000
```

## Not done

- **Escalation views:** need #7.
- **Search and Cart journeys:** need the multi-journey contract.
- **Verified report view:** needs the #20 gate wired into the pipeline.
- **Login rate limiting and an outside-user onboarding test:** not done yet.
- **Next.js:** later, per the issue.
