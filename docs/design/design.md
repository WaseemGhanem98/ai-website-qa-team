# Design Doc: AI Website QA Team

TischTeam (Waseem Ghanem, Elad Hirsh) · Dec 7, 2026 · [Spec](spec.md)

## Context and scope

Teams that test web apps with AI agents get bug lists that sound right but often do not reproduce. We built an L4 control plane that runs such agents under budgets, leases and a scoped browser, and publishes only findings an independent verifier reproduces. It replaces the course's example Code Review Pipeline, as approved on 2026-11-22.

The target is a synthetic shop we built and run on the local machine, with 12 defects across Login (3), Search (4) and Cart (5), switched on one at a time; with none on, it is the clean control. Django Oscar, a real open-source shop, is a second target for Search and Cart. Which defect is on in each evaluation scenario lives in a hidden manifest outside the repository.

Everything runs locally: an API process holding the control plane, and a web app, on one machine, plus a Linux host with bubblewrap for the isolated evaluation path. The model provider is OpenAI (gpt-5.4-mini), and Codex CLI 0.153.0 is the production harness.

## Goals and non-goals

**Goals**

- **Trustworthy findings.** Every reported bug is reproduced in a fresh browser and linked to screenshots and replay steps.
- **Bounded autonomy.** Agents act only through a scoped gateway, under time, action and spend limits, with human approval for consequential actions.
- **A controlled comparison.** One agent against teams of 3, 5 and 7 on matched trials and equal budgets, with every denominator reported.
- **A usable product.** An outside user can sign in, start a check, watch it and read the verified report without help.

**Non-goals**

- Testing arbitrary public websites, or penetration testing.
- Bypassing CAPTCHA or MFA, real purchases, or production credentials.
- A verifier that judges claims with a model.
- Proving that more agents are better: it is a hypothesis we test, not a promise.

## The actual design

The control plane holds all authority: scheduling, lifecycle, verification gates, budgets and escalation. Workers only propose browser actions and results. Three trade-offs shape the design:

- **Deterministic verification over a model judge.** Oracles and assertion replay are cheap, repeatable and cannot be talked into a verdict. The price is a benchmark whose properties are known in advance.
- **One machine over a distributed system.** SQLite and supervised OS processes are easy to test and reason about. They limit the system to one host.
- **Restart over checkpoint.** A resumed job starts a fresh attempt from step one and keeps its job id and artifacts. It is simple and safe, and repeats some work.

### System-context diagram

```mermaid
flowchart LR
  web["<b>Web app</b><br/>Solo, Swarm, Deep Scan<br/>sign-in, tenants, CSRF"]
  cp["<b>Control plane</b><br/>queue, leases, deadlines<br/>budget ledger, approvals<br/>start, cancel, resume"]
  wk["<b>Agent worker</b><br/>team harness or Codex CLI<br/>browser only via gateway<br/>model via key broker (isolated paths)"]
  vf["<b>Independent verifier</b><br/>replays in a fresh browser<br/>runs oracles and assertions"]
  gate["<b>Signed gate</b><br/>publishes reproduced only<br/>rejected claims stay out"]
  rp["<b>Verified report</b><br/>expected vs observed<br/>screenshots, replay steps"]
  web -->|job| cp -->|run| wk -->|claims| vf -->|verdict| gate --> rp -->|shown| web
```

The control plane runs each journey in a worker process that reaches the shop only through the browser gateway. On the isolated paths (evaluation, Codex CLI and Deep Scan) the worker is also sandboxed and reaches the model only through a key broker; the local Solo and Swarm AI mode is the exception (see Cross-cutting concerns). The worker's claims go to the verifier, which replays them in its own fresh browser; only a signed, reproduced verdict reaches the report.

| Mode | Agents | What they do | Verification |
| --- | --- | --- | --- |
| Solo | 1 | One journey | Journey oracles |
| Swarm | 3 | Login, Search and Cart at once, one specialist each | Journey oracles, per job |
| Deep Scan | 3 | One journey from three perspectives: Explorer, Challenger, Inspector | Assertion replay; duplicate findings merged |

### APIs

The API (FastAPI, loopback only) is the one way into the control plane; the web app calls it for the signed-in user.

