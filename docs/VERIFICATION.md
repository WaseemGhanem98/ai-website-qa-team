# Verification, gate and reports

Issue #8. A detector produces a `Candidate`. Only the verifier produces a `Verdict`. Only the gate turns a candidate into a verified finding, and only the gate's output reaches the report.

```mermaid
flowchart TD
  D[Detector attempt: actions.jsonl and evidence] --> C[Candidate: untrusted]
  C --> X{Evidence checks}
  X -- missing, modified, foreign or unknown action --> RJ[rejected_evidence]
  X -- intact --> RS[Reset target]
  RS --> RP[Replay cited actions in a fresh gateway]
  RP --> O[Reset, then run each journey oracle in its own fresh gateway]
  O --> V[Signed Verdict]
  V --> G{Gate: signature and identity match}
  G -- reproduced --> P[Verified finding]
  G -- otherwise --> U[Unresolved candidate with reason]
  P --> R[Report]
  U --> R
```

## Verifier (`src/verification/verifier.py`)

1. **Evidence.** Each `EvidenceRef` must belong to the candidate's job and attempt, resolve inside that attempt's directory, exist, and match its SHA-256. The cited action IDs must exist in that attempt's `actions.jsonl`. Any failure gives `rejected_evidence` with a reason, and no browser starts.
2. **Fresh context.** The verifier uses a new random job ID and its own artifacts root, so it never writes into the detector's directories. Every run is a new browser with no cookies.
3. **Reset.** An injected `reset()` (the shop's admin port) runs before the replay and before each oracle.
4. **Replay.** The cited `navigate`, `click`, `fill`, `select` and `press` actions are rebuilt from the detector's log and replayed through the gateway. A screenshot is taken at the end. The replay is evidence, and `replay_status` says whether it diverged. The detector's text is never replayed or shown to the oracles.
5. **Oracles.** Every oracle for the candidate's journey runs in its own fresh gateway. Any `fail` gives `reproduced`, with that oracle's ID, severity, expected and observed values, plus a screenshot. All `pass` gives `not_reproduced`. Otherwise the verdict is `inconclusive`. Browser or reset failures give `infra_error`, never a bug.
6. **Signature.** Every verdict is HMAC-SHA256 signed by a `VerdictSigner` whose key the detector never holds.

## Gate (`src/verification/gate.py`)

A candidate is verified only when a verdict with the same job, attempt and finding ID has a valid signature and says `reproduced`. The gate also checks the configured credit basis. Replay attribution requires the exact assertion and candidate digest to match. Every other case lands in `unresolved` with a reason: `not_verified`, `invalid_verdict_signature`, `wrong_job`, or the verdict kind.

## Report (`src/reporting/report.py`)

`build_report` takes only the gate's output. Each verified finding carries:
- severity and the oracle's expected and observed values, all from the verdict;
- readable steps rebuilt from the detector's action log (secrets appear only by reference);
- detector and verifier evidence references;
- the detector's claim, prefixed `[untrusted detector claim]`.

`render_markdown` keeps untrusted text on one line and escapes HTML and link brackets.

## Limits

- Verification is journey-level. The verifier runs every oracle of the candidate's journey and credits the first failure, whatever the claim said. A vague claim in a journey with a real bug is verified with that bug's oracle. The report stays truthful about the site (the oracle's expected and observed values are shown), but the detector gets credit it may not deserve. A strict expected-failure test pins this, and `docs/EVALUATION_SCORING.md` lists the options. A replay-bound assertion pilot (`credit_basis="replay_assertion"`, Cart only) credits a candidate only when its own public assertion fails on its own replayed state.
- The key is per process. A durable verifier service would need key storage.
- The oracles are the shop's. A real staging target needs its own expected-behavior oracles before verdicts mean anything.
- A detector can only get a finding verified if the journey actually has a failing oracle. A real bug outside the oracles stays unresolved. That is the intended precision-over-recall trade-off.

## From the team harness to a candidate

`src/browser/tools.py` adapts the gateway to the #15 harness tools. `gateway_factory(...)` returns the attempt-bound browser factory that `AgentHarness` expects. `GatewayTools.activate(control)` runs a named control's fixed gateway actions, then returns a bounded observation and an evidence reference of the form `<screenshot path>#actions=<first>-<last>`. A blocked or failed control returns no evidence, so a policy refusal can't be cited as a bug.

`src/verification/candidates.py` turns a harness report's evidence reference into a `Candidate`. It uses only the gateway's records: the screenshot must be the logged evidence of the cited action in that attempt, and the cited actions are every successful replayable gateway action up to it. This answers question 2 in Waseem's TEAM_HARNESS.md: gateway IDs are authoritative, and the reference carries them.

`benchmark/shop/controls.py` lists named controls per journey, at most 16 each, the harness allowlist limit. Its docstring notes the evaluation caveat: hand-written controls encode test design.

`uv run python -m scripts.demo_pipeline` runs the whole chain twice with a **scripted** detector and no model. On a seeded shop the claim is verified. On a clean shop the same claim is rejected.

## In the control plane

With `QA_BENCHMARK_KIND=shop` (or `create_app(benchmark="shop")`), the API runs the baseline detector for every journey, and a `VerificationService` beside the dispatcher:

- **Inputs:** it picks up completed jobs and turns each `Result.findings` entry into a candidate from the gateway's records. Malformed references are listed under `invalid_findings`.
- **Verification:** it verifies every candidate, publishes through the gate, and stores the report under (job, attempt).
- **Endpoint:** `GET /jobs/{id}/report` returns 409 until the report exists, and 501 when the target has no verifier (the login fixture). `/health` returns 503 if the service stops.
- **No reset in the API:** see ADR-011.

The web job page shows the verified findings (severity, oracle, expected and observed values, steps, the untrusted claim). Below them it splits the unresolved candidates in two:

- **Rejected by the verifier:** `not_reproduced` and `rejected_evidence`, a fresh replay did not reproduce the claim or the evidence failed provenance or integrity checks. Evidence rejection establishes that the claim could not be published.
- **Not verified:** every other reason, including any reason code the page doesn't know.

Each item gives a plain-language reason and the claim as untrusted text. An unknown reason is never shown as a rejection. The page keeps refreshing until the report exists.

The Markdown report (`render_markdown`, used by `scripts.demo_pipeline`) uses the same two sections and the same wording. The web tier imports nothing from `src/`, so it keeps its own copy of the wording. `test_web_and_markdown_reports_explain_reasons_the_same_way` keeps the two copies identical.

