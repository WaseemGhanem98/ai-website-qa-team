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

A candidate is verified only when a verdict with the same job, attempt and finding ID has a valid signature and says `reproduced`. Every other case lands in `unresolved` with a reason: `not_verified`, `invalid_verdict_signature`, `wrong_job`, or the verdict kind.

## Report (`src/reporting/report.py`)

`build_report` takes only the gate's output. Each verified finding carries:
- severity and the oracle's expected and observed values, all from the verdict;
- readable steps rebuilt from the detector's action log (secrets appear only by reference);
- detector and verifier evidence references;
- the detector's claim, prefixed `[untrusted detector claim]`.

`render_markdown` keeps untrusted text on one line and escapes HTML and link brackets.

## Limits

- The gate is not yet wired into the control plane. That integration is Waseem's, per the roadmap.
- The key is per process. A durable verifier service would need key storage.
- The oracles are the shop's. A real staging target needs its own expected-behavior oracles before verdicts mean anything.
- A detector can only get a finding verified if the journey actually has a failing oracle. A real bug outside the oracles stays unresolved. That is the intended precision-over-recall trade-off.
