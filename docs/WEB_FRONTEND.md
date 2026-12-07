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
  - *New job:* each journey is a choice with one line on what it does. Nothing is chosen in advance, unless the runner offers only one journey. An authorization attestation is required. The target is the operator's configured origin and is never read from the form.
  - *Job list:* each job's id, journey, start time (UTC), state as a colored badge, and number of verified findings. The whole row opens the job. With no jobs, the page offers "Start your first check".
  - *Job page:* titled by journey ("Cart check"), with the job id, start time and attempt above. Then the state and target, a four-stage progress strip (Queued, Detector exploring, Independent check, Done), a cancel button while active, and automatic refresh every 2 seconds until done. A cancel that arrives after the job finished says so instead of reloading silently. The detector's timeline is folded away.
  - *Summary:* one plain sentence answers the page's question. For example: "1 confirmed problem: Subtotal does not match line items.", "No confirmed problems. The verifier rejected 1 of the detector's claims." or, while verifying, that independent verification is running. It never says a site is clear. Once the verifier has reported, number tiles follow: verified findings, worst severity, detector claims, and the detector's run time from the job's trace. The run time is left out when the trace lacks it.
  - *Journeys:* the form offers the journeys the runner was started with. `scripts.run_web` defaults to every journey `QA_BENCHMARK_KIND` runs (shop: Login, Search, Cart; login fixture: Login). `--journeys` narrows it.
  - *Verified report:* reproduced findings come first. Each one shows:
    - its severity, spelled out in a badge, so color is never the only signal;
    - its oracle;
    - expected and observed values, side by side;
    - the steps the verifier replayed;
    - its own screenshots;
    - the detector's own sentence, labeled "Detector's note (not independently checked)".

    The verifier's screenshots come first. The first one is shown at full size from its top left, in a frame that crops it rather than shrinking it, with a note saying so. The rest follow as small thumbnails, the detector's last. Each screenshot's caption comes before it, and the image links to the full-size file. The evidence route still addresses each one by its index in the report.
  - *Detector output:* the detector's outcome, steps and last screenshots follow. Until the verifier reports, or when verification is not configured, they sit under a "Not independently verified" banner. Once it reports, they fold into a "Detector's raw output" section, with a note that only the verified findings were independently checked. Rehearsals of the outside-user session showed that the banner, left under a reproduced finding, read as the tool being unsure, and that the detector's internal step names were noise next to the verified finding. Steps that name a shop control of the job's journey (`set_mug_quantity_two`, or `Activate set_mug_quantity_two` from a model harness) are written out as the actions that control performs, in the same words as the verifier's replay steps. Other steps are shown as written.
- **Artifacts:** only `.png` screenshots that the job's own result lists, resolved inside that job's artifact directory. Traces are never served, because they record typed values.
- **Finding evidence:** `/jobs/{id}/findings/{n}/evidence/{m}` addresses evidence by its index in the job's report, never by path. It serves only non-sensitive screenshots, inside the detector or verifier artifacts root (`<artifacts>/verification`, as the API writes it). A detector reference must belong to the same job, and the file's SHA-256 must still match the report, so a screenshot changed after verification is not shown.
- **Headers:** a strict Content-Security-Policy, `X-Frame-Options: DENY`, `nosniff`, `no-referrer` and `no-store`.
- **Look:** one stylesheet, `frontend/web/style.css`, inlined into every page, because the policy allows inline styles only. It uses system fonts only: the platform's sans at heavy weights for headings and the summary sentence, the same family for the interface, and monospace for ids, targets and expected and observed values. The pages are grey, white and black, and colour is kept for outcomes: the job summary is a solid block in its outcome's colour with white text, and `tests/frontend/test_web_outcome.py` checks that every piece of that text keeps WCAG AA contrast (4.5:1) in light and dark. It follows the system's light or dark setting. The pages have no scripts. They fit a 375-pixel phone without sideways scrolling, and `tests/frontend/test_web_layout.py` checks that in Chromium. Every page has a skip link, one heading, a label on every control and a visible focus outline. The web tier reads the stylesheet at startup, so restart it after editing the file.

