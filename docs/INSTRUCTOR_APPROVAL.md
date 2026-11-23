# Instructor approval — workload approved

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

## Clarifications still open

The reply does not answer the questions in this document's earlier draft, and it is not recorded whether Waseem's email included them. Ask them separately if they still matter:

1. Can a substantially adapted and finished Studio 6 runtime qualify as our team-built harness?
2. Is a sandboxed Codex CLI adapter an acceptable production harness, and what evidence demonstrates finished-worker control?
3. Is restart-from-checkpoint or explicit restart-from-step-one acceptable for the final resume requirement?
4. Does fresh-context reproduction by a separate verification actor with deterministic behavior oracles satisfy independent fan-in verification, or is a separate harness or model required?
5. Are controlled staging targets and an externally usable controlled demo sufficient product scope? What are the required trial counts and the final submission format and deadline?
