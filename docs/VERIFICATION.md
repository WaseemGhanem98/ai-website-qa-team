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

## What the harness is offered (`benchmark/shop/properties.py`)

The public catalog has one entry per property: its name, its journey, its operands and one sentence a tester reads. It's plain data and imports only `dataclasses`, so it reads no oracle, defect or probe. `tests/benchmark/test_properties.py` keeps it in step with the probe table on names, journeys and operands.

**What the catalog does give away.**
- **Five names are also oracle ids.** `cart.discount_applied_once`, `cart.rejects_non_positive_quantity`, `login.logout_ends_session`, `search.empty_query_prompts` and `search.no_results_message` equal their internal oracle id character for character. They aren't renamed, because #122 and the decoys build on them. A test pins the set, so a sixth coincidence fails. An oracle id scores nothing by itself: the verifier maps a property to its oracle on the trusted side whatever the names are.
- **The offered list is not the list of what can break.** Each journey's list holds its seeded properties and its decoys together, in name order, and an entry has no field that could mark a decoy. Before the decoys were in the catalog, every offered property had one seeded defect behind it, so a detector could have guessed.

**What a sentence may say.** It states the behavior. The tests refuse a digit, a number word such as "ten" or "once", quoted text, any message the shop shows and a paraphrase that uses all of a message's words. They also refuse a defect's or an oracle's words. This is a word check, not proof that a sentence gives nothing away.

`live_factory(..., credit_basis="replay_assertion")` copies the journey's entries into the harness as `PropertyOffer` data. `src/harnesses/agent.py`, `contracts.py` and `team_worker.py` load no benchmark module. `live_shop.py` imports two, `benchmark.shop.controls` and `benchmark.shop.properties`, and both are public. A test checks this in a fresh interpreter. With properties offered:

- **`report_assertion` lists them.** The tool names each offered property with its sentence and operands, in name order. Its only fields are the property, the cited action and the operands some offered property takes. Login and Search have no operand fields at all.
- **`report` can only say `passed`.** A bug has to go through `report_assertion`, so every finding is bound to one property.
- **A report the offer doesn't allow fails the attempt.** Nothing is repaired and there's no second try. The trace records one of these codes:

| Code | The report |
|---|---|
| `assertion_not_offered` | names a property that wasn't offered for this journey |
| `assertion_operand_missing` | leaves out an operand the property takes, or sends it as null |
| `assertion_operand_not_taken` | gives an operand the property doesn't take |
| `assertion_item_not_observed` | names an item the cited page doesn't list |
| `report_requires_assertion` | reports a bug through the plain `report` tool |
| `invalid_report` | has any other field, a value of the wrong type, or a control character in the item |

**The item.** It's the only free text a model can put in a finding. It must equal, whole, a product name the cited observation lists: a cart row or a search result that starts with the name and then a price. A fragment, a price, a total, text typed into a field and anything with a control character are refused. The model still chooses which listed product to name, which is what the operand is for. The claim text is the page the gateway observed, never the model's words.

**Offers are checked, not trusted.** The harness takes a tuple of `PropertyOffer` instances and validates each again. A dict, a look-alike object, an entry built without validation or a property offered twice raises `invalid_assertion_properties`.

**Callers that pass a bare name.** With no properties offered, which is still `live_factory`'s default, both tools behave as before. The Codex worker (`codex_worker.py`) and the executable prototype (`experimental_production.py`) pass the bare name `cart.line_quantity_total`. The original isolated Cart attempt (`cart_journey`) passes that bare name. A bare name is accepted for that one property only, and a test keeps its sentence and operands equal to the catalog's. These callers changed behavior with this work:
- a plain `bug_candidate` report is now refused with `report_requires_assertion`, wherever the harness or `parse_report` reads it;
- in the Codex worker, the prototype and the isolated detector, which run `AgentHarness`, the item must be a listed product.

**The isolated evaluation path.** `run_model_eval --isolated` runs the same detector under bubblewrap, behind a supervisor-side broker (`mock_broker.AttemptBroker`, ADR-013). The basis reaches it through `isolated_worker(model, credit_basis)` and `IsolatedEvaluationWorker`, and `model_shop` refuses an isolated worker whose basis differs from the one it verifies on (`credit_basis_mismatch`). On `replay_assertion`, `evaluation_journey` offers exactly `property_offers(journey)`; `IsolatedJourney` refuses any other list (`isolated_assertion_denied`). The broker builds the tools from those offers, and the sandboxed detector gets the same entries as data in its config, which its harness validates again. The broker checks each report with `parse_report` against the offers and, at completion, checks the cited evidence and that the item is a listed product. So a refused report gets the same code as in the in-process harness, from the table above. On `journey_oracle` nothing is offered, as before.

The original isolated Cart attempt still uses the bare name. There the broker keeps its own rule: it accepts only "Ceramic Mug" as the item and has no item-on-page check.

**Tests.** `tests/harnesses/test_property_offers.py` covers the tool, each refusal, the bare-name callers and the offer checks with scripted models. `tests/harnesses/test_live_properties.py` runs a scripted model through `live_factory` on the loopback shop: one Login, one Search and two Cart defects are each reproduced by the verifier from the committed property, and the same runs on the clean shop aren't.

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

- Verification is journey-level. The verifier runs every oracle of the candidate's journey and credits the first failure, whatever the claim said. A vague claim in a journey with a real bug is verified with that bug's oracle. The report stays truthful about the site (the oracle's expected and observed values are shown), but the detector gets credit it may not deserve. A strict expected-failure test pins this, and `docs/EVALUATION_SCORING.md` lists the options. Replay-bound credit (`credit_basis="replay_assertion"`, above) credits a candidate only when its own public assertion fails on its own replayed state. It now covers every journey, and the AI harness can commit to any of a journey's properties (above). The evaluation runner doesn't ask for it yet, and the model studies so far used journey-level credit.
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
