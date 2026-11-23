# Contract proposal v2: findings, gateway actions and verdicts

**Status: a minimal subset is implemented on `v2/contract-and-verification`** (see "Implemented subset" at the end). The rest is still a proposal. Author: Elad. Reviewer: Waseem. Base: PR #13 at `3caa98f`.

AGENTS.md requires joint review of API schemas. `src/control_plane/models.py` is Waseem's module, so this document states what the browser, benchmark, verifier and reporter need. It does not edit models. Code sketches are illustrative shapes, not final names.

## Why v1 cannot carry the next issues

| v1 constraint (`models.py`, `login.py`) | Blocks |
|---|---|
| `journey: Literal["login"]` on both `JobRequest` and `Result` | #2 Search and Cart |
| One `outcome` per job; a job cannot report two bugs or a pass plus a bug | #2, #8, #10 recall/precision |
| `severity: Literal["none", "high"]` | #8 reports |
| `cost_microusd: Literal[0]` | #7 cost ledger |
| The worker hardcodes the expected answer (`observed == "Welcome qa-user"`) | #10: the detector must not know the oracle |
| Reproduction steps are free text written by the worker | #8: a verifier cannot replay prose, and a worker could misreport what it did |
| The route rule allows exactly one GET document | #4: Search and Cart need several pages and form posts |
| One server-wide `BENCHMARK_BROKEN_LOGIN` flag | #2: about 12 seeded defects need separate toggles and resets |

## Design principles

1. **Workers report candidates only.** No worker-produced object can carry a verified state. Verification is a separate record that only the verifier writes.
2. **The gateway log is the authoritative step record.** Every browser action goes through the gateway, which records it. A finding cites gateway action IDs. Free-text steps are optional commentary and are never replayed.
3. **Oracles never reach detector workers.** Expected-behavior oracles live with the verifier. The defect manifest (which defects exist and where) is used only by offline scoring.
4. **Page content is untrusted data.** Gateway observations are labeled untrusted, and no field derived from page text can change scope, budget or verdicts.

## 1. Job request

```python
Journey = Literal["login", "search", "cart"]


class JobRequest(StrictModel):
    target_url: str  # unchanged validator: configured loopback benchmark only
    journeys: list[Journey] = Field(min_length=1, max_length=3)  # unique
    authorized: Literal[True]
    timeout_seconds: float = 20  # existing bounds
    max_actions: int = Field(default=60, ge=1, le=500)  # enforced by the gateway
```

The single/multi condition, model and budget are evaluation configuration. Waseem decides where they live. They are not part of this request.

## 2. Worker result (one attempt)

```python
Severity = Literal["critical", "high", "medium", "low"]


class ObjectiveOutcome(StrictModel):
    journey: Journey
    status: Literal["exercised", "not_reached", "blocked_by_scope", "infra_error"]
    summary: str = Field(max_length=500)


class Finding(StrictModel):
    finding_id: str  # unique within the attempt, e.g. "f1"
    journey: Journey
    title: str = Field(max_length=120)
    expected: str = Field(max_length=500)  # what the worker believed should happen
    observed: str = Field(max_length=500)
    action_ids: list[int] = Field(min_length=1)  # gateway log entries that reproduce it
    evidence: list[ArtifactRef] = Field(min_length=1)
    proposed_severity: Severity
    notes: str | None = None  # optional prose, never replayed


class Usage(StrictModel):
    cost_microusd: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    browser_actions: int = Field(ge=0)


class Result(StrictModel):
    schema_version: Literal[2] = 2
    objectives: list[ObjectiveOutcome]
    findings: list[Finding]  # empty is a valid, clean run
    usage: Usage
    artifacts: list[ArtifactRef]  # attempt-level trace, screenshots


class ArtifactRef(StrictModel):
    kind: Literal["screenshot", "trace", "dom_snapshot", "console_log"]
    path: str  # relative to the attempt artifact directory
    sha256: str
```

Infrastructure failures stay job states (`FAILED`, `TIMED_OUT`), not findings. A browser crash is never a bug candidate.

The current deterministic Login worker maps as follows: healthy gives `findings=[]`; broken gives one `Finding` with `proposed_severity="high"`. Usage is all zeros.

## 3. Browser gateway (#4)

Workers get a gateway handle, not a Playwright page. The gateway owns the browser context, the job scope and the action log.

| Action | Arguments | Notes |
|---|---|---|
| `navigate` | `path` | Same origin only. The gateway revalidates every redirect hop and aborts out-of-scope hops. |
| `click` | `locator` | |
| `fill` | `locator`, `value` or `secret_ref` | `secret_ref` names a synthetic credential. The gateway injects it, and the worker never sees the value. |
| `select`, `press` | `locator`, `value` | |
| `observe` | none | Returns the accessibility tree and visible text, marked untrusted. |
| `screenshot` | `label` | Returns an `ArtifactRef`. |

