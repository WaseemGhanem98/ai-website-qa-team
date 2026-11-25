# Browser Gateway and isolation

**Goal.** Keep browser capabilities fixed to the authorized loopback fixture, with real Chromium proof that policy-refused actions produce no unexpected destination hits. Elad owns `src/browser/` and browser tests. Waseem owns the isolated process launcher and model broker. Changing the boundary or public browser tool interface is a **Joint Decision**.

**Starting branch.** Read the composed `integration/round2-offline` first. For #48 guard-test overlap start a new review branch from the candidate and inspect the unique delta of `tests/uncovered-guards` at `d651d1c`. #35 protections already appear on #44 via #40. #42/#44 supply isolated Cart, and #53 supplies the separate scripted all-journey route. #55 proposes a future transport.

| State | Evidence |
|---|---|
| **Done and verified** | Typed gateway actions, named controls, route/scope enforcement, worker refusal, download and popup containment, and distinct Chromium network namespace in the isolated mock Cart tests. The fresh-interpreter import check in #53 protects import dependencies for scripted workers. |
| **Implemented but awaiting integration/review** | #48 adds negative guard coverage. #53 accepts a typed observation or a gateway dictionary; check shared `BrowserTools` contract and keep normal gateway dicts compatible. |
| **Confirmed missing or failing** | There is no approved external egress relay, configured aggregate cgroup budget, or supported arm64 isolated launcher on this candidate. Source limits come from the current mount layout and host probe, not from a new arm64 run. |
| **Blocked by a joint decision** | Production relay topology, credential process, resource policy, network-denial telemetry and whether verifier isolation needs a separate namespace on each supported host. |

## Start here and reproduce

- `src/browser/gateway.py`: `Scope`, `ActionRequest`, `Gateway.perform` and the deny-all sink. `src/browser/tools.py`: `GatewayTools.observe`, `activate`, `gateway_factory`. `src/harnesses/agent.py` validates observations and rejects extra or unlisted controls. The gateway owns actual action selection.
- `src/control_plane/isolated_team.py`: `detector_sandbox_command`, `detector_sandbox_available`, `IsolatedCartWorker`. `docs/ISOLATED_MOCK_EXECUTION.md`, `BOUNDARY_OF_TRUST.md`, and `PRODUCTION_HARNESS_ISOLATION.md` separate gateway routing from kernel containment.
- Run `uv run pytest -q -rs tests/browser/test_gateway.py tests/security/test_adversarial.py tests/harnesses/test_scripted_shop.py tests/integration/test_isolated_mock_broker.py`. Run `uv run python -m scripts.check_browser` first.
- Reproduce the support limit by running the namespace suite and checking the preflight status on the intended host without modifying its configuration. On validated Ubuntu 24.04.3 x86_64, kernel 7.0.0-43 and bubblewrap 0.9.0 the mock tests run. Hosted and macOS skips explain absent evidence. Browser-level route and proxy tests do not demonstrate kernel-level egress denial.

## In order

1. Compare #48's guard tests with candidate equivalents. Keep both fixture coverage and exact rejection reasons where they add a distinct assertion. Prove new negative tests fail under a small mutation to the corresponding guard, using loopback only.
2. Review #53's gateway observation adapter with Waseem. Specify supported shape, refusal behavior, screenshot provenance and sensitive-text handling. Keep no-path and no-selector expansion.
3. With Waseem, confirm the presentation machine, run native Chromium plus namespace endpoint-counter cases, and record actual versions, network topology, skipped cases and failure outcomes. Obtain operator approval before touching cgroups or host security.
4. Keep #55's provider relay and live egress pending until the team approves the exact controls and tests. A refused HTTP request and an unreachable kernel destination are different evidence.

**Do not modify** the broker, resource limits, production authorization, or arbitrary URL policy from this issue alone. Retain named actions, deny-by-default egress, masking, attempt-bound evidence and the native sandbox. Use only synthetic credentials and loopback canaries.

**Done means** reviewed browser tests prove the declared host's scope, canary and provenance guarantees, with platform skips and future provider gaps recorded separately. Elad signs off browser behavior and Waseem signs off supervisor and broker interaction.

**Focused agent task.** Compare #48 with the candidate, keep only unique justified browser guard tests, and run the focused commands. Document any launcher support gap and leave shared settings for both humans.
