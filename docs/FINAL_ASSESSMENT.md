# Final assessment

As of 2026-12-08, on `main` after #159, with Study 5: the matched AI-model evaluations at widths one, three, five and seven, then Round 3 (attributed credit, blind plans, the isolated path), Study 3, Study 4, Deep Scan and the redesigned web app. First written on 2026-12-03; the section "Since 2026-12-03" and the parts it changed were updated on 2026-12-06, 2026-12-07 and 2026-12-08. It was written by Elad's coding agent from the repository's own evidence. Its claims link to the tests, receipts and log entries behind them. Each teammate's personal reflection is separate ([Elad](reflections/elad.md), [Waseem](reflections/waseem.md)). The [spec](design/spec.md) and [design doc](design/design.md) follow the course templates. [COURSE_REQUIREMENTS.md](COURSE_REQUIREMENTS.md) maps each rubric item to its evidence.

## What the project is

An L4 control plane for website QA agents. A user signs in to a local web app, picks a journey (Login, Search or Cart) on an authorized loopback shop, and gets a report. Behind it, the control plane queues the job and runs a detector agent in its own process, through a browser gateway that holds the scope. An independent verifier then replays every bug claim in a fresh browser, and a signed gate publishes only what reproduced. Model calls are reserved against durable budgets before they are sent, and actions that need a human wait for a scoped approval.

## What works, and the evidence

- **End to end.** `./start.sh` → web → API queue → detector child process → gateway → verifier → signed gate → report with screenshots. `tests/integration/test_documented_quickstart.py` drives the documented commands and a real browser. An outside participant, P1, completed all seven tasks unaided ([OUTSIDE_USER_SESSION.md](OUTSIDE_USER_SESSION.md)).
- **Three modes.** Solo runs one agent on one journey. Swarm runs three specialists on Login, Search and Cart at once. Deep Scan runs three agents on the same journey (below).
- **Two targets.** The benchmark shop can be started with any of 12 seeded defects across three journeys, or with none as the clean control. Django Oscar is a real open-source shop, checked on Search and Cart (`tests/integration/test_oscar_live.py`).
- **Verification keeps false claims out.** In the matched AI-model studies, no finding was published on any of 108 clean trials. Each of the 13 bug candidates the model raised on a journey without a seeded defect was rejected. The scripted reference had 0 false positives on 9 clean scenarios.
- **Budgets hold under real spend.** Every live-model request was reserved before it was sent, against a per-check cap and a total cap. Up to 2026-12-04, live-model work cost **$17.56** at our conservative rate card, under the $25 Elad approved in two steps. Since Elad's $15 ceiling of 2026-12-05, it cost **$4.55** more: Study 3 $2.89, Study 5 $1.14, the Study 4 pilot $0.41, one live Swarm $0.05 and key smoke checks $0.07. Waseem's reflection mentions an informal live smoke test of an early Deep Scan; the repository has no receipt for it, so it is not in this total. The ten Codex CLI runs cost $0.18 under their own approval. Every study ledger matched the sum of their receipts. On the one day exported so far (2026-12-04), the ledger matched OpenAI's records request for request and token for token, and priced them at about three times the bill ([USAGE_RECONCILIATION.md](USAGE_RECONCILIATION.md)). The earlier $17.56 covers the demo runs, two pilots, two 126-trial studies and three Cart checks on the Dec 4 demo stack ($0.041 together). One call, sent with a revoked key, left an uncertain hold of $0.042. Every provider reply our decoder refused stayed counted as an uncertain hold.
- **Lifecycle.** Cancellation, timeout, crash, lease loss and restart are tested with real child processes ([WORKER_LIFECYCLE.md](WORKER_LIFECYCLE.md)).
- **Human escalation.** Approve, deny and expire, consumed once and revoked on cancel, with an authenticated operator view (`scripts/demo_escalation.py`).
- **Security.** A hostile page and a fully obedient agent could not leave scope or leak the canary after three fixes ([SECURITY_EVIDENCE.md](SECURITY_EVIDENCE.md)).

## What the measurements show, and what they don't

