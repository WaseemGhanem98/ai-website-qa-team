# Spec: AI Website QA Team

TischTeam (Waseem Ghanem, Elad Hirsh) · Dec 7, 2026 · [Design doc](design.md)

## Overview

AI Website QA Team is an L4 meta-harness: a control plane that dispatches, supervises, budgets and verifies AI browser-testing agents, then publishes only the bugs an independent verifier reproduces. We are building it because AI agents that test web apps produce bug lists that sound right but often do not reproduce.

A user signs in to a local web app, picks a journey (Login, Search or Cart) on an authorized loopback shop, and gets a verified report with evidence. The same control plane runs the matched evaluation of one agent against teams of 3, 5 and 7 under equal budgets. TischTeam: Waseem Ghanem and Elad Hirsh, Columbia Agentic Engineering, due Dec 11.

## Functional Requirements

- **FR1 Sign-in and scope.** Users sign in, belong to a tenant, see only their own jobs, and confirm they are authorized before a check starts on a loopback target.
- **FR2 Three modes.** Solo runs one agent on one journey. Swarm runs three specialists on Login, Search and Cart at once. Deep Scan runs three agents with different priorities on one journey.
- **FR3 Lifecycle.** The control plane queues jobs, leases them to one supervised OS process per attempt, and supports status, cancel, timeout and resume from step one.
- **FR4 Two harness types.** The team-built agent and the Codex CLI production agent run behind the same versioned task and result contract.
- **FR5 Browser gateway.** Agents act only through the gateway: typed actions on named controls, with origin, path and method checked on every request and redirect.
- **FR6 Independent verification.** A separate verifier replays every claim in a fresh browser. A signed gate publishes only reproduced findings; rejected and unresolved claims are shown apart.
- **FR7 Budgets.** Every model call is reserved against a per-check and a total cap before it is sent, and settled after. Uncertain replies stay held.
- **FR8 Human escalation.** Actions that need a person wait for an approval scoped to tenant, job, worker, attempt, action and amount, with expiry and an audit trail.
- **FR9 Reports.** Each finding shows expected and observed values, screenshots, the replayed steps and the check's cost.
- **FR10 Evaluation runner.** Runs matched arms on a hidden manifest with preregistered stop rules, pinned hashes and per-trial receipts.

## Non-Functional Requirements

- **Security.** Loopback targets only. Page text and agent output are untrusted. On the isolated path the worker has no key and no network. Synthetic secrets are masked in screenshots.
- **Cost.** No paid call without an approved provider, model and cap. New spend since Dec 5 stays under a $15 ceiling.
- **Reproducibility.** Studies are preregistered and frozen before any paid call. Ledgers must match the sum of their receipts.
- **Reliability.** A study stops when more than 30% of its trials are unreliable at a repetition boundary (stop rule R5).
- **Quality.** Test-first, with red and green runs logged. Browser tests drive real Chromium; unit tests make no network or paid calls.

## Acceptance Criteria

| Criterion | Status | Evidence |
| --- | --- | --- |
| An outside user signs in, starts a check, watches it and reads the verified report unaided | Met | P1 completed 7 of 7 tasks |
| No finding is published on a clean scenario | Met | 0 of 108 clean AI-model trials; 0 of 9 scripted |
| Every false bug candidate is rejected by the verifier | Met | 13 of 13 rejected |
| Every model call is reserved before it is sent, and spend stays under its cap | Met | Ledgers match receipts; matched OpenAI's records for Dec 4 |
| Cancel, timeout, crash, lease loss and restart are handled | Met | Tested with real child processes |
| One escalation is approved in the UI; deny and expiry are enforced | Met | Operator view and `scripts/demo_escalation.py` |
| A hostile page cannot make an obedient agent leave scope or leak a secret | Met | Security suite, after three fixes |
| The production harness is controlled as a finished worker | Met | Codex CLI 0.153.0: 10 sandboxed runs, 4 of 5 seeded verified, 0 of 5 clean published |
| Single vs multi-agent comparison under equal budgets, every denominator reported | Met | Widths 1, 3, 5 and 7 at three repetitions |
| Ten repetitions per condition per scenario, with attributed credit | Not met | Studies 3 and 4 stopped on unreliable trials; Study 5, after fixes W1–W5, halted after 1 of 10 repetitions |
| Codex CLI as an arm on the hidden manifest | Not met | Cart runs only |
| Human review of ADR-012 and Studies 3 and 4 | Open | Elad, by Dec 10 |

## Out of Scope

- Testing arbitrary public websites, and penetration testing.
- Bypassing CAPTCHA or MFA, real purchases, and production credentials.
- OS-level egress isolation for the local web app's AI mode; its worker still reads the key.
- Public deployment.
- Any claim that more agents find more bugs: it is a hypothesis we tested, and it did not hold.
