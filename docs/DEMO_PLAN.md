# Demonstration plan

## Current foundation demo

Follow README setup; start healthy fixture and one API worker, then run `uv run python scripts/demo.py`. Show health/OpenAPI, PENDING → RUNNING → COMPLETED transition events, `passed` result, PNG and trace paths. Restart fixture with `BENCHMARK_BROKEN_LOGIN=1`, submit a fresh job, show `bug_candidate`, expected/observed mismatch and explicit unverified status. Open local trace with `uv run playwright show-trace <path>` if needed; do not commit it.

Show API rejection of an external target, missing consent and missing results. Run regression tests to demonstrate timeout/failure/cancel/resume behavior without invoking a model. These tests are deterministic fixtures; describe them as such. Do not present current candidate JSON as a final independently verified QA report.

## Final planned demonstration

An outside-class user opens the UI, authorizes a staging target, selects journeys, starts a job and follows progress. Show two finished harness types, queued parallel specialists, process monitor/kill/resume, bounded spending, one human escalation, independent reproduction that rejects a false candidate, and an evidence-linked final report. Present matched single/multi measurements and repeated-run reliability including unsuccessful attempts. End with trust boundaries, limitations, individual reflections and actual human corrections to agent-built code.

## Rehearsal and fallback

Elad owns fixture/browser/evidence; Waseem owns lifecycle/ledger/evaluation. Reset fixture and isolate trial state before rehearsal. Verify Chromium sandbox and port availability. If browser launch fails, report the actual failure and use saved sanitized receipts only as historical evidence; do not simulate a live success. If paid access is unavailable, show deterministic infrastructure and explicitly mark live harness demonstration incomplete. No unsanctioned third-party website is a fallback.