`Locator` is `{role, name}`, `{label}`, `{text}` or `{test_id}`. Raw CSS and XPath stay out, so steps replay against a fresh page.

```python
class GatewayAction(StrictModel):
    action_id: int  # monotonic per attempt
    kind: Literal["navigate", "click", "fill", "select", "press", "observe", "screenshot"]
    locator: Locator | None
    value: str | None  # never a secret; secret_ref recorded instead
    secret_ref: str | None
    outcome: Literal["ok", "blocked", "error"]
    url_after: str
    utc: str
```

Network policy below the actions: same-origin GET for documents and subresources, and same-origin POST for form submissions. Everything else is aborted. Redirects are fetched with `max_redirects=0` and revalidated per hop, which generalizes the fix in `3caa98f`. The gateway rejects actions after `max_actions` with `blocked`, and the worker sees that outcome.

The gateway persists the action log per attempt under the artifact directory. Waseem decides whether the log also goes into SQLite.

## 4. Verification and report (#8)

The verifier receives one `Finding` plus the cited gateway actions. It never receives the worker's notes or the worker's conversation. It replays the actions in a fresh browser context through the same gateway and then checks the journey's oracle.

```python
class Verdict(StrictModel):
    job_id: str
    attempt: int
    finding_id: str
    verdict: Literal["reproduced", "not_reproduced", "inconclusive", "infra_error"]
    oracle_id: str  # which expected-behavior check ran
    verifier_attempt: int
    evidence: list[ArtifactRef]
    utc: str
```

The report is a pure function of `Job`, `Result` and `list[Verdict]`. It has three separate sections: verified findings, unresolved candidates and infrastructure failures. Final severity is the proposed severity unless the oracle defines one. The reporter cannot change a verdict.

**Open question for Waseem:** the gate needs a `VERIFYING` state, or a child verification job per finding. The second option reuses the queue, cancellation and cost reservation for free. I lean toward child jobs, but this is your module.

## 5. Benchmark (#2)

- **Defect toggles:** `BENCHMARK_DEFECTS=login.valid_rejected,cart.total_off_by_one`, read at startup. An empty value is the clean control.
- **Reset:** `POST /__bench/reset` on a second loopback port that is never in the job scope. The gateway also blocks the `/__bench/` path prefix on the target port.
- **Oracles:** `benchmark/oracles/` holds expected-behavior checks by `oracle_id`, for example `cart.total_equals_sum`. The verifier imports them. Detector workers get no file access, so they cannot read them.
- **Defect manifest:** it maps defect IDs to oracle IDs and scoring rules. It stays out of Git, and a run receipt records only its hash, per EXPERIMENT_PLAN. Elad holds it.

## 6. Ownership after agreement

| Piece | Owner | Depends on |
|---|---|---|
| Update `models.py`, store columns and the API for v2 | Waseem | This proposal agreed |
| `Worker` Protocol change: `start(task, gateway)` | Waseem | §3 shapes |
| `src/browser/gateway.py` and its tests | Elad | §3 |
| Benchmark Search/Cart, toggles, reset, oracles | Elad | §5 |
| `src/verification/` and `src/reporting/` | Elad | §4, and Waseem's gate choice |
| Gate integration in the control plane | Waseem | §4 |

## Decisions needed from Waseem

1. Is it acceptable to replace `journey` with `journeys`, without a v1 compatibility shim, while nothing is deployed?
2. Should the gateway handle be passed to `Worker.start`, or should workers construct it from the job? I prefer injection, so a worker cannot open its own browser.
3. Should verification be child jobs or a `VERIFYING` state?
4. Should the action log go into SQLite or into artifacts only?
5. Should usage keep `cost_microusd`, or should the ledger own pricing, with workers reporting tokens only?

## Implemented subset (2026-11-21)

Elad implemented this to unblock #8 and #9, and told Waseem on #16:

- `JobRequest.journey` is `login | search | cart`. A run covering several journeys is several jobs submitted with `Store.fan_out` (from #16), instead of a `journeys` list. This keeps one journey per attempt, lease and report (ADR-011).
- `Result.findings` is a list of `Finding` (finding ID, journey, title, claim, gateway evidence reference). `cost_microusd` is a non-negative integer, with `input_tokens` and `output_tokens` beside it. Severity gains `low`, `medium` and `critical`. Stored v1 results still validate.
- Still open: the `ObjectiveOutcome` list, gateway injection into `Worker.start`, the `VERIFYING` state, and where the action log is persisted. Verification runs as a service next to the dispatcher instead of as a job state.

