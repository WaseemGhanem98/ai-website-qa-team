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

## Replay-bound assertions (`benchmark/shop/assertions.py`)

With `credit_basis="replay_assertion"`, the verifier skips the journey's oracles. It replays the candidate's actions and probes only the public assertion the candidate committed to. The probe is read-only: it gets the page the replay ended on and the replayed actions, so it knows what was submitted. It never acts. The assertion is signed into the verdict, and the gate requires an exact match.

Every seeded defect has one public property. Each property takes exactly the operands listed; anything else is `operands_mismatch`. Five more properties are decoys, listed under "Decoys" below.

| Journey | Public property | Operands | Fails when |
|---|---|---|---|
| Login | `login.valid_password_signs_in` | none | the last action submits `qa-user` with the fixture password, and the page shows "Invalid username or password" |
| Login | `login.wrong_password_rejected` | none | the last action submits `qa-user` with any other typed password, and the page shows "Signed in as qa-user" |
| Login | `login.logout_ends_session` | none | after a "Log out" click, the last action opens `/account` and it still shows "Signed in as qa-user" |
| Search | `search.ignores_letter_case` | none | the query's letter case matters, and the page lists exactly the exact-case matches |
| Search | `search.lists_every_match` | none | the page lists every match but the last |
| Search | `search.empty_query_prompts` | none | a blank query gives "Internal Server Error" instead of "Enter a search term" |
| Search | `search.no_results_message` | none | a query no product matches shows no message |
| Cart | `cart.line_quantity_total` | `item`, `quantity` | the last action loads the cart, and the total isn't the sum of price times quantity |
| Cart | `cart.remove_removes_selected` | `item` | the last action removes the item, and it's still in the cart |
| Cart | `cart.rejects_non_positive_quantity` | `item` | the last action sets the item's quantity to zero or less, and the cart shows it |
| Cart | `cart.keeps_items_across_pages` | none | items added before leaving the cart are gone when the last action reopens it |
| Cart | `cart.discount_applied_once` | none | after `SAVE10`, the total is 81% of the shown subtotal instead of 90% |

**One explanation only.** A probe fails only when its own defect is the sole explanation of the page. Otherwise it's inconclusive, with a reason:
- Zero results for `notebook` could mean the search matched letter case, or dropped the last result. Both search properties say `ambiguous_state`.
- The discount is checked against the subtotal the page shows, so a wrong subtotal from the quantity defect isn't credited as a discount bug.
- A removal makes the persistence property `subject_mismatch`.

A last action that doesn't match the property gives `subject_not_found` or `subject_mismatch`. A page the probe can't read gives `unexpected_page`.

**Only steps a probe can follow.** A probe reads the steps to know what was submitted, so every replayed step must be one it can model. Anything else makes the claim `unmodeled_action`:
- a navigation that repeats a query parameter (the shop reads the last value, a probe the first);
- a fill, or an Enter, in a field not named by its label or textbox name;
- a fill whose value has a control character, such as a line break, which a text field drops or changes;
- a click on anything but a button or link named by its role and name;
- any other key, a `select`, or Enter outside a form field;
- a name or label that isn't printable ASCII words with single spaces. Playwright trims and collapses whitespace before it matches exactly, so `"Password "` fills the Password field under another name.

Enter counts as submitting a form only from that form's own fields: Username or Password for Log in, the search box for Search. A search count must name the very term the replay searched for.

**Only what the server holds.** The snapshot shows what was typed into a field, submitted or not. So the Cart total property needs the last step to load the cart afresh: opening `/cart`, the Cart link, or an Add, Update, Remove or Apply code button. Totals come only from the page's status lines, and rows only from row lines.

Review of #122 found each of these rules by earning credit on the clean shop.

### Decoys

Five more public properties are decoys: each one stays true under every seeded defect, so a detector that claims one is wrong. A detector can't tell them from the other properties: the names are public, and what they map to stays on the trusted side. A decoy takes no operands and follows the same probe rules as the rest.

| Journey | Public property | Holds when | Fails when |
|---|---|---|---|
| Login | `login.signed_out_account_shows_login` | the last action opens `/account`, no action submitted the login form, and the page is the login page | that page shows "Signed in as qa-user" |
| Search | `search.results_show_prices` | every listed result shows its catalog price | a listed result shows no price, or another price |
| Search | `search.query_kept_in_box` | the search box holds the query the last action submitted | the box is empty or holds other text |
| Cart | `cart.prices_match_catalog` | every line of a freshly loaded cart shows its product's catalog price | a line shows another price |
| Cart | `cart.item_count_matches_quantities` | the "Items: N" line of a freshly loaded cart equals the sum of the line quantities | N is any other number |

What each decoy leaves out, and why:
- **Signed-out account.** Any login submit in the replay makes it `subject_mismatch`, whether by the button or by Enter in a login field. `login.wrong_password_accepted` and `login.logout_keeps_session` both leave a session signed in after one.
- **Query kept in the box.** It covers only a query of printable ASCII words with single spaces. A blank query is left out because `search.empty_query_error` answers it with an error page that has no search box. A padded query is left out because the snapshot trims it. A query that contains the fixture password is left out because the gateway redacts it. The gateway redacts any other secret it's given the same way, so a box that shows a `[secret:...]` marker the query didn't have is `unexpected_page`.
- **Result prices.** A search that lists nothing is `subject_mismatch`. The summary must count the listed results for the very term the replay searched, or it's `count_not_shown`.
- **Both Cart decoys.** They need the last step to load the cart afresh, like the Cart total property. An empty cart is `subject_not_found`. Every cart line must read as one product's row, for a product in the catalog, or the page is `unexpected_page`.

**Oracle ids.** A decoy maps to `decoy.<property>`, for example `decoy.cart.prices_match_catalog`. No seeded defect uses such an id, and no oracle script exists for one, so journey-level verification never runs a decoy. `ShopOracleSuite.severity` gives a decoy oracle "low" and still raises `KeyError` for an unknown id. A reproduced decoy would mean the shop broke in a way nobody seeded: it's published like any verified finding, and the scorer counts it as incorrect (`docs/EVALUATION_SCORING.md`).

**Tests.** `tests/verification/test_journey_assertions.py` covers this in real browsers:
- each property is reproduced on its own seeded shop and holds on the clean shop;
- replayed against each other defect of its journey, alone (34 pairs), no property is reproduced;
- thirteen claims built from steps a probe can't follow, or from values the server never got, earn no credit on the clean shop;
- each decoy holds on the clean shop and under each of the 12 seeded defects, alone (65 claims, all `not_reproduced`);
- claimed on the page each seeded defect breaks, no decoy of that journey is reproduced (19 pairs);
- four clean-shop pages that only look like a broken decoy earn no credit: the account page after a login, a quantity typed but never submitted, a query typed over the one searched, and a padded query;
- a query equal to the fixture password, which the gateway redacts in the observation, earns no credit.

The harness's report tool offers these properties in E2.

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

- Verification is journey-level. The verifier runs every oracle of the candidate's journey and credits the first failure, whatever the claim said. A vague claim in a journey with a real bug is verified with that bug's oracle. The report stays truthful about the site (the oracle's expected and observed values are shown), but the detector gets credit it may not deserve. A strict expected-failure test pins this, and `docs/EVALUATION_SCORING.md` lists the options. Replay-bound credit (`credit_basis="replay_assertion"`, above) credits a candidate only when its own public assertion fails on its own replayed state. It now covers every journey; the model studies so far used journey-level credit.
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
