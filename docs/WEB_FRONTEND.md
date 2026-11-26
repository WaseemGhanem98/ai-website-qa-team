# Web frontend

`frontend/web/` implements the part of Issue #9 that does not depend on unsettled backend contracts. It is a server-rendered web tier in front of the control-plane API.

## Why not Next.js yet

The issue says to introduce Next.js after the backend contracts stabilize. They haven't: #15 and #16 are open, Contract v2 is undecided, and escalation (#7) doesn't exist. The security-relevant part is needed either way: accounts, sessions, job ownership and artifact gating. This tier owns it. A Next.js client can later call it, or replace its pages, without moving those checks.

## What it does

- **Accounts:** PBKDF2-SHA256 password hashes with per-user salts, and equal work for unknown usernames. Add users with `uv run python -m frontend.web.users <name> --tenant <tenant>`, which prompts for the password.
- **Sessions:** random tokens stored only as SHA-256 hashes, cookies `HttpOnly` and `SameSite=Strict` (`--secure-cookies` behind HTTPS), and an 8-hour expiry. Every form carries a per-session CSRF token.
- **Login limits:** failed logins are counted in the web tier's SQLite database, so the counts survive a restart. The limits are 5 per username and 20 per client address, each over a 15-minute window. Past either limit, `POST /login` answers 429 "Too many attempts. Try again later." without checking the password, so a correct password does not get in. Unknown usernames are counted like real ones, so the limit does not reveal which accounts exist. A successful login clears only that username's count, never the client count, so an attacker cannot reset it by logging in to their own account. Expired rows are purged on every write, and stored usernames and addresses are cut to 64 characters.
  - *Behind a proxy:* the client address is `request.client.host`. Behind a reverse proxy every user shares the proxy's address, so the per-client limit becomes one shared limit. Forwarded headers are not trusted, because any client could forge them. `scripts.run_web` starts uvicorn with `proxy_headers=False`. uvicorn's default trusts `X-Forwarded-For` from 127.0.0.1, and on loopback every client is 127.0.0.1, so with the default any client could pick its own client key. `test_documented_runner_ignores_forged_forwarded_addresses` checks this on a real server. If you serve the app another way, turn proxy headers off there too.
  - *Lockout trade-off:* anyone who knows a username can lock it for 15 minutes with 5 bad passwords. For a small team on loopback, that is preferred to unlimited guessing. An internet-facing deployment would need per-account backoff or a second factor instead.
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

The shop with one seeded defect, the API in shop mode, then the web tier. Run each in its own terminal, from the repository root: the control plane starts its workers with `python -m`, so they find the code only from there.

```bash
BENCHMARK_DEFECTS=cart.total_ignores_quantity uv run python -m scripts.run_shop --port 8001 --admin-port 8002
QA_BENCHMARK_KIND=shop QA_BENCHMARK_URL=http://127.0.0.1:8001 uv run uvicorn src.api.app:app --host 127.0.0.1 --port 8000 --workers 1
uv run python -m frontend.web.users alice --tenant team-a
QA_BENCHMARK_KIND=shop uv run python -m scripts.run_web --port 8003 --api http://127.0.0.1:8000 --target http://127.0.0.1:8001
```

Open http://127.0.0.1:8003, log in and start a Cart job. `--target` must be the shop address the API was given in `QA_BENCHMARK_URL`, or the API refuses the job. Without `QA_BENCHMARK_KIND=shop`, the API runs the Login fixture (`benchmark.demo_website.app`) and the form offers only Login.

## Operator approvals (#7)

Opt-in. Start the API with `QA_OPERATOR_TOKENS` (see `docs/BUDGET_AND_ESCALATION.md`), mapping each operator's token to their tenant and, as actor, their web username. Start the web tier with `--operators PATH`, a JSON file mapping each operator's web username to that same token: `{"alice": "<token>"}`. Only the listed users get the **Approvals** link.

```bash
uv run python -m scripts.run_web --api http://127.0.0.1:8000 --operators /absolute/private/web-operators.json
```

- **Approvals** lists the pending requests for the operator's tenant: the job, worker and attempt, the action and resource, the amount, and the time until it expires. Each one has Approve and Deny buttons.
- A decision is a form POST carrying the session's CSRF token. The web tier then calls the API with that operator's token, so the API's audit names the person who decided.
- After a decision the page shows the request's history: who requested it, who decided, and when.
- Refusals are explained: expired, already decided, the attempt no longer running, or the operator being the requester.

**Trust.**
- The bearer tokens stay on the web server. Pages, cookies and redirects never include them.
- Ordinary users get 404 for every approval page.
- Before every approval list, history or decision, the web tier asks the API whose token it is (`GET /operator/identity`). It goes on only if the tenant is the user's tenant and the actor is the user's username, so this works even when the queue is empty. Otherwise it shows nothing and decides nothing (502).
- The web tier refuses to start with operators unless `--api` is a fixed loopback origin: `http://127.0.0.1:PORT` or `http://[::1]:PORT`, with no path or user. The client also refuses to send a token anywhere else.
- The client ignores `http_proxy` and similar variables and follows no redirects, so a token can't be forwarded.
- The token file must be an absolute path outside the checkout: a regular file, not a symlink, owned by the user running the web tier, mode 0600, at most 64 KiB, with no repeated usernames. Anything else stops startup with `invalid_operator_configuration`, which names neither the path nor the contents.

**Limits.**
- The identity check runs on each approval request, not at login. A misconfigured token only shows up when that operator opens Approvals.
- Token rotation means editing both files and restarting both processes.

## Not done

- **Outside-user trial:** `tests/integration/test_documented_quickstart.py` runs the commands above as written (only the ports changed) and drives a real browser to a verified Cart finding. No real outside user has tried the quickstart yet.
- **Next.js:** later, per the issue.
