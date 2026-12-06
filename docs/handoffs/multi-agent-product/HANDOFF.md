# Implementation handoff for Elad

Build from current `main` on new product branches. Start with the [repository instructions](../../../AGENTS.md), [repository assessment](#repository-assessment), [technical design](#technical-design) and [implementation roadmap](#implementation-roadmap). Use the [Claude Code prompt](#claude-code-prompt) to start the work. This handoff is a proposal, and the documented acceptance tests are future work.

## Ownership and kickoff

1. Elad owns product delivery, the frontend, browser and verification integration, evidence presentation and browser acceptance. Waseem owns control-plane, harness and evaluation changes under the repository rules. Assign P0-2 and P0-3 to Waseem or explicitly agree a delegation. Elad can immediately start the read-only contract/UI work, fixture-driven frontend work and acceptance harness.
2. Recheck open PRs and Study 3 pins when branching. Use small PRs and rebase or merge only your own branches per team practice. Ask for joint review on schema, tenancy, isolation, spend authority and integration PRs. Proceed with independent work while reviews are pending.
3. Run test-first. Record red and green commands and outcomes, exclusions, actual human feedback and decisions in the development log. Keep the final product flow disabled when the isolated host, approved spend profile or required concurrency is absent. Local automated acceptance uses the real pipeline and a mock at the provider boundary.
4. Prove P0 end to end before most of P1 and all of P2. Have an independent reviewer reproduce findings against the diff and require joint human review before merge. Expose a paid launch only in an approved product environment, after a distinct provider/model/budget approval. Study 3 authorization and funds are scoped to the study.

## Decisions for joint review

| Decision | Proposed default | Gate |
|---|---|---|
| Queue and API authority | Trusted web-to-API credential, server-owned mission scope, typed additive API, one product supervisor per DB, job-level routing with unforgeable mission membership | P0-1 contract review |
| Atlas continuity | One trusted logical session with a committed, bounded cross-stage model working record and fresh browser per stage | P0-2 review using wire-level tests |
| Product provider transport | Isolated detector with trusted supervisor-held OpenAI credential and same-DB lease-fenced holds; review provider-side trust boundary and explicit product grant before live enablement | P0-1 security review, live gate |
| Spending limits | Tenant/mission cap plus a separately approved product grant cap across missions; fixed child limits and conservative uncertain amounts | P0-1 budget review |
| Verifier policy | Replay-bound public assertions for product jobs; existing legacy defaults; safe dedup with retained provenance | P0-3 verification review |
| Stop and recovery | Forward-only cancellation, bounded arbitration, fail-closed interrupted stages, explicit fresh mission for retry | P0-1 lifecycle review |
| Five and seven | Enable per validated target/policy/profile, proven task subsets and host capacity; defer Codex selection until all requested capabilities exist | P2 release review |

## Separation from Study 3

Use a separate product checkout/runtime while the study freezes or runs, with separate DB, artifact root, provider allowance and resource window. Keep all study pins, test plans, controls, hidden inputs, configurations, stop rules, results and scoring stable. Make shared-code changes additive and prove the original study entry points still produce the same semantics. If a shared edit would affect a pinned input or study behavior, hold that PR until Elad and Waseem agree a path that preserves the freeze. The [repository assessment](#repository-assessment) identifies the merged study work and the remaining gates.

Ship the documentation, accepted implementation slices and verification receipts through review. Include the actual environment and skips in each PR. Mark mocked provider evidence and paid model evidence by source. Surface any blocker with an owner and reproduction.

## Repository assessment

Snapshot of remote `main` at `6da16a29c970a554c809ea0c25360781e7feb233` on December 5, 2026 (New York). `gh pr list --state open` returned zero open PRs at inspection. The local checkout originally lagged at `2e2fea5`; this assessment uses the fetched main. Check branches and PRs again at implementation kickoff.

### What runs today

| Layer | Source and evidence | Reuse and gap |
|---|---|---|
| Web | [`frontend/web/app.py`](../../../frontend/web/app.py) `create_web` renders jobs, single-journey form, status, cancel and evidence routes. [`users.py`](../../../frontend/web/users.py) `UserStore` owns tenants, sessions and job links. [`client.py`](../../../frontend/web/client.py) `ControlPlaneClient` provides loopback-only calls. [Quickstart integration](../../../tests/integration/test_documented_quickstart.py) drives real Chromium to a verified Cart result. | Reuse auth/CSRF, styling, safe error views, evidence UX and polling pattern. Mission ownership, launch, agent timeline and history need new contracts and routes. |
| API | [`src/api/app.py`](../../../src/api/app.py) `create_app` picks one detector at process startup, registers lanes, checks exact origin and starts dispatcher/verifier. Jobs provide create/get/result/report/cancel/resume. [`scripts/run_web.py`](../../../scripts/run_web.py) binds the web tier to loopback and disables forwarded headers. | Add mission APIs with explicit tenant authority and job routing. Preserve the legacy job API and launch behavior. |
| Queue and workers | [`engine.py`](../../../src/control_plane/engine.py) `ControlPlane.submit_specialists` accepts up to three distinct journeys, and `process_one` hands the next claim to an available registered worker. [`store.py`](../../../src/control_plane/store.py) owns transactional fan-out, collection and attempt leases. [`process_worker.py`](../../../src/control_plane/process_worker.py) manages subprocesses and termination. [Lifecycle tests](../../../tests/control_plane/test_lifecycle.py), [specialist tests](../../../tests/control_plane/test_specialists.py). | Reuse leases and queue. A batch lacks tenant, budget and mission lifecycle. The available-worker selection does not discriminate by work type. Registering mixed worker types alone can send a job to the wrong harness. |
| Web AI | [`live_shop.py`](../../../src/harnesses/live_shop.py) `live_factory` builds a journey-specific `TeamAgentWorker` with `AgentHarness`, `BudgetedModel` and `LiveOpenAIModel`. [`start_local.py`](../../../scripts/start_local.py) enables it via `--ai-model`. [AI web diagnostics test](../../../tests/integration/test_ai_model_web_diagnostics.py) exercises safe model failure paths. | Real OpenAI tool loop for one job. Its subprocess reads the key file and its demo ledger uses a fixed tenant and cap-derived run key. Preserve the legacy path as scoped today. Use a different mission path. |
| Isolated team-built harness | [`isolated_team.py`](../../../src/control_plane/isolated_team.py) `_IsolatedWorker` opens a per-attempt sandbox and gateway, while `IsolatedEvaluationWorker` supports all three journeys. [`mock_broker.py`](../../../src/control_plane/mock_broker.py) `AttemptBroker` builds trusted prompts and tool history, validates replies and owns per-attempt IPC. [`detector_entry.py`](../../../src/harnesses/detector_entry.py), [`detector_ipc.py`](../../../src/harnesses/detector_ipc.py) run the harness inside the boundary. [Isolated model tests](../../../tests/integration/test_isolated_model_eval.py) use mock provider transport and cover all journeys and replay assertions. | Extract a small product adapter using these primitives. Evaluation uses a fresh history per job, a separate ledger with explicit lease checks, and an attempt-1 restriction. It neither provides Atlas continuity nor an authenticated product mission service. |
| OpenAI and ledger | [`live_openai.py`](../../../src/harnesses/live_openai.py) `LiveOpenAIModel` sends real Responses requests with strict parsing. [`budgeted_model.py`](../../../src/harnesses/budgeted_model.py) `BudgetedModel.call` reserves before I/O. [`budget.py`](../../../src/control_plane/budget.py) `BudgetLedger.reserve` uses a transaction to enforce job and run caps, with attempt fences when bound. [`model_run.py`](../../../src/control_plane/model_run.py) models tightly scoped approval. [Budget tests](../../../tests/control_plane/test_budget_usage.py), [attempt binding](../../../tests/control_plane/test_attempt_binding.py). | Share a mission run account with stable mission ID. Add a reviewed aggregate product approval fence. Existing one-attempt approval checks and the fixture broker cannot serve as blanket product authority. |
| Browser | [`gateway.py`](../../../src/browser/gateway.py) `Scope`, `Gateway.perform`, routing and screenshot/trace records enforce scoped browser access. [`tools.py`](../../../src/browser/tools.py) `GatewayTools` restricts the model to observe and named controls. [`controls.py`](../../../benchmark/shop/controls.py) and [`app.py`](../../../benchmark/shop/app.py) implement controls and per-cookie state. [Gateway tests](../../../tests/browser/test_gateway.py). | Separate contexts suffice on the current shop's per-session state. API shop verification uses a no-op reset because shop admin reset clears every session. Keep admin access outside product tasks. Publish a minimal action projection, since raw logs include sensitive fields. |
| Verification and reports | [`service.py`](../../../src/verification/service.py) `VerificationService.run_once` reads completed jobs and stores reports by job/attempt. [`candidates.py`](../../../src/verification/candidates.py) binds evidence. [`verifier.py`](../../../src/verification/verifier.py) `Verifier.verify` replays in a fresh browser; [`gate.py`](../../../src/verification/gate.py) `Gate.publish` authorizes signed findings. [`report.py`](../../../src/reporting/report.py) builds evidence reports with unresolved provenance; the service adds invalid findings. [Replay tests](../../../tests/verification/test_replay_assertion.py), [receipt tests](../../../tests/verification/test_report_receipts.py). | Product uses replay-assertion credit with public declarations. Add verifier routing and mission aggregation, stable report closure and cross-job dedup. Legacy default is journey-oracle credit. |
| Evaluation | [`run_model_eval.py`](../../../scripts/run_model_eval.py), [`runner.py`](../../../src/evaluation/runner.py) `Experiment.journeys_for` and trial fan-out, [`model_session.py`](../../../src/evaluation/model_session.py) `model_shop` and `_run`. Width one loops over distinct journey jobs with independent harness histories. Widths 5/7 rotate repeated journeys. | Evidence for bounded concurrency and fixture design. Product Solo needs one continuous logical context, and extra specialists need distinct assignments. Keep evaluation entry points and artifacts outside the product. |
| Codex CLI | [`codex_worker.py`](../../../src/harnesses/codex_worker.py), [`codex_cli.py`](../../../src/harnesses/codex_cli.py), [`scripts/codex_run.py`](../../../scripts/codex_run.py) and [conformance tests](../../../tests/integration/test_codex_cli_conformance.py). [Live Cart result](../../results/2026-12-04-codex-cli-live.json) records 4/5 seeded and 0/5 clean verified runs on the approved host. | Genuine sandboxed production harness for Cart only. Current CLI path supports neither full Atlas nor the specialist fleet. Preserve it as separate course evidence. |

Inspect [architecture](../../ARCHITECTURE.md), [current consolidation](../../REPOSITORY_CONSOLIDATION.md), [course traceability](../../COURSE_REQUIREMENTS.md), and [instructor approval](../../INSTRUCTOR_APPROVAL.md) alongside source. Older summaries describe earlier detector wiring and earlier study grids.

### Study 3 overlap and status

The branch history shows #126/#127 (blind plans, neutral controls and reconciliation), #128 (isolated evaluation), #129/#130 (properties and decoys), #131 (preregistration), #132 (replay credit and run-cap behavior), #133 (isolated properties), #134 (rules and pins) and #135 (receipts and planted cases) landed. The [Round 3 handoff](../round-3-evaluation-gaps.md) and dependency tables in the [preregistration](../../STUDY_3_PREREGISTRATION.md) retain earlier review statuses for some merged PRs. The current preregistration has 200 trials across widths one and three and omits the Codex arm. It records no results. The private manifest, freeze, host dry run, approval and pilot/run gates are Elad's study work. Nothing in the product should consume that manifest or imply those gates have passed.

High-overlap seams are `isolated_team.py`, `mock_broker.py`, `budget.py`, `VerificationService` and report models. Add product-specific bindings around shared primitives. Treat `src/evaluation/`, `scripts/run_model_eval.py`, `TEST_PLANS`, study control and property catalog pins, scoring, result files and study docs as out of scope. Preserve `replay_assertion` evidence and receipt semantics in existing routes and tests.

### Informal local product smoke

Read-only check of recent local job/results and reports in ignored `var/qa.sqlite3`, plus the Cart screenshot already on disk. December 5 local time (December 6 UTC). Both were legacy single-journey web checks on OpenAI `gpt-5.4-mini`, with one completed attempt each.

| Job prefix | What the local record supports |
|---|---|
| `1fa44d0c` (02:13 UTC), Search | Completed with detector outcome `passed`, zero candidates and zero verified findings. Recorded model cost $0.028881. Successful execution of the workflow. |
| `71883384` (02:14 UTC), Cart | Completed with detector outcome `passed`, zero candidates and zero verified findings. Recorded model cost $0.039836. The existing post-update capture shows two $12 mugs and one $6.50 notebook, with subtotal $18.50 where the line arithmetic gives $30.50. Informal detector miss on the observed page. Arbiter had no submitted claim to replay. |

These receipts are local, and the rate-card amounts are application records. Keep the screenshots, raw traces and databases private. Exclude both runs from course evaluation and prompt design. Establish fresh product acceptance data using public shop behavior and labeled development fixtures.

## Product requirements

The operator signs in, chooses a mission and spends within an approved limit to investigate the configured local benchmark shop. They can leave and return, monitor genuine activity, cancel, and inspect a consolidated report with enough evidence to reproduce each verified finding.

| Priority | Requirement | Success signal |
|---|---|---|
| P0 | **SOLO — One mind. Full coverage.** Atlas owns Login → Search → Cart sequentially, with one logical agent, one session lineage and bounded cumulative memory across the stages. | Three LLM-powered stages use one continuing Atlas context. Coverage is visible by journey. |
| P0 | **SWARM — Multiple minds. One mission.** Sentinel tests authentication and session behavior, Scout tests search and discovery, Mercury tests shopping cart and commerce. | Three separate agent sessions overlap in real time and their results arrive under one mission. |
| P0 | **Arbiter** is a deterministic independent verifier. | Verified claims have valid, independently reproduced evidence. Candidates and undecided outcomes stay visibly separate. |
| P0 | Controlled target, approved OpenAI model, mission budget, lifecycle, cancellation and a functional web launch-to-report flow. | Tenant users can start and stop an available mode. The API rejects unavailable modes and unauthorized spend. |
| P1 | Polished monitoring, history and evidence views with reliable activity, coverage and usage metrics. | Operators understand what ran, what remains unresolved and what the run cost, on desktop and mobile. |
| P2 | Real five- and seven-agent fleets, informal comparison and optional harness selection. | Added agents have distinct measurable work, and only enabled combinations are offered. |

P0 targets the synthetic shop from [the public Shop specification](../../SHOP_SPEC.md), with fixed operator-configured numeric-loopback origin and named browser controls. Keep the Login fixture, Oscar and existing single-journey checks accessible through their existing flows. No arbitrary target input, new website integrations, free-form browser commands, exploit discovery, checkout completion or public deployment. Scope and spend attestation are separate from provider approval. A clean-looking run means “No verified findings in the completed scope.”

### Course traceability

| Course requirement or approved design | How this project contributes |
|---|---|
| Functional correctness and an outside-class usable product | Mission launch, monitoring, stopping and evidence inspection build on the existing quickstart and outside-user session. A new usability session and visual polish are product improvements. |
| L4 dispatch, lifecycle, shared state and coordination | Use the existing leased queue, process supervision, deterministic fan-in, budgets and escalation. The mission coordinator adds durable fan-out, coverage and consolidated results. |
| Two harness types | Product P0 runs the team-built isolated harness. Retain separate Codex CLI production-harness evidence for the course. A product harness selector is optional. |
| Independent verification, security and reliability | Fresh-browser replay and signed gate, tenant-scoped evidence, failure recovery, bounded spend and isolation remain review requirements. |
| Matched single/multi evaluation under equal budgets | Keep Studies 1–3 and the approved academic protocol separate. Product missions, including five and seven, do not populate course metrics. Study 3’s revised grid uses one and three. |
| Architecture, honest assessment, development log, boundary-of-trust card and individual reflections | Record reviewed changes and actual evidence. Update traceability and boundary docs in implementation PRs. Each teammate writes their own reflection. |

The instructor's recorded office-hours approval covers the controlled local benchmark, two harness types, fresh deterministic verification and the matched evaluation design. Provider spending requires separate approval. See the [approval record](../../INSTRUCTOR_APPROVAL.md) and [course rubric traceability](../../COURSE_REQUIREMENTS.md).

## Technical design

### Current and proposed flow

```mermaid
flowchart LR
  Web["Signed-in web tier"] --> Legacy["Existing one-journey Jobs API"]
  Legacy --> Queue["L4 SQLite queue and leases"]
  Web --> API["New tenant-scoped Missions API"]
  API --> Coordinator["Mission coordinator and agent sessions"]
  Coordinator --> Queue
  Queue --> Workers["Isolated team-built attempts"]
  Workers <-->|Bounded tools| Broker["Trusted attempt broker"]
  Broker --> Ledger["Attempt, mission and grant spend fences"]
  Ledger --> OpenAI["Approved OpenAI Responses API"]
  Broker --> Gateway["Scoped browser gateway"]
  Gateway --> Shop["Configured local benchmark"]
  Queue --> Arbiter["Arbiter: fresh replay and signed gate"]
  Arbiter --> Report["Mission report with verified evidence"]
  Report --> API
```

Today the web submits one job, the dispatcher selects from its startup worker configuration, and verification produces at most one attempt report for that job. The evaluation runner and Codex CLI have separate entry points. The product adds a durable parent and uses child jobs for bounded journey execution and existing evidence keys. Keep `JobRequest`, `Result`, worker contracts and old job routes backward-compatible. Use one supervisor per database. Add a narrow mission-aware claim/routing predicate or an in-lane routing worker backed by trusted membership. Never derive executable routing from a browser field. Product children stay out of legacy job mutation routes.

### Sessions and execution

- **Atlas** gets one logical agent row, one session ID, one product objective and three ordered work items. Start Login only. A trusted session owner commits a versioned checkpoint as each stage completes and binds its stage ordinal and prior checkpoint hash to the next stage. Search and Cart receive the cumulative, bounded Atlas working record in the actual provider request. Include an allowlisted structured handover from the prior model output (for example, chosen assertion identifiers and a bounded test-plan decision), validated tool outcomes and stage outcomes. Compile that record as data below system policy. Carry neither raw transcripts nor another worker's context. Keep the same logical objective and session lineage across stage jobs. A stage process and browser can be fresh for credential, cookie and attempt isolation. Three independent `AgentHarness.run` calls with a shared label or a recreated generic objective fail acceptance.
- Use the existing team-built loop and broker protocol. The broker owns model message construction and the live tool schema. Add an explicit product-only handover binding at the broker/terminal report seam and enforce the same schema at the detector side where needed. The stage selects its public journey controls/properties only. Hydrate the next provider request from the committed checkpoint and the current-stage slice. Cap checkpoint size and model turns/input. Test that the provider sees a prior session-specific model output and rejects a stale or foreign checkpoint. Store no reasoning, secrets, unbounded free text or replay authority in checkpoints.
- **Swarm 3** creates separate Sentinel, Scout and Mercury sessions and makes all three jobs runnable in one transaction. Give each its own process, socket, attempt token, provider history, gateway, browser context and artifact prefix. Share the trusted mission plan, budget and report. A specialist receives no sibling transcript, credentials or state. Use a width-aware lane admission policy that waits for a full fleet to be reservable and releases the lane reservation on startup failure or cancellation. Reject the mode when configured capacity is below its width. Preserve existing bounded global dispatch and verify actual model/tool-call overlap with a rendezvous test.
- Reuse `_IsolatedWorker`, `AttemptBroker`, detector IPC, `LiveOpenAIModel` and `BudgetedModel` through a product-specific adapter. Keep provider credentials in the trusted supervisor/broker and keep workers under the existing reviewed OS sandbox. Use the provider endpoint and model selected by the operator's approved profile. The isolated evaluation implementation demonstrates the seams, but its fixed accounting keys, single-journey history and separate ledger are unsuited to product routing. Legacy `--ai-model` has a key-reading subprocess and is unsuitable as a fallback. Codex CLI remains a Cart-only course path until explicit multi-journey and mission conformance land.
- Atlas proceeds to the next stage after a normal stage result even when there is a candidate. On an ordinary stage-local failure, proceed only if there is a valid checkpoint and runtime policy permits continuing; otherwise mark later stages skipped. A grant, trust-boundary or accounting failure stops remaining work. Swarm continues healthy siblings on stage-local failures and stops remaining work on mission-wide policy faults. The product cap provides an absolute limit on work after partial failures.

### Mission API and storage

Add proposed strict Pydantic models on the API side. Authenticate a server-side web service identity and derive verified actor/tenant from its session-bound delegation. Reject browser-supplied tenant, URL, controls, secrets, provider address, model or harness overrides. Check membership on every read/write and evidence lookup. Preserve session auth, CSRF on mutations, CSP, loopback binding and no-store responses. Tenant misses return 404 consistently.

| API (loopback, server-to-server) | Contract |
|---|---|
| `GET /mission-capabilities` | Target IDs and display labels, supported journeys, approved profile label/model, permitted modes and fleet sizes, integer spending bounds, unavailable reason. |
| `POST /missions` | `{mode, fleet_size, target_id, spend_limit_microusd, authorized: true}` plus a bounded idempotency key. Solo requires no fleet field or canonical 1. P0 Swarm requires 3. Return 201 and mission ID, or same record for a matching replay. Same key with changed payload returns 409. Invalid fields or combinations return 422. Disabled capacity/host/profile fails without queue or provider side effects. |
| `GET /missions?cursor=&limit=` | Tenant-scoped summaries in stable descending creation order, cursor over timestamp and ID, bounded page size. |
| `GET /missions/{id}` | Mission, capability snapshot, state, UTC timestamps, agent/stage records, safe recent events, snapshot revision, coverage and authoritative spend. |
| `GET /missions/{id}/report` | Live partial projection during verification, final immutable report at closure. Lists verified groups, candidate dispositions, per-task coverage and usage. No raw paths. |
| `POST /missions/{id}/cancel` | Idempotently records cancel request and returns 202 while stopping or current cancelled state when stopped. A mission already finalized normally returns 409. |
| `GET /missions/{id}/findings/{group}/evidence/{index}` | Resolve only a listed screenshot via tenant → mission → agent/stage → job/attempt → report reference. Verify hash, sensitivity, type and root. Return 404 for denied or missing evidence. |

Persist additive SQLite tables with foreign keys and indexes: `missions` (tenant, actor, mode, width, target/profile/policy snapshot, cap, idempotency key and request hash, lifecycle timestamps, revision), `mission_agents` (stable slot, name, role, session ID), `mission_stages` (ordinal, assigned journey/subset, dispatch state, unique child job ID and bound attempt), `mission_checkpoints` (Atlas session, stage, predecessor and bounded data), `mission_events` (monotonic sequence and allowlisted payload), and `mission_reports` (final projection, report version, closure timestamp). The ledger continues to own reservations and charges. Use a transaction-aware seam in `Store` for mission admission, fan-out and next-stage eligibility. Stage scheduling is idempotent by mission/agent/ordinal. Use a stable public receipt ID per finding member and server-generated group/evidence references. History and report joins are always tenant scoped. Migration must handle an existing populated DB and service restart.

### Budget, lifecycle and recovery

Use integer micro-USD end to end. Account each child as `Account(tenant, child_job_id, mission_id)` with a mission run cap and a fixed per-child ceiling at or below it. Use a product grant scoped to provider, model, target, currency/rate card, time and maximum aggregate spend across approved missions. Bind the grant ID to usage. Add reviewed transaction-level enforcement of child, mission and grant exposure and an active attempt/cancellation fence in the same job database. Reuse `BudgetLedger.reserve` and `BudgetedModel.call`; extend the authority seam additively, preserving the existing one-attempt `ModelRunApproval` and authenticated receipt paths. A verified scope grant is required for live use, including immediately before outbound handoff. A UI limit, configured key or prior study authorization grants no spend authority.

Count settled actuals plus all outstanding worst-case holds on every reservation. Hold ambiguous outcomes through cancellation or restart. Settle normal responses from trusted provider usage at the pinned rate card. Suspend sends on accounting anomalies and show uncertainty. A cancellation or conflict that wins the send fence prevents new sends. A request already handed off can still settle or remain uncertain. Show provider tokens only where observed. Treat provider-side overrun as an accounting incident and stop new sends.

```mermaid
stateDiagram-v2
  [*] --> QUEUED
  QUEUED --> RUNNING
  RUNNING --> VERIFYING
  RUNNING --> CANCELLING
  QUEUED --> CANCELLING
  VERIFYING --> CANCELLING
  VERIFYING --> COMPLETED
  VERIFYING --> PARTIAL
  VERIFYING --> FAILED
  RUNNING --> FAILED
  CANCELLING --> CANCELLED
```

Coverage tracks assigned, attempted, completed with detector outcome, and independently adjudicated claims. Completing a journey means its worker returned a valid result, even if it found a candidate. A mission completes when all planned work records and expected verifier reports resolve, with no unresolved/invalid evidence or exhausted verification infrastructure. If usable evidence or completed coverage remains but a stage or verification is incomplete, close as `PARTIAL`. Close as `FAILED` when no usable work completes. A rejected, fully adjudicated claim can coexist with completion. A timely user stop takes precedence for the mission status and may retain verified work. Use verification deadlines and scoped error codes so an unavailable verifier cannot leave the mission indefinitely active.

Cancellation commits an intent, prevents new claims/checkpoints/model sends, cancels queued children and fences running attempts before signalling, then reuses `ControlPlane.cancel` and process teardown/lease reaping (refactor shared transition/notification as needed). Wait for stop evidence and close sockets and browser contexts. Cancel or time-bound in-progress replay and stop accepting new verification work for that mission. Finalize from evidence committed before the cutoff. Lease expiry alone gives no proof of process death. Record and display cleanup uncertainty; keep the mission in `CANCELLING` until teardown is confirmed or the bounded cleanup deadline closes it with an explicit cleanup-unconfirmed outcome. Prohibit implicit reruns of spent/interrupted attempts. Restart reconstruction continues unstarted work where an intact checkpoint and grant permit it, recovers committed reports idempotently and never recreates expense on a stale attempt. Retry by explicit fresh mission with a new ID and authorization.

### Arbiter, deduplication and activity

Give legacy and product verifiers mutually exclusive pending-job selection. Reuse `VerificationService`, `candidate_from_evidence`, `Verifier`, `Gate` and reporting. Product uses the public `SHOP_ASSERTIONS` replay path and fresh contexts. Never run global admin reset. Validate coverage and provenance before aggregation. Group only verified claims using a trusted key derived from target policy/version, journey, verified property/oracle and replay-validated normalized operands or state discriminator. Keep separate groups when equivalence is uncertain. Choose a stable primary by stage order and finding ID. Keep every source agent, attempt, candidate and screenshot as members and show duplicate count. Preserve rejected, invalid and unresolved receipts individually with reasons. Final report closure is idempotent and fenced; late verification never rewrites a closed report.

Emit allowlisted lifecycle events and safe gateway action projections bound to active job/attempt and the mission's stage. Use trusted control descriptions, action sequence, timestamp, status and role. Exclude typed values, selectors, URLs with queries, page content, raw tool arguments or responses, network traces and model reasoning. Deduplicate events by source action/attempt. UI polls one bounded snapshot every two seconds while active. Keep the current script-free refresh path for P0/P1, with manual refresh and the option to pause auto-refresh. Cursor or sequence limits keep history bounded. Stop polling terminal screens, retain last state through transient failures and show when it was updated.

## UI and interaction design

Keep the server-rendered shell, system type and restrained palette. Use a dark neutral text color on a warm white surface, subtle panel borders, a slate accent on selected cards and one prominent launch button. Reserve semantic green for verified/success, amber for partial/waiting and red for errors, with readable status text in every state. Use the existing system sans with 16px body, 14px supporting text and 28–32px headings, with tabular numerals for elapsed time and money and monospace for mission IDs. Support existing light/dark preferences. Avoid orbs, avatars, gradients, decorative badges and animated activity.

Navigation: **Missions** (history and active runs) · **Individual checks** (existing jobs) · **Approvals** (eligible operators) · **Sign out**. Mission detail links back to history and has Overview, Activity and Report sections. Add a product comparison route only in P2.

### Launch · `GET /missions/new`, `POST /missions`

```text
Missions / New mission
Launch a QA mission
[ SOLO                          ] [ SWARM                          ]
  Atlas · Login → Search → Cart     Sentinel · Scout · Mercury
  One agent with a continuous      Three specialist sessions in
  context across all journeys       parallel
Fleet size (Swarm only)   [3] [5 unavailable] [7 unavailable]
Target                    [Local benchmark shop ▾]
Model                     OpenAI · approved model ID
Spending limit            [$          ]   Allowed range shown
Expected scope            3 supported journeys · assigned roles
[ ] I am authorized to test this benchmark
[Launch Mission]
```

Cards are native radio labels. Display roster and scope from server capabilities. Preserve approved form fields and idempotency key on recoverable errors. Show field-level and summary errors. Render an unavailable configuration with reason and an individual-checks link. P0 exposes only supported fleet sizes, with larger sizes omitted or explicitly disabled. State the maximum spend in currency and keep settled/held information for the detail page.

### Live · `GET /missions/{id}` and `GET /missions/{id}/status.json`

```text
Missions / M-…                  Updated at …    [Pause refresh]
Running · Swarm 3               Elapsed 00:22   [Cancel mission]
Local benchmark shop · model …  $0.01 settled · $0.06 held / $0.20 cap
Agents                                  Arbiter · Waiting for candidates
Sentinel   Login    Running  00:13       0 replayed · 0 verified
Scout      Search   Running  00:13
Mercury    Cart     Running  00:12
Activity
00:18  Scout    Search by product name         Completed
00:20  Mercury  Open cart                      Completed
[Recent candidate findings and their verification states]
```

Use one Atlas row with an ordered stage list in Solo. Show per-agent actions, model requests, input/output tokens, settled cost, held amount, elapsed time and candidate count, with details collapsed by default. Show queued timestamps and assigned stages without invented progress. Confirm cancellation on a server-rendered confirmation page, using POST and CSRF for the mutation. While stopping, disable repeat controls and keep status readable. During a transient outage keep the last observed state in view where available and provide manual refresh. Refresh must be pausable, with manual refresh also usable from initial load.

### Report · `GET /missions/{id}/report`

```text
Mission report                       Partial success
2 / 3 journeys completed            01:05   $0.082 settled
Verified findings                    1 verified group · 2 source claims
[High] Cart subtotal mismatch        Mercury · Arbiter verified
Expected  …     Observed …
Reproduction steps (ordered)
[Verifier screenshot]  [Detector screenshot]  [Duplicate sources]
Rejected / unresolved / invalid       Counts and reason per receipt
Coverage                              Login ✓   Search incomplete   Cart ✓
Agent performance                     Time · actions · tokens · settled/held
```

Use one report component per verified group. Lead with verifier evidence, support full-size authorized screenshots and label both sources. Show detector statements as untrusted and keep severity, expected/observed values and reproduction steps tied to the gate report. Expose evidence availability independently of the outcome. If zero findings, say “No verified findings in the completed scope” and show coverage and unresolved work alongside it. Keep late reconciliation timestamps distinct from the immutable report’s as-of totals.

### History · `GET /missions`

```text
Missions                                   [New mission]
[All modes ▾] [All statuses ▾]
Started             Mode       Outcome         Coverage   Verified   Cost
Dec 05 21:20        Swarm 3    Partial         2/3        1          $0.082
Dec 05 21:14        Solo       Completed       3/3        0          $0.055
[Older missions]
```

Use a bounded, tenant-scoped list with a clear empty state. P2 comparison uses selected product runs and shows differences in target/policy/model/coverage, spend and timing. Label it “Informal product comparison.” Keep controlled study results outside mission history.

### Components, responsive behavior and data provenance

Extend [the existing render helpers and routes](../../../frontend/web/app.py), [stylesheet](../../../frontend/web/style.css) and [API client](../../../frontend/web/client.py). Use shell → launch form/capability summary, mission header → agent roster/activity/replay summary, report summary → evidence groups/dispositions/coverage, and history → filter/paginated rows. Prefer ordinary semantic HTML. At 375px stack cards and report columns and transform roster/history rows into labeled records. At larger widths show two launch cards and a split roster/replay summary. Preserve landmarks, labels, focus, accessible disclosure controls, text alongside status colors, normal-text contrast of at least 4.5:1, reduced motion, keyboard access and an option to pause repeated updates without losing context. Keep one H1 and informative image alternatives.

| Display | Authoritative source |
|---|---|
| Roster, role, target, model, scope, limits | Capability response and immutable launch snapshot |
| Mission and agent states, current stage, elapsed | Persisted lifecycle/stage transitions and attempt timestamps. Elapsed uses start/end or server snapshot time. |
| Recorded action and result | Sanitized, attempt-scoped gateway event with sequence and status |
| Model requests, tokens, cost and held amount | Ledger rows for bound job/mission/grant, using trusted usage and pinned rate. Distinguish sent or uncertain reservations from settled calls. Missing metrics show “Unavailable.” |
| Candidate count and attribution | Current attempt results joined to stage and agent |
| Verification, duplicates and evidence | Arbiter reports, signed gate outcome, aggregation membership and hash-validated screenshot route |
| Final coverage and performance | Assigned stage rows vs valid completed results, action/event counts, attempt intervals, receipts and ledger totals at close |
| History loading/error, stale display and empty state | API outcome, snapshot timestamp and tenant-scoped pagination results |

For partial, cancelled and failed missions, display retained results, skipped work, reasons and held spend. Empty activity means “No actions recorded yet.” A pending report says “Waiting for independent verification.” An unavailable report explains verification failure and shows any valid stage evidence already committed.

## Implementation roadmap

| PR | Objective and changes | Dependencies / owner | Risks and acceptance |
|---|---|---|---|
| P0-1 Contracts and durable orchestration | Approve authority model, migrations, transactions, admission, idempotency, tenant routes and cancellation state. Reuse Store, ControlPlane and UserStore patterns. | Joint design. Waseem owns queue and tests. Elad owns web/API consumer fixtures. | Races, wrong worker and unauthorized membership. Tests A4, A5, A7, A9. |
| P0-2 Real Solo and Swarm | Reuse isolated broker, OpenAI adapter, AgentHarness, lease and ledger. Add product grant, Atlas continuity and specialist dispatch. | P0-1 contract. Waseem owns harness/control-plane or explicitly delegates. | No isolated fallback, cap races and accidental independent Atlas contexts. Tests A1–A5, A8. |
| P0-3 Arbiter and report | Route mission attempts to replay assertions, assemble findings, dedup and close safely. Reuse report, gate and evidence helpers. | P0-1 protocol, P0-2 integration for joint test. Elad owns verification/reporting. | Legacy policy drift or invalid evidence. Tests A6–A9. |
| P0-4 Functional web | Launch, detail, cancel, evidence and final report with existing shell. Add normal launcher integration and real-browser fixture walkthrough. | Frontend fixtures after P0-1, release after P0-2 and P0-3. Elad owns web/E2E. | Direct API vs normal UI paths disagree. Tests A1–A9 end to end. |
| P1 Dashboard and history | Design refinement, safe events, per-agent metrics, mobile evidence and tenant history. | P0 accepted. Elad owns web CSS and browser tests. | Stale metrics, leaked raw traces, focus loss. Tests A7 and A10. |
| P2 Fleets and comparison | Five/seven capability gates, public subset plans, capacity proof and informal comparison. Optional harness selector after equivalent scope and security conformance. | P0/P1 stable. Joint review of allocation/profile. | Roles overlap or exceed host limits. Tests A3–A6, A8 and A11. |

Parallel lanes after contract review: Waseem takes the store/harness/ledger path, Elad takes the verification/reporting path and can split frontend/CSS from real-browser acceptance using contract fixtures. Assign only one writer to shared API wiring and the development log per integration slice. Independent reviewers inspect diffs and run reproductions without editing those files. Bring slices together on a new product integration branch, run the normal launcher path, and review before landing.

### P2 allocation

Keep the same three journeys, with distinct priorities and a pinned role-plan version per width. At **five**, add **Locksmith** for sign-out and signed-out account recovery, and **Tally** for quantity changes and cart arithmetic. Tighten Sentinel to sign-in, invalid credentials and authenticated account access, and Mercury to product addition/removal, persistence and discounts. At **seven**, add **Lens** for blank and no-match search, leaving Scout case, term matching and discovery, and **Ledger** for discount behavior, leaving Mercury cart assembly/removal and persistence. Verify that each role has required setup controls, its own session, a bounded compatible assertion subset and a real acceptance fixture. Product-only trusted plan/allowlist support is needed where `IsolatedJourney` currently accepts only the full catalog or its existing special cases. Require measured simultaneous sessions and enough per-agent hold capacity on the approved host. Disable any unsupported width server-side.

## Acceptance criteria

| Test | Measurable pass condition |
|---|---|
| A1 · Atlas | Real browser operations hit Login, Search and Cart in order via the isolated team tool loop and mocked Responses transport. Exactly one logical agent/session is recorded. A typed model decision unique to Login affects the next provider request, and Cart receives cumulative valid state. Foreign/stale checkpoint and restarted conversation variants fail. |
| A2 · Tool and provider boundary | With a mock, capture the actual OpenAI request shape and each observe → activate → report loop. Verify reserves before sends and real Chromium actions. No network outside approved test boundaries. Separate approved live smoke proves one Solo and one Swarm through the web with genuine metered calls for each agent, and saved sanitized receipts. |
| A3 · Swarm | Rendezvous three requests/active tool loops so a serial implementation times out. Assert intersecting attempt intervals, unique session/control/IPC/browser identities, no shared cookies or sibling transcripts, and bounded lane admission. |
| A4 · Budget | Parallel reservation race with room for only one hold yields one outbound call; assert child, mission and aggregate grant ceilings, integer money handling, no double charge on idempotency replay, and uncertain records survive interrupted/restarted attempts. Expired or mismatched grants send zero requests. |
| A5 · Lifecycle | Cancel before claim, during tool use, during provider I/O and during verification. Assert queued jobs cannot start, late results cannot publish, processes/sockets close or cleanup is explicitly unconfirmed, existing uncertain holds persist, and repeated requests stay idempotent. Test process loss, stage restart reconstruction, invalid checkpoints and safe fresh retries. |
| A6 · Arbiter | Valid committed assertions replay in a fresh browser. Each verified group has evidence, steps, severity and correct job/attempt/source. Wrong-attempt, missing, changed or sensitive evidence stays unpublished. Equivalent verified outcomes group with complete provenance, while distinct operands and unresolved receipts stay separate. |
| A7 · Tenancy | Two tenant sessions plus forged input and logged-out clients exercise every mission, child, history, status, cancel and evidence endpoint. Unauthorized tenant misses return 404, session/CSRF failures block writes, and escaping/CSP survive hostile untrusted text. |
| A8 · Failure | Inject provider timeout, one failed specialist, verification failure and budget refusal. Healthy work remains visible, incomplete work never reads as complete, and final status/time/spend agree with persisted records. Host or misconfigured approval fails before spend, with no legacy fallback. |
| A9 · Compatibility | Existing job API, startup/quickstart, older stored records, operator routes, Oscar, baseline, Study 3 mock runner/receipt semantics and Codex Cart tests retain their behavior. No changes to study pins, plans, configuration, manifests, scoring or published results. |
| A10 · Real product display | Chromium launches both modes, reads genuine events and independently reaches evidence. Keyboard-only run, 375px layout, text contrast, pausable refresh, loading/empty/partial/unavailable states and history pagination pass. |
| A11 · Wider fleets | Five and seven each pass concurrency, context, cap, cancellation and unique-role coverage tests. Invalid profile/width is rejected server-side and excluded from launch capabilities. |

Run `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .` and `uv run mypy`. Run isolated integration on the supported Linux host and report skips explicitly. Use `httpx.MockTransport` or existing mock providers in automation, with real gateway and browser operations for browser acceptance. Pass evidence and failure cases in normal entry points. Paid validation requires explicit provider, model and budget approval for the product and an approved exact host. If pending, label live validation pending and keep live launch gated.

## Claude Code prompt

```text
You are Elad’s implementation agent for AI Website QA Team. Read AGENTS.md and
docs/handoffs/multi-agent-product/HANDOFF.md. Start from current main on a
new implementation branch. Recheck open PRs, ownership and the Study 3 freeze.

Deliver P0 end to end before P1 or wider fleets. Implement the durable,
authenticated mission workflow through the normal web launcher. SOLO is
one Atlas session with demonstrable cross-stage model continuity. SWARM
runs Sentinel, Scout and Mercury concurrently in independent contexts.
Use the isolated, brokered team harness and existing OpenAI adapter.
Arbiter is independent and deterministic. Preserve the existing single-
journey routes and the separate Cart-only Codex CLI production harness.

Use the plan, contracts, wireframes and acceptance IDs in this handoff.
Confirm joint decisions via review and advance independent work in the
meantime. Respect AGENTS.md ownership. Coordinate Waseem-owned changes
with him or secure explicit delegation. Use separate worktrees and
disjoint files for parallel work if authorized. Keep implementation PRs
small and make one owner responsible for shared API wiring.

Write failing tests before behavior changes. Run each red test and check
that it fails for the intended reason. Implement, run green, debug,
reproduce regressions, and rerun the checks until the full slice passes.
Use gstack plan-eng-review, verify, review and ship as available under
AGENTS.md. Use qa only against the configured loopback shop. Exercise the
real browser, worker, broker, ledger and verification gate with a mocked
provider. Prove overlap, Atlas continuity, spend and cancellation races,
tenant isolation, valid evidence and truthful UI from real records.

Preserve Study 3's files, pinned conditions, hidden inputs, receipts,
scoring and results. Keep product databases, artifacts and spend scopes
separate from Study 3. Work only on the authorized local benchmark with
named controls. Preserve browser sandboxing, fail-closed behavior,
credential protection and independent verification. No paid model calls
without separate provider, model and budget approval. If live approval
is pending, finish the mocked end-to-end path and keep live launch gated.

For each slice, get an independent diff review and require reproductions
for review findings. Fix verified findings test-first, then run focused
and full checks in the integration branch. Record commands, red and green
results, actual skips, failures, human corrections and source of evidence
in the development log. Open PRs for human review. Do not merge or push
to another developer’s branch. Continue through authorized debugging and
integration until done, and identify specific blocked decisions or any
verification that still requires separate approval.
```
