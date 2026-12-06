# Round 4 (2026-12-06): Waseem's fixes for model-side reliability

Read [AGENTS.md](../../AGENTS.md) first, then the Results sections of [STUDY_3_PREREGISTRATION.md](../STUDY_3_PREREGISTRATION.md#results) and [STUDY_4_PREREGISTRATION.md](../STUDY_4_PREREGISTRATION.md#results).

## Why this round

Both newest studies stopped on unreliable trials, not on infrastructure:
- Study 3 halted on stop rule R5 after 2 of 10 repetitions.
- Study 4's pilot gate stopped it before it started.

In the 48 paid trials, 18 were unreliable because a journey failed on the model's output. #141 bounded the report schemas, and `invalid_report` did not recur in Study 4's pilot. These failures remain:

| Code | Journey failures in the 48 trials | Raised in |
|---|---|---|
| `invalid_report_evidence` | 4 | `src/harnesses/agent.py`, the report branch of the tool loop |
| `malformed_provider_response` | 4 | `src/harnesses/live_openai.py`, `LiveOpenAIModel.decode` |
| `assertion_operand_not_taken` | 2 | `src/harnesses/agent.py`, `parse_report` |
| `invalid_report` (before #141) | 10 | `src/harnesses/agent.py`, `parse_report` |

Two problems sit beside these:
- **The receipts cannot say why.** Trial receipts keep no model output, and each code covers several causes. So a failure cannot be explained after the run.
- **Lease loss under load.** Study 4's first dry run lost 5 of 140 trials to `lease_expired` and `attempt_inactive` while the host was busy.

Together, these are what stand between the project and a finished ten-repetition study.

## Rules for every task

- **Your code.** Every task sits in `src/harnesses/`, `src/control_plane/` or `src/evaluation/`, with tests in `tests/harnesses/`, `tests/control_plane/` or `tests/evaluation/`.
- **No paid model call, no key and no network.** Use the scripted models and test doubles already in `tests/harnesses/test_team_agent.py` and `tests/harnesses/test_property_offers.py`.
- **Test-first.**
  - Write the failing test, run it, and record the red run (command and failing test names) in `docs/AGENT_DEVELOPMENT_LOG.md`.
  - Then implement, and record the green run.
  - Mutation-check the new guard.
- **The four checks.** `uv run pytest -q` (with a short `--basetemp`), `uv run ruff check .`, `uv run ruff format --check .` and `uv run mypy`.
- **New codes.** Every new failure code must be a fixed string. Add it to `MODEL_SIDE` in `src/evaluation/stop_rules.py` when the model caused it, because an unknown code counts as infrastructure for R4.
- **One task, one branch, one PR.** Branch from `main`. Elad reviews and merges, and nobody pushes to the other person's branch.
- **Deadline.** Open each PR by **2026-12-09**. The submission is due 2026-12-11.

Give an agent a task like this:

```text
Read AGENTS.md, then docs/handoffs/round-4-reliability.md. Do task W<n>, test-first, on a new branch from main. Record the red and green runs in docs/AGENT_DEVELOPMENT_LOG.md. Open one PR for Elad's review.
```

**Order.** W1 and W2 are small and make every later failure explainable, so do them first. W3, W4 and W5 are independent of each other. W2, W3 and W4 all edit `src/harnesses/agent.py`, so land them one at a time and merge `main` into the next branch (never rebase).

## W1. Say why a provider reply was refused

**Problem.** `LiveOpenAIModel.decode` turns every refused reply into `malformed_provider_response`. That code covers several different events:
- a response whose `status` is not `completed` (for example `incomplete` after the output-token limit);
- a reply with text and no function call;
- two function calls in one reply;
- a reply that names another model.

The first three are the model's behaviour. A reply that names another model is a provider fault.

**Do.**
- Replace the single `raise ValueError` paths in `decode` with fixed codes, one per case. For example: `provider_response_incomplete`, `provider_no_tool_call`, `provider_multiple_tool_calls`, `provider_model_mismatch`.
- Keep `malformed_provider_response` for anything that does not parse at all.
- Add the model-side codes to `MODEL_SIDE`. Leave `provider_model_mismatch` out of it: R3 says such a reply ends the study.
- Do the same in `src/harnesses/openai_model.py`, the Chat Completions decoder used by the mock broker, so both paths name the same cases.
- Check that `src/control_plane/worker_diagnostic.py` still maps the codes it must.

**Done means.**
- One decoder test per case, each with a captured-shape response body. Test data only, no network.
- A test that each new model-side code is in `MODEL_SIDE`.
- A test that `provider_model_mismatch` counts as infrastructure.

## W2. Name the field a refused report broke

**Problem.** `parse_report` turns any Pydantic failure into `invalid_report`. Study 3 had 10 of them, and nobody can say which field was wrong.

**Do.**
- In `parse_report`, map the first validation error's field to a fixed code:
  - `invalid_report_evidence_action`, `invalid_report_quantity`, `invalid_report_item`, `invalid_report_property`, `invalid_report_outcome`;
  - `invalid_report` for anything else.
- Never put the model's value in the code or in the trace.
- Add the new codes to `MODEL_SIDE`.
- Update the existing tests that expect `invalid_report` for a specific field. They are in `tests/harnesses/test_property_offers.py`, around the parameter table that lists `"invalid_report"`.
- `src/control_plane/mock_broker.py` also raises `invalid_report`; keep it consistent.

**Done means.**
- One test per field.
- A test that an unknown failure still gives `invalid_report`.
- A test that no code contains the submitted value.

## W3. Keep the cited action inside the range the harness accepts

**Problem.** The harness refuses a report (`invalid_report_evidence`) whose `evidence_action` is before the first control activation, after the last observation, or points at an observation with no evidence. The schema allows all three. 4 journey failures came from this.

**Do.**
- Build the report tools each turn with the current valid range: `minimum` = the first activation's action id, `maximum` = the number of observations.
- Offer the report tools only once at least one observation with evidence exists after an activation. `model_tools` is already called once per turn in `AgentHarness.run`, so pass it the bounds.
- Say in the tool description which actions have evidence.
- `codex_cli.py` builds its tools from `model_tools` too. Decide whether its MCP tool list can change per turn. If it cannot, keep its current schema and say so in the PR.

**Done means.**
- A schema-against-check test in the style of `tests/harnesses/test_report_schema.py`: for each cited action, the schema accepts it exactly when the loop would.
- A scripted-model test where a report before any activation is no longer offered.
- The existing `invalid_report_evidence` tests still pass. The check in the loop stays as the backstop.

## W4. Let each property take only its own operands

**Problem.** `report_assertion` has one flat schema. `item` and `quantity` are nullable when not every offered property takes them, so the model can send an operand its property does not take (`assertion_operand_not_taken`), or leave out one it needs.

**Do.** Make the schema say which operands go with which property. Two options:
- **One tool per property**, for example `assert_cart__line_quantity_total` with exactly its operands. A function name must match `^[a-zA-Z0-9_-]+$`, so the `.` needs mapping back.
- **A single tool whose parameter is an `anyOf`**, one variant per property. Strict mode allows `anyOf` below the root but not at it.

Pick one, and write the choice and its reason in the PR.
- The offers and the decoys must stay indistinguishable in the schema: same order, same shape.
- `parse_report` keeps its checks as the backstop.

**Done means.**
- A test that for every offered property, the schema accepts exactly the operand sets `parse_report` accepts.
- A test that decoys and real properties are built the same way.
- A test that only strict-mode keywords are used, like the one in `tests/harnesses/test_report_schema.py`.

## W5. Don't lose trials to a busy host

**Problem.** The engine's worker lease is 5 s, renewed every 1.7 s (`src/control_plane/engine.py`, `lease_seconds=5.0`). On a loaded host the renewal can come late, and the attempt is failed with `lease_expired`. The budget then refuses its next call with `attempt_inactive`. Study 4's first dry run lost 5 of 140 trials this way; a rerun on an idle host lost none.

**Do.**
- Make the lease configurable for the evaluation runner, with a default long enough for a loaded host (for example 30 s). Pass it from `scripts/run_model_eval.py` through `src/evaluation/runner.py` to the `Engine`.
- Keep a short lease where a test or the API needs one.
- A longer lease delays the reclaim of a truly dead worker. Say what that delay is, and check that the trial deadline still bounds every trial.

**Done means.**
- A test with a renewal delayed past 5 s but within the new lease, where the attempt survives.
- A test where a worker that stops renewing is still reclaimed, and the trial is failed as infrastructure.
- The flag recorded in `run.json`, so a run's lease is part of its receipt.

## Not in this round

- **Isolating the local web app's AI mode.** Its worker still reads the key. That is a larger change than this round allows.
- **A paid run.** Any new study needs its own preregistration and Elad's approval of provider, model and caps. About $11.59 is left under his $15 ceiling.
