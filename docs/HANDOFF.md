# Iteration 1 handoff

Repository: https://github.com/WaseemGhanem98/ai-website-qa-team (private). Branch: `foundation/bootstrap`. PR: https://github.com/WaseemGhanem98/ai-website-qa-team/pull/13. Review and merge through a PR; no automatic merge.

## Acceptance status

| Criterion | State / evidence |
|---|---|
| Private repository | Implemented; verified `isPrivate: true` |
| Access | Waseem admin; Elad write collaborator confirmed, no pending invitation |
| PR workflow/protection | Implemented: main requires one approval + checks, including admins |
| Updated PRD/course mapping/architecture/team split | Documented in required docs |
| Studio 6 analysis | Completed against actual source; no source modifications/copy |
| Runnable backend/queue/Worker contract | Implemented and tested |
| Deterministic browser-testing flow | Implemented and tested in healthy/broken modes through API and actual Chromium |
| Tests | 20 passed, 1 dependency deprecation warning; local and hosted CI lint/format/type/browser checks pass |
| Issues and milestones | 12 assigned issues, 8 milestones; see github_setup_receipt.json |
| README/setup/evidence | Implemented; CLI smoke receipts and real development episode recorded |
| Foundation review | Pending human PR review; main still has only initial bootstrap README/gitignore until merge |
| Instructor approval | Needs instructor approval: workload and harness interpretations |
| Human correction evidence | Pending actual human feedback; not fabricated |

Technical foundation criteria are implemented and locally verified. Do not report the project/product or full L4 deliverable complete. Milestone 1 stays open pending review and the tracked approval discussion; all eight phase milestones are planning containers, not claims of completed work.

## Current implementation and limitations

`src/api`: health, create/status/result and cancel/resume routes. `src/control_plane`: typed models, SQLite FIFO/transactions, dispatch and lifecycle. `src/harnesses`: pluggable protocol only. `src/browser`: deterministic scoped Login worker. `benchmark/demo_website`: synthetic healthy/broken Login. `scripts/demo.py`: actual HTTP execution demo. Tests/CI/lockfile support repeatability.

Studio 6 reused concepts: tool/provider boundaries, bounded execution, explicit cancellation, compact traces, provenance and budget-reservation design. No source files or historical model rates copied. Studio 6 does not automatically qualify as the team-built harness.

Remaining L4 work: finish both real harness types, process supervision/kill and recovery, multi-worker specialist coordination, independent fan-in gate, aggregate cost ledger, durable human escalation, shared artifact access controls, matched single/multi repeated evaluation and adversarial testing. Product work: Search/Cart, auth/UI, onboarding and external-user demo. Security card remains proposed/pending validation.

Instructor questions are in INSTRUCTOR_APPROVAL: alternative workload, team runtime qualification, production harness selection, resume semantics, independent verifier interpretation, evaluation scope/deadline. No approval has been claimed or request sent to others.

## Next tasks

Waseem: review foundation and submit approval questions (#1), then finish team-built harness (#3) with fake-provider contract tests. Elad: review browser/oracle contract, extend Search/Cart benchmark (#2) and implement scoped browser gateway (#4). Agree API contracts together first. All assignments are proposed ownership, not acceptance.

Run commands are in README: `uv sync --frozen`, `uv run playwright install --with-deps chromium`, `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`; start benchmark on loopback 8001 and API on loopback 8000 (one worker), then `uv run python scripts/demo.py`. Broken fixture uses `BENCHMARK_BROKEN_LOGIN=1`.

## Hosted CI history

Initial PR run [44953204054](https://github.com/WaseemGhanem98/ai-website-qa-team/actions/runs/44953204054) failed only its two browser cases (18 passed, 2 failed); local browser tests and direct HTTP smoke succeeded. CI was then pinned to Python 3.12 / Ubuntu 22.04 with a sandboxed launch preflight. Exact initial browser failure cause was not exposed by the intentionally sanitized API. See the development log for actual corrections; the corrected implementation passed all hosted checks in [run 44953369483](https://github.com/WaseemGhanem98/ai-website-qa-team/actions/runs/44953369483), commit `72d8ec7998635c391c36e399eef15eda4646ab2e`. This includes sandboxed browser preflight, Ruff lint/format, mypy and the full 20-test suite.