The web list, detail and status endpoint report `VERIFYING` while the shop's independent report is pending. If the report has not arrived two minutes after the detector completed (`verification_timeout_seconds`), they report `UNVERIFIED` instead: the page says verification did not finish, that nothing on it is confirmed, and stops refreshing. A report that arrives later still replaces it on the next load. The raw API exposes detector execution separately. Verified screenshots have visible Detector or Verifier captions. A loopback API outage (refused, timed out or dropped connection) returns a controlled 502 on every page and screenshot route, with no automatic retry of writes.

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

## Swarm

On the benchmark shop, choose **Swarm** in the mode picker or use **Run all three (Swarm)**
on the standard form. Both submit the authorization and CSRF token through the Swarm launch
handler. The web tier calls the API's `POST /batches`, which enqueues one non-retryable job
per journey under one batch id (`ControlPlane.submit_specialists`). It records the batch and its
three jobs for the user's tenant in one transaction (`batches` table in the web database, created
on startup, so an older `web.sqlite3` keeps loading), then redirects to `/swarm/{batch_id}`.
That page shows the Authentication Agent (Login), Search Agent (Search) and Commerce Agent
(Cart). Each card links to the job, shows its state and displays the Independent Verifier's result. It refreshes every 2 seconds while any job is
active or verifying. **Cancel all** posts to `/swarm/{batch_id}/cancel`, which cancels each active
job through the API's job cancel. Another tenant's Swarm answers 404, as a job does, and a
logged-out client is sent to the login page. The jobs run at the same time only if the API has
lanes for them: `./start.sh --concurrency 3` (`QA_CONCURRENCY`).

Swarm jobs are non-retryable by design, even with the baseline detector, whose single jobs are
retry-safe. `submit_specialists` enqueues each specialist with `retry_safe=False`, so if a Swarm
job's lease expires (its worker crashed or stalled), the job ends `FAILED` with
`lease_expired` instead of being run again. Start a new Swarm, or the one journey as a single job, to try again.

**One live run (2026-12-06).** Approved by Elad ("you ae allowed to run a live swarm run"), at `b0c5166` on macOS: `./start.sh --seed-cart --concurrency 3 --ai-model --ai-job-cap-usd 0.15 --ai-total-cap-usd 0.40` with a fresh state directory, and the Swarm started through the API's `POST /batches` (Login, Search, Cart). All three jobs began at 04:34:41 UTC and were `COMPLETED` by 04:34:56, so they ran at the same time. Login and Search passed; Cart returned a high-severity bug candidate on the shop seeded with the Cart total defect, evidence at the `set_mug_quantity_two` step, `not_independently_verified` as every product-path finding is. Ledger: 27 requests, all settled, $0.045141 at the rate card ($0.020922, $0.012745 and $0.011474). This is informal product evidence, not part of any study. The receipts stay outside the repository.

If the API starts a Swarm but answers with an id the web tier does not accept, the web tier still
records every well-formed job id for the user, so nothing that is running is hidden. With a good
batch id it records the batch and shows its page with the jobs it could record. With a bad batch
id it answers 502, names that id (escaped), and points to the Jobs page, where each job can be
opened and cancelled.

The specialists use separate contexts and each job gets its own report. Swarm uses the existing
per-job budgets and total AI run cap. Cancel all uses the existing per-job cancel route.

## Not done

- **Outside-user trial:** `tests/integration/test_documented_quickstart.py` runs the commands above as written (only the ports changed) and drives a real browser to a verified Cart finding. No real outside user has tried the quickstart yet.
- **Next.js:** later, per the issue.

The shared presentation and visual checks are described in [Premium workspace presentation](PREMIUM_UI.md).