| | Scripted reference | Real model, 1 agent | 3 specialists | 5 rotating | 7 rotating |
|---|---|---|---|---|---|
| Seeded defects detected | 10/12 every repetition | 24/36 (67%) | 26/36 (72%) | 26/36 (72%) | 27/36 (75%) |
| Published findings on clean scenarios | 0/9 | 0/27 trials | 0/27 | 0/27 | 0/27 |
| Post-gate precision | — | 24/25 | 26/26 | 26/27 | 27/28 |
| Bug candidates on journey runs with / without the defect | — | 69% / 2% | 74% / 1% | 68% / 1% | 63% / 2% |
| Reliable trials | 210/210 | 59/63 | 55/63 | 56/63 | 56/63 |
| Median trial time | — | 32.6 s | 17.0 s | 17.1 s | 17.9 s |
| Spend per detected defect | $0 | $0.12 | $0.11 | $0.16 | $0.24 |

Sources:
- the scripted reference: [PREREGISTRATION.md](PREREGISTRATION.md);
- widths one and three: [MODEL_EVALUATION.md](MODEL_EVALUATION.md#results);
- widths five and seven: [MODEL_EVALUATION_WIDE.md](MODEL_EVALUATION_WIDE.md#results).

All of them use the same hidden manifest with journey-level credit. The wide arms ran about three hours after the narrow ones.

**What this shows:**
- A real model, given a general test plan and the shop's named controls, finds most of the seeded defects, including ones its plans were never tuned on. One agent found seven of those eleven in at least two of three trials, and the specialists found eight.
- It is not reporting everything: it raised candidates on 1–2% of journeys without a defect, against roughly 70% with one.
- The verifier kept every false alarm out of the reports.
- At this budget, three specialists found the same defects as one agent (matched pairs, p = 0.69) in about half the time.
- Five and seven rotating specialists found 26 and 27 of 36 (p = 1.0 between them). They gained nothing significant over three. They verified 11 and 23 duplicate findings, and they cost more per detected defect.
- Every preregistered prediction held. One part of the budget prediction had no events to compare.

**What this does not show:**
- **A detection rate for real websites.** The numbers come from 12 synthetic defects on one shop, and the Cart plan was tuned on one of them.
- **That multi-agent coordination finds more.** It didn't here, at any width up to seven. Its measured gain was time, from running journeys in parallel. Workers beyond three mostly added duplicates and cost. The dollar budget never bound, so the arms never had to trade coverage for cost.
- **That every credit is right.** In the claim audit, one of 50 credited detections cited a page without its defect: journey-level credit at work. One published finding carried the wrong oracle label.
- **Results on other models.** Every number here is from `gpt-5.4-mini`. A comparison with two more models was run on 2026-12-27, after the deadline: [MODEL_COMPARISON.md](MODEL_COMPARISON.md).
- **Stable model behaviour.** This is one model snapshot with default sampling and three repetitions. One defect split the arms 0/3 against 3/3 with no known cause.

## Since 2026-12-03: Round 3, Studies 3 to 5, and Deep Scan

Elad decided to fix the evaluation's limits before the submission rather than only disclose them ([round-3-evaluation-gaps.md](handoffs/round-3-evaluation-gaps.md)). What was built:

- **Attributed credit.** Each journey has public properties, plus five decoys that no defect breaks (#122, #130). The AI harness offers them in its report tool, and every finding commits to exactly one (#129). With `replay_assertion` credit, a finding scores only if its own property fails on the state its own replayed steps produce (#132 on the default path, #133 on the isolated one).
- **Blind plans.** The test plans were rewritten from a public behaviour spec by an agent that never saw the defect catalog, and the control names were made neutral (#126). A test pins both.
- **The isolated path.** The evaluation worker runs in a bubblewrap sandbox on the Linux host with no network and no key. Only the broker holds the key and reaches OpenAI (#128, #133).
- **Run rules.** Preregistered stop rules checked at each repetition boundary, pinned hashes of everything that defines a run, per-finding receipts and a ledger check (#134, #135, #138).
- **Swarm.** A web button runs Login, Search and Cart as three specialist jobs at once (#137). One live run passed Login and Search and flagged the seeded Cart defect, for $0.05 ([WEB_FRONTEND.md](WEB_FRONTEND.md)).

**Study 3** ([preregistration and results](STUDY_3_PREREGISTRATION.md#results)) was the study meant to close the sample-size gap: widths one and three, ten repetitions, attributed credit, blind plans, the isolated path. It was preregistered and frozen before any paid call, and approved by Elad.
- **It halted on its own stop rule R5 after 2 of 10 repetitions.** 7 of 18 trials of one arm and 6 of 18 of the other were unreliable, every one on the model side, most often `invalid_report`: a final report the tool schema allowed but the report contract refused.
- What the 36 trials show, descriptively: attributed recall of 7 of 16 and 8 of 16 seeded trials (not distinguishable, p = 1.0); no publication on a clean trial or on any of 38 journey runs per arm without a defect; no decoy reproduced; and an attribution gap of 0.375 in both arms (seeded trials with a finding on the right journey but no credit). That gap suggests journey-level credit overstated the earlier recall, but two repetitions cannot settle it.

**Study 4** ([preregistration and results](STUDY_4_PREREGISTRATION.md#results)) was Study 3 again with the report tools' schemas bounded to the contract (#141), and a pilot gate added before most of the money.
- **The pilot's gate stopped it.** 2 of 6 pilot trials were unreliable, and the gate allowed 1. No `invalid_report` occurred, and OpenAI accepted the bounded schemas, but the other model-side failures remain: 10 journey failures other than `invalid_report` in the 48 paid trials of the two studies.

**Study 5** ([preregistration and results](STUDY_5_PREREGISTRATION.md#results)) was Study 4 again after the Round 4 reliability fixes (W1 to W5, #159).
- **Its pilot passed, then the study halted on stop rule R6 after 1 of 10 repetitions.** The pilot had 6 of 6 reliable trials. In the study's 12 trials, three journeys ended on a provider reply the decoder refused, and the budget held for them was 17.8% of the spend, above the rule's 15%.
- The report failures the fixes target did not recur in its 18 paid trials. Attributed recall was 3 of 5 and 2 of 5 seeded trials, descriptive only.

**What the three studies change.** Each did what its preregistration said, including stopping. None produced a finished ten-repetition result. So the instructor's minimum of 10 repetitions per condition per scenario is **not met** by any finished study. The finished studies remain the three-repetition ones above, with journey-level credit.

**Deep Scan** (#148) is a third product mode. Explorer, Challenger and Inspector check one journey with functional, edge-case and consistency priorities. Each has its own sandboxed worker, browser and model history; the supervisor holds the key. They share one scan cap under an operator-wide cap, and cancelling stops all three. The verifier replays every claim with assertion replay, and duplicates become one finding that keeps each agent's evidence ([ARCHITECTURE.md](ARCHITECTURE.md#deep-scan-product-runtime)). Its tests use real Chromium and bubblewrap with a mocked OpenAI. **No study has measured it**, so nothing here says it finds more than Solo. It needs Linux and offers three agents only.

**The web app** was redesigned for light and dark modes and narrow screens (#149, [PREMIUM_UI.md](PREMIUM_UI.md)). P1's session predates the redesign, and no outside user has tried the new screens.

## Where it falls short

1. **The production harness has run for real only on Cart, and only ten times.** On 2026-12-04, OpenAI's Codex CLI 0.153.0 ran as a control-plane worker in a bubblewrap sandbox on the Linux host, with a supervisor-side broker holding the key ([CODEX_CLI_HARNESS.md](CODEX_CLI_HARNESS.md)). It found and verified the seeded Cart defect in 4 of 5 runs, and published nothing in 5 clean runs, for $0.177. It is not yet an arm of the evaluation on the hidden manifest (Round 3, W7).
2. **Isolation does not cover the local app's Solo and Swarm modes.** Studies 3 and 4, the Codex CLI runs and Deep Scan use an isolated path: the worker has no key and no network. The local web app's Solo and Swarm AI mode (`./start.sh --ai-model`) still runs its worker with the key and no OS-level egress restriction.
3. **The finished numbers use journey-level credit.** Attributed credit now exists on every journey and on both paths, but it ran only in the halted Studies 3 and 5 and the Study 4 pilot.
4. **Small samples and a simplified wide layout.** The finished studies have 21 scenarios and three repetitions per width; Studies 3 to 5 did not reach ten (above). One outside participant. Widths five and seven kept the extra workers on fixed journeys, with three repetitions. The draft recommended rotating the extra workers between matched groups and running ten or more repetitions. Elad chose the layout without Waseem.
5. **Review.** Most recent development-log episodes say "Human review: none yet". Elad took over Waseem's open work on 2026-12-03. His coding agent then checked ADR-012's code against its text and every headline number of both studies against its results file, and found them consistent (development log). That is an agent's audit: a human review of ADR-012 and both studies is still owed. Human direction was frequent (scope, approvals, spend), but line-by-line human correction of generated code was rare and is not well recorded.
6. **Key hygiene.** The runs up to 2026-12-04 used a key that had been shared by email; it was replaced on 2026-12-04. The current key should be revoked once no more paid runs are planned.
7. **Model-side reliability.** Model-side failures, not infrastructure, stopped Studies 3, 4 and 5. 18 of the 48 paid trials of Studies 3 and 4 were unreliable because a journey failed on the model's output. With the schema fix, the Study 4 pilot still had 2 of 6. After Round 4, Study 5 had 3 of 18, all on provider replies the decoder refused.

## Failures that taught us something

- **The first live-model runs.** The model stopped after one add, passed a visibly wrong total without reasoning, and was refused by the provider when reasoning was requested on Chat Completions. Even with reasoning, it still passed after running every control. Each failure led to a logged fix: a general test plan, the Responses endpoint, and "report at the first wrong number". That plan was tuned on one defect, which is why the evaluation treats that defect apart.
- **The security suite's first run** found three leaks: a secret could fill any field, secrets leaked through action-result URLs, and report links were incompletely escaped.
- **A redirect race showed up only in slow CI.** It was reproduced in a CPU-limited container and fixed (ADR-010).
- **The outside participant couldn't tell what the app was for** (#98). The UI now says what a check does and where its result comes from (#100, #101).
- **The wide pilot.** Three journeys' action ceiling, split seven ways, gave each worker 27 actions, against the 28 to 32 a Login or Cart journey takes. The runner then threw away finished work after the fact, because the worker was never told its share. The wide arms were matched on dollars instead, and the change was recorded as a deviation before the study.
- **Study 3's stop.** Its stop rule worked as written and halted a study that would have reported numbers on too many failed trials. The failure it exposed, schema-valid reports the contract refused, was fixed test-first (#141). Study 4's pilot gate then saved most of its budget when the remaining failures showed up.
- **A dry run under host load.** Study 4's first dry run lost 5 of 140 trials to expired worker leases while the host was busy. A rerun on an idle host was clean, and the paid run was started with the host idle.
- **The study's own snags.** The zero-cost dry run first scored no trial reliable, because the mock provider lacked a request id the live client requires. A mutation check showed that an unanswered request's hold was untested. The claim audit found that the harness records no prose claim, so it had to read the cited pages instead. Each is in the development log.

## How it was built

Two people worked with coding agents test-first. Behaviour changes are recorded with their red and green runs in [AGENT_DEVELOPMENT_LOG.md](AGENT_DEVELOPMENT_LOG.md), and mutation checks confirm the key protections. When a mutation slipped past the tests, a test was added (twice on 2026-12-03 alone). The log has over 100 episodes, and it records the failures as well as the fixes.

## What we would do next

- Explain the provider replies the decoder still refuses. Waseem completed Round 4 ([W1 to W5](handoffs/round-4-reliability.md), merged in #159), which gave most refusals their own fixed codes. Study 5's three refused replies still fell under the catch-all `malformed_provider_response`, so its remaining causes need their own codes too.
- Then run the ten-repetition study with attributed credit, which Studies 3 to 5 set up but did not finish. The refused provider replies come first. It needs its own preregistration and Elad's approval of its budget.
- Add the Codex CLI harness as an arm on the hidden manifest, and grow the evidence: a held-out set of new defects and more outside participants.
- Measure Deep Scan against Solo on matched trials.
