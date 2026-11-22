# Team-built QA harness

Issue #3 adds an agent runtime and an opt-in Worker adapter. The current FastAPI registration still uses the deterministic Login worker. The team agent accepts one structured assignment with a job ID, attempt, configured benchmark origin, functional objective and deadline. It sends a bounded conversation to a model, validates one tool call per turn, executes the call through an injected browser capability, and feeds the observation back as untrusted data. The model chooses and sequences actions based on what it observes.

## Tool boundary

The trusted caller configures the exact loopback benchmark origin and a small list of approved control IDs. The browser factory takes the assignment and returns an async context manager bound to that attempt. Its handle offers `observe()` and `activate(control)`. The gateway owns context creation, cleanup, origin and egress enforcement, control mapping, synthetic credential injection and evidence collection. Each response provides bounded, secret-free text and an optional opaque evidence reference. The factory must keep credentials, raw traces and private benchmark data out of observation text.

The model sees only the objective, approved tool schemas and sanitized observations. It can choose which approved control to use and when. There is no model-supplied navigation, selector, input value, credential reference, shell, or file path. The runtime checks the exact origin before opening the gateway. Unknown tools, unknown controls and extra arguments stop the attempt. The prompt is an additional cue to treat observations as data. The allowlist is the enforcement mechanism. Browser and network isolation still depend on the injected gateway.

A final report cites an observation with an evidence reference at or after the first control activation. The runtime supplies the actual steps, observation text and evidence reference. Passes and bug candidates remain detector judgments. Infrastructure errors and invalid evidence fail the attempt. A separate verifier must produce any verification verdict.

## Running and accounting

Run offline with `uv run pytest -q tests/harnesses`. These tests have fake gateway handles, fake model replies or mocked HTTP transport, and guards against network calls. They cover Control Plane dispatch, cancellation, status, restart and persisted V1 results. The existing browser integrations exercise the separate deterministic worker.

A trusted integration can construct `AgentHarness` with an approved gateway factory and `OpenAIModel`, and call `run(assignment)` after model and budget approval. Credentials come from `OPENAI_API_KEY`. This adapter targets the pinned [GPT-5.4 mini snapshot](https://developers.openai.com/api/docs/models/gpt-5.4-mini) through [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create), with strict functions, a 512-token output cap, disabled storage and no HTTP retries or redirects. Providing credentials alone cannot authorize a run. The default cost limit is zero.

Pricing uses rounded-up standard rates of 1 and 5 micro-USD per input and output token. Before each request, reserve the published maximum context (400,000 tokens) plus the capped output, or 402,560 micro-USD under this policy. This deliberately over-reserves short prompts. Valid usage settles the reservation against measured token counts. A request without usable accounting leaves a reservation event without a settlement and stops the attempt. An overrun is recorded and stops execution. This is local per-attempt accounting. The cross-attempt and shared ledger remain Issue #7. Review the pinned model, pricing and spend approval before a live run.

The harness writes an exclusive per-attempt JSONL trace with timestamps, action IDs, allowed control names, counters, reservations and terminal events. It excludes arguments, page text, model transcripts, provider bodies and credentials. Structured results may contain the gateway's sanitized observation. Protect artifacts as local attempt data. Cancellation closes the gateway through its context manager. Timeouts are cooperative and do not guarantee termination of a hung dependency. A retry starts a new context and uses a new attempt number and trace path.

## Contract decisions for joint review

Contract V2 remains a proposal. The existing `Worker.start(Job) -> Result` adapter handles zero-cost Login runs. V1 requires `cost_microusd: Literal[0]`. The adapter rejects a model with a nonzero reservation before dispatch. The native harness result preserves nonzero usage and cost when used by a trusted integration.

Before wiring the paid path into the Control Plane, agree on:

1. **Injection and authority.** Keep attempt-bound gateway injection, with the gateway mapping approved controls to its own action implementation. Agree whether to inject the factory at worker construction or pass the handle at start.
2. **Reproduction and evidence.** Decide how harness action references map to the gateway's authoritative attempt action IDs, and how to return typed evidence references for replay. Current action IDs are harness-local sequence numbers. The gateway must own the authoritative action log.
3. **Usage and persistence.** Agree on the result or settlement record that will carry nonzero costs, tokens and failed-request reservations. Keep job and attempt identifiers consistent across the cost ledger, findings and artifacts. Decide V1 migration behavior before changing shared models.

The next integrated milestone needs Elad's Issue #4 gateway and a joint decision on these shapes. Multi-journey results and verifier verdicts stay with the relevant contract and component work. No gateway implementation, API change, or live provider test is included here.

## Studio 6 provenance

TischTeam's Studio 6 `research_engine.py` inspired the turn loop, per-action validation and cancellation. `research_common.py` and `run.py` informed compact execution receipts. `openai_provider.py` and `openai_responses.py` informed normalized provider calls. `spending.py` inspired reserve-before-send, settlement and retained uncertain usage. Issue #3 uses a newly written implementation, typed attempt results, one call per turn, local control capabilities and no Tavily, research prompts, report synthesis, search barriers or copied Studio 6 source.
