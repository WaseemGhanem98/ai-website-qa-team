# Final assessment

As of 2026-12-03, on `main` after #103 plus the matched AI-model evaluation. It was written by Elad's coding agent from the repository's own evidence. Its claims link to the tests, receipts and log entries behind them. Each teammate's personal reflection is separate ([reflections/](reflections/README.md)) and is theirs to write. [COURSE_REQUIREMENTS.md](COURSE_REQUIREMENTS.md) maps each rubric item to its evidence.

## What the project is

An L4 control plane for website QA agents. A user signs in to a local web app, picks a journey (Login, Search or Cart) on an authorized loopback shop, and gets a report. Behind it, the control plane queues the job and runs a detector agent in its own process, through a browser gateway that holds the scope. An independent verifier then replays every bug claim in a fresh browser, and a signed gate publishes only what reproduced. Model calls are reserved against durable budgets before they are sent, and actions that need a human wait for a scoped approval.

## What works, and the evidence

- **End to end.** `./start.sh` → web → API queue → detector child process → gateway → verifier → signed gate → report with screenshots. `tests/integration/test_documented_quickstart.py` drives the documented commands and a real browser. An outside participant, P1, completed all seven tasks unaided ([OUTSIDE_USER_SESSION.md](OUTSIDE_USER_SESSION.md)).
- **Two targets.** The benchmark shop can be started with any of 12 seeded defects across three journeys, or with none as the clean control. Django Oscar is a real open-source shop, checked on Cart (`tests/integration/test_oscar_live.py`).
- **Verification keeps false claims out.** In the matched AI-model study, no finding was published on any of 54 clean trials. Each of the five bug candidates the model raised on a journey without a seeded defect was rejected. The scripted reference had 0 false positives on 9 clean scenarios.
- **Budgets hold under real spend.** Every live-model request was reserved before it was sent, against a per-check cap and a total cap. All live-model work cost **$6.26** at our conservative rate card, under the approved $10. That covers the demo runs, the pilot and the 126-trial study. The six provider replies our decoder refused stayed counted as uncertain holds.
- **Lifecycle.** Cancellation, timeout, crash, lease loss and restart are tested with real child processes ([WORKER_LIFECYCLE.md](WORKER_LIFECYCLE.md)).
- **Human escalation.** Approve, deny and expire, consumed once and revoked on cancel, with an authenticated operator view (`scripts/demo_escalation.py`).
- **Security.** A hostile page and a fully obedient agent could not leave scope or leak the canary after three fixes ([SECURITY_EVIDENCE.md](SECURITY_EVIDENCE.md)).

## What the measurements show, and what they don't

| | Scripted reference | Real model, one agent | Real model, three specialists |
|---|---|---|---|
| Seeded defects detected | 10/12 every repetition | 24/36 (67%) | 26/36 (72%) |
| Published findings on clean scenarios | 0/9 | 0/27 trials | 0/27 trials |
| Post-gate precision | — | 24/25 | 26/26 |
| Bug candidates on journeys with / without the defect | — | 69% / 2% | 74% / 1% |
| Reliable trials | 210/210 | 59/63 | 55/63 |
| Median trial time | — | 32.6 s | 17.0 s |

Sources: [PREREGISTRATION.md](PREREGISTRATION.md) for the scripted reference and [MODEL_EVALUATION.md](MODEL_EVALUATION.md#results) for the real model, all on the same hidden manifest with journey-level credit.

**What this shows:**
- A real model, given a general test plan and the shop's named controls, finds most of the seeded defects, including ones its plans were never tuned on. One agent found seven of those eleven in at least two of three trials, and the specialists found eight.
- It is not reporting everything: it raised candidates on 1–2% of journeys without a defect, against roughly 70% with one.
- The verifier kept every false alarm out of the reports.
- At this budget, three specialists found the same defects as one agent (matched pairs, p = 0.69) in about half the time. The preregistered predictions all held.

**What this does not show:**
- **A detection rate for real websites.** The numbers come from 12 synthetic defects on one shop, and the Cart plan was tuned on one of them.
- **That multi-agent coordination finds more.** It didn't here. Its only measured gain was time, and the budget never bound, so the arms never had to trade coverage for cost.
- **That every credit is right.** In the claim audit, one of 50 credited detections cited a page without its defect: journey-level credit at work. One published finding carried the wrong oracle label.
- **Stable model behaviour.** This is one model snapshot with default sampling and three repetitions. One defect split the arms 0/3 against 3/3 with no known cause.

## Where it falls short

1. **The production harness has run only a fake executable.** Two harness types exist and share one contract, but only the team harness has run with a real model. A real production CLI run waits on Linux isolation and its own approval (#96, [FIRST_MODEL_LAUNCH_READINESS.md](FIRST_MODEL_LAUNCH_READINESS.md)).
2. **The live AI path is not the isolated launch.** Its worker process reads the key, nothing restricts its network to OpenAI, and spend is our rate-card estimate rather than OpenAI's records. The isolation evidence that exists comes from Waseem's Linux host and the mock path.
3. **Credit is journey-level by default.** A claim gets credit for any defect in its journey. The discrimination rates and the claim audit above are the check on that. Replay-assertion credit exists only as an opt-in Cart pilot.
4. **Small samples.** 21 scenarios, three repetitions and one participant. Widths five and seven were not run, because they need a joint decision.
5. **Review.** Most recent development-log episodes say "Human review: none yet". Waseem's joint review of ADR-012 and this study is owed. Human direction was frequent (scope, approvals, spend), but line-by-line human correction of generated code was rare and is not well recorded.
6. **Key hygiene.** The live runs used an OpenAI key that had earlier been shared by email, at Elad's choice. It should be revoked after the demo.

## Failures that taught us something

- **The first live-model runs.** The model stopped after one add, passed a visibly wrong total without reasoning, and was refused by the provider when reasoning was requested on Chat Completions. Even with reasoning, it still passed after running every control. Each failure led to a logged fix: a general test plan, the Responses endpoint, and "report at the first wrong number". That plan was tuned on one defect, which is why the evaluation treats that defect apart.
- **The security suite's first run** found three leaks: a secret could fill any field, secrets leaked through action-result URLs, and report links were incompletely escaped.
- **A redirect race showed up only in slow CI.** It was reproduced in a CPU-limited container and fixed (ADR-010).
- **The outside participant couldn't tell what the app was for** (#98). The UI now says what a check does and where its result comes from (#100, #101).
- **The study's own snags.** The zero-cost dry run first scored no trial reliable, because the mock provider lacked a request id the live client requires. A mutation check showed that an unanswered request's hold was untested. The claim audit found that the harness records no prose claim, so it had to read the cited pages instead. Each is in the development log.

## How it was built

Two people worked with coding agents test-first. Behaviour changes are recorded with their red and green runs in [AGENT_DEVELOPMENT_LOG.md](AGENT_DEVELOPMENT_LOG.md), and mutation checks confirm the key protections. When a mutation slipped past the tests, a test was added (twice on 2026-12-03 alone). The log has over 100 episodes, and it records the failures as well as the fixes.

## What we would do next

- Run the production harness for real on the Linux host, under the isolated launch gates, so the comparison can include a second harness type.
- Make replay-assertion credit the default for Cart and extend it to Search and Login, so recall stops crediting vague claims.
- Grow the evidence: more repetitions, a held-out set of new defects the plans were never tuned on, and more outside participants.
