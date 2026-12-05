# Team-built QA harness

Issue #3 adds an agent runtime and an opt-in Worker adapter. The current FastAPI registration still uses the deterministic Login worker. The team agent accepts one structured assignment with a job ID, attempt, configured benchmark origin, functional objective and deadline. It sends a bounded conversation to a model, validates one tool call per turn, executes the call through an injected browser capability, and feeds the observation back as untrusted data. The model chooses and sequences actions based on what it observes.

## Tool boundary

The trusted caller configures the exact loopback benchmark origin and a small list of approved control IDs. The browser factory takes the assignment and returns an async context manager bound to that attempt. Its handle offers `observe()` and `activate(control)`. The gateway owns context creation, cleanup, origin and egress enforcement, control mapping, synthetic credential injection and evidence collection. Each response provides bounded, secret-free text and an optional opaque evidence reference. The factory must keep credentials, raw traces and private benchmark data out of observation text.

The model sees only the objective, approved tool schemas and sanitized observations. It can choose which approved control to use and when. There is no model-supplied navigation, selector, input value, credential reference, shell, or file path. The runtime checks the exact origin before opening the gateway. Unknown tools, unknown controls and extra arguments stop the attempt. The prompt is an additional cue to treat observations as data. The allowlist is the enforcement mechanism. Browser and network isolation still depend on the injected gateway.

A final report cites an observation with an evidence reference at or after the first control activation. The runtime supplies the actual steps, observation text and evidence reference. Passes and bug candidates remain detector judgments. Infrastructure errors and invalid evidence fail the attempt. A separate verifier must produce any verification verdict. When the harness is built with property offers, a bug candidate must name one offered public property and its operands through `report_assertion`, and the plain `report` can only pass (`docs/VERIFICATION.md`, "What the harness is offered").

## Running and accounting

Run offline with `uv run pytest -q tests/harnesses`. These tests have fake gateway handles, fake model replies or mocked HTTP transport, and guards against network calls. They cover Control Plane dispatch, cancellation, status, restart and persisted V1 results. The existing browser integrations exercise the separate deterministic worker.

The packaged OpenAI adapter accepts only a mocked transport and an explicit synthetic credential. The isolated Cart broker checks the attempt lease and reserves against the existing durable ledger before each mock call. Complete usage settles the hold and ambiguous usage remains uncertain. The default cost limit is zero. Live provider activation remains blocked under [the launch readiness decision](FIRST_MODEL_LAUNCH_READINESS.md).

## Contract decisions for joint review

The existing `Worker.start(Job) -> Result` adapter handles all three journeys, attaches attempt-owned candidates and preserves measured usage. The legacy no-gateway mode remains zero-cost.

Before wiring the paid path into the Control Plane, agree on:

1. **Injection and authority.** Keep attempt-bound gateway injection, with the gateway mapping approved controls to its own action implementation. Agree whether to inject the factory at worker construction or pass the handle at start.
2. **Reproduction and evidence.** Decide how harness action references map to the gateway's authoritative attempt action IDs, and how to return typed evidence references for replay. Current action IDs are harness-local sequence numbers. The gateway must own the authoritative action log.
3. **Usage and persistence.** Agree on the result or settlement record that will carry nonzero costs, tokens and failed-request reservations. Keep job and attempt identifiers consistent across the cost ledger, findings and artifacts. Decide V1 migration behavior before changing shared models.

The opt-in path uses Elad’s existing gateway and independent verifier. Changes to the shared assertion and API contracts still need joint review.

## Studio 6 provenance

TischTeam's Studio 6 `research_engine.py` inspired the turn loop, per-action validation and cancellation. `research_common.py` and `run.py` informed compact execution receipts. `openai_provider.py` and `openai_responses.py` informed normalized provider calls. `spending.py` inspired reserve-before-send, settlement and retained uncertain usage. Issue #3 uses a newly written implementation, typed attempt results, one call per turn, local control capabilities and no Tavily, research prompts, report synthesis, search barriers or copied Studio 6 source.

## Opt-in scripted shop worker

The API defaults to the existing deterministic detectors. On the localhost shop, set `QA_BENCHMARK_KIND=shop` and `QA_SHOP_DETECTOR=scripted-team` to register the team harness through its existing supervised worker entry. It uses fixed public controls and a zero-price scripted model for Login, Search and Cart. Jobs from this opt-in mode cannot resume a started attempt. It writes gateway evidence and candidate findings for the normal independent verifier.

The real-browser injection regression uses a model double that obeys the hostile page and proves the unlisted control never reaches the gateway. An import guard covers the harness and worker modules. The scripted path runs trusted repository code. The separate Linux-isolated Cart mock path retains its own stricter runtime and broker boundaries.

The scripted shop worker emits `detector_label: "scripted, knows expected values"` in
the Control Plane result. #50 requires this provenance before attributing any scripted-team
worker receipt. The trusted factory supplies the label; model tool output does not set it.
A fresh subprocess imports the worker and verifies that only the public shop controls module
is loaded from the shop package. This checks import dependencies. The separately namespaced
mock Cart path supplies runtime isolation evidence.

Joint review for #53 covers the optional result field and the shared `BrowserTools`
return type (`Observation | dict[str, str | None]` for both methods). The harness validates
either shape into `Observation` before use. #54 independently extends the same app factory
with `operator_tokens`; the integrated factory must retain both opt-ins.
