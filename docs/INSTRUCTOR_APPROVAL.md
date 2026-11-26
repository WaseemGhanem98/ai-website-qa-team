# Instructor approval — workload and spec approved

## Response

- **From:** Yu Gu (instructor), with Ariel Ben Avi copied.
- **To:** Waseem Ghanem, replying to his email "Final Project Proposal - Request for Approval to Pivot".
- **Date:** 2026-11-22, 13:00. Waseem forwarded it to Elad the same day.
- **Text (complete):**

  > Sgtm.
  >
  > I confirm.
  > Please make adjustments accordingly and update the spec.
  >
  > Looking forward to seeing it!

## What this approves

The instructor approved the pivot to AI Website QA Team as TischTeam's final-project workload, in place of the example Code Review Pipeline. The approved scope is whatever Waseem's proposal email described. That email is not in the repository yet. Add its text, or a summary Waseem confirms, so the scope can be checked.

It does **not** approve spending money, running live models, or testing non-loopback targets. Those still need explicit provider, model and budget approval under `AGENTS.md`.

## Requested follow-up

The instructor asked the team to "make adjustments accordingly and update the spec." `docs/PRD.md` and `docs/COURSE_REQUIREMENTS.md` should be brought in line with the approved proposal. That is joint work and is not done in this change.

## Spec approval (office hours, 2026-11-23)

- **Who:** Elad met the instructor and a TA at office hours. The TA's name is not recorded.
- **What:** they approved the updated spec the instructor asked for: [`docs/spec/AI-Website-QA-Team-Final-Project-Specification.pdf`](spec/AI-Website-QA-Team-Final-Project-Specification.pdf), dated 2026-11-23, 9 pages, SHA-256 `386848fdc628d7806020f07dc64482c27ee55ff80290aa6fc6dd1413febb9f6a`.
- **Record:** the approval was verbal, and this entry is based on Elad's report. There is no written confirmation in the repository. A short follow-up email that restates the outcome would give a written record.

The spec asked for approval of four things, so these are now approved:

1. **Scope:** a controlled local benchmark, not arbitrary public websites.
2. **Two harness types:** the team-built agent harness and a sandboxed production harness.
3. **Verification:** deterministic oracles, run by a separate verifier in a fresh browser, as the independent fan-in verification.
4. **Evaluation design:** matched single-agent and multi-agent trials (1, 3, 5 and 7 agents) under equal budgets.

### Summary sent to a TA

On 2026-11-23 Elad emailed a TA a 5-page summary of the spec: [`docs/spec/AI-Website-QA-Team-Spec-Summary.pdf`](spec/AI-Website-QA-Team-Spec-Summary.pdf), SHA-256 `f38ce790881a8058003ae2e99652ba8c8e34c6c629eca13e826edabe9c17ea25`. It repeats the four approval points and questions 1–5 with their defaults. No reply is recorded yet.

### The spec's questions

The spec said that where the instructor did not object, the team would proceed with the default shown. Only question 6 got a specific answer (reported by Elad on 2026-11-23). The defaults stand for the rest:

| # | Question | Default we proceed with |
|---|---|---|
| 1 | Does our newly written agent loop count as the team-built harness? | Yes |
| 2 | Is a sandboxed Codex CLI agent an acceptable production harness? | Codex CLI, showing start, status, cancel and resume |
| 3 | Resume from step one or from a checkpoint? | Restart the attempt from step one |
| 4 | Is a separate deterministic verifier independent enough? | The deterministic verifier |
| 5 | Is the local benchmark plus an outside-user demo enough scope, and how many trials? | Yes, with at least 10 trials per condition per scenario |
| 6 | Submission deadline and format | **Answered:** due 2026-12-11. No required format. |

If the instructor or TA answered any of these differently, replace the default here.

### Still not approved

Spec approval does not approve spending. Per the spec and `AGENTS.md`, no paid model call happens until a provider, a model and a spending cap are agreed and preregistered. The same holds for non-loopback targets and the production harness's sandbox, which still needs an isolation review.

## Earlier clarification questions

The spec's questions 1–5 above replace the five questions from this document's earlier draft.
