# Outside-user validation

**Goal.** A consenting participant outside the class who did not build the project completes the controlled loopback workflow. Capture what they understood, what failed, timing, and hints without collecting identifying information. Elad owns the protocol and evidence. New collection scope or any provider use requires a **Joint Decision** and any relevant course authorization.

**Starting branch.** Use the candidate, whose `docs/OUTSIDE_USER_SESSION.md` is the unique protocol delta from #47 `docs/outside-user-protocol` at `cb8a472`. #47 inherits #39. #46's report labels are in the candidate. #57's approvals are separate and outside the present protocol.

| State | Evidence |
|---|---|
| **Done and verified** | Quickstart drives real Chromium. #47 has an operator rehearsal with dated notes. It documented that browser cancellation was too fast for the original participant task. |
| **Implemented but awaiting integration/review** | #47's consent, task script and recording table, and #46's report label response to the rehearsal concern. |
| **Confirmed missing or failing** | The Results table records no real participant. The current fixture can finish before a person can click cancel. The older verified page's raw-detector warning was confusing in operator rehearsal; #46 changes the label, with genuine participant feedback still missing. |
| **Blocked by a joint decision** | Expanding consented tasks to approvals or wider data/license requirements. Keep the currently documented protocol independent of those decisions. |

## Setup and reproducible checks

1. Read `docs/OUTSIDE_USER_SESSION.md`, `docs/WEB_FRONTEND.md`, and `docs/DEMO_PLAN.md`. Run `uv run pytest -q tests/integration/test_documented_quickstart.py` on the actual session SHA. Exercise the documented shop, API and web runner in real Chromium. Use the seeded Cart, a disposable tenant and a temporary browser profile.
2. Inspect `frontend/web/users.py` for the disposable account and `frontend/web/app.py` `create_web`, `_report_body`, and `_detector_body` for the walkthrough. Reproduce the operator cancellation constraint by observing the seeded or Search job complete before a manual cancel. Keep automated `test_owner_can_cancel_a_pending_job` for real cancellation coverage.
3. Ask Waseem to confirm the pinned candidate and evidence policy. Elad chooses the actual participant and session time. Read the protocol's consent wording and proceed only on consent. Do not recruit or contact a person by automation.

## In order

1. Run the seven scripted tasks without coaching before the protocol permits a hint. Present scripted fixture behavior honestly. Do not add an approvals task until the web flow is jointly approved.
2. Record only participant ID, date, candidate SHA, task outcome, durations, hints, short anonymous feedback and failures. Treat agent rehearsal and actual participant sessions as separate record types. Add a factual dev-log entry and open reproducible issue notes after the session.
3. Confirm status and evidence terminology with the user during Task 7. Never write a success, feedback, reflection or participant quote that did not occur. Keep screenshots, account details, browser traces, names, recordings and raw session files out of Git.
4. Review with Waseem whether any failure is a deadline blocker. Rehearse a fixed version after review and retain the observations from the original run.

**Do not modify** the consented scope, test fixture, user database schema or protected browser settings while running the session. No provider requests or external sites.

**Done means** at least one eligible user consented and completed or attempted the documented workflow, the pinned run and honest results are recorded, and both owners reviewed any follow-up issue. No personal reflection is generated for either teammate.

**Focused agent task.** Rehearse the protocol and prepare a blank results record with the exact tested SHA. Leave solicitation, consent, observation and participant feedback to the human operator.