| Route | Purpose |
| --- | --- |
| `POST /jobs` | Queue a check: journey, target, detector and caps |
| `GET /jobs/{id}`, `/result`, `/report` | Status, the worker's raw result, the verified report |
| `POST /jobs/{id}/cancel`, `/resume` | Cancel; resume as a fresh attempt |
| `POST /batches`, `GET /batches/{id}` | Swarm: one job per journey |
| `POST /deep-scans`, `GET /deep-scans/{id}`, `POST /deep-scans/{id}/cancel` | Deep Scan, checked against the caller's tenant |
| `GET /operator/approvals`, `POST /operator/approvals/{key}/decision` | Human escalation |

Workers speak a versioned task and result contract. A task names the journey, target, named controls and caps. A result carries the outcome, expected and observed values, steps, artifacts, token usage and findings; each finding commits to one public property and its operands.

### Data storage

- **SQLite, in transactions:** jobs, attempts, leases and trace events; budget reservations and settlements; approvals and their audit trail; one verifier report per job and attempt; web users and tenants. Deep Scan keeps its own product database.
- **Artifacts on disk,** one folder per attempt: screenshots, traces and evidence, referenced by SHA-256.
- **Evaluation runs** write `run.json`, per-trial receipts and a ledger outside the repository. The hidden manifest is recorded only as its hash.

### Code and pseudo-code

The novel part is how a claim earns credit and reaches the report:

```python
for claim in result.findings:                 # each names one property and its operands
    state = replay(claim.steps, fresh_browser())
    holds = check(claim.property, claim.operands, state)
    verdict = sign(job, attempt, claim, reproduced=not holds)
    if gate.accepts(verdict) and verdict.reproduced:
        publish(claim, evidence=state.screenshots)
    else:
        record_unresolved(claim, verdict.reason)
```

Every model call goes through the broker, which reserves before it sends:

```python
hold = ledger.reserve(job, worst_case_cost(request))   # refused if a cap would be passed
reply = provider.send(request)
if reply.ok:
    ledger.settle(hold, reply.usage)
else:
    ledger.mark_uncertain(hold)                         # still counts against the cap
```

## Alternatives considered

| Alternative | What it offers | Why we chose otherwise |
| --- | --- | --- |
| A model as the verifier | Works on any site without oracles | A claim can persuade it, verdicts are not repeatable, and each costs money. We use deterministic oracles and assertion replay. |
| Journey-level credit only | Simple scoring | A vague claim can earn credit. Round 3 added attributed credit: a finding scores only if its own property fails on replay. |
| The key inside the worker | Simpler wiring | A compromised worker could leak or spend it. On the isolated path a supervisor-side broker holds the key (ADR-013). |
| Distributed queue, Docker Compose, Next.js | Scale across machines | More moving parts than two local processes for a one-host course project; deferred (ADR-009). |
| Checkpoint resume of browser and model state | Less repeated work | Hard to make safe; resume restarts from step one (ADR-004). |
| Arbitrary public URLs | Real-world reach | Needs egress isolation and redirect and DNS defenses we did not build; loopback only (ADR-003). |
| Passing redirects straight to Chromium | Default browser behaviour | The next hop escapes the gateway's routing; redirects become a refresh page instead (ADR-010). |

## Cross-cutting concerns

- **Security.** Page text and agent output are untrusted data. The gateway owns a sandboxed Chromium, accepts only typed actions on named controls, and checks origin, path and method on every request and redirect. A deny-all proxy catches requests that skip it. Only a signed verdict publishes a finding. A hostile page and a fully obedient agent could not leave scope or leak the canary after three fixes. Limit: the local web app's AI mode still runs its worker with the key and no OS-level egress restriction.
- **Privacy.** Only a synthetic shop and synthetic test credentials. Agents name a credential and the gateway fills it in, masked in screenshots. The outside participant is recorded only as P1. Keys and sessions are never committed.
- **Cost.** Reserve before send, per-check and total caps, and uncertain replies held. Live-model work cost $17.56 up to Dec 4 and $3.41 since Dec 5, of a $15 ceiling. The Dec 4 ledger matched OpenAI's records request for request.
- **Observability.** Per-attempt trace events, fixed failure codes split into model-side and infrastructure, per-finding receipts, `run.json` with pinned hashes, and a development log of every agent-assisted change.
- **Reliability.** Worker leases of 5 s renewed every 1.7 s; stop rules checked at each repetition boundary. 18 of the 48 most recent paid trials failed on the model's output; fixes W1–W5 are due Dec 9.
