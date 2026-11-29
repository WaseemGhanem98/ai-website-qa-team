# Exact-host live-agent preflight

**NOT READY FOR API KEY.** This preflight uses synthetic credentials, a mock HTTP transport and only the loopback benchmark. It does not activate a provider or authorize a launch.

## Reviewed baseline

The baseline is consolidated `main` at `fdae9843b56facd7129a992cc757f2825b7c451b`. The newly pulled Web changes include the stuck-verification handling and retain explicit scripted-detector labeling. No live dispatch option exists in the Web UI.

| Layer | Already implemented | Still needed for live execution |
|---|---|---|
| Detector | `AgentHarness` selects named browser controls using public observations. The isolated Cart worker mounts a projected runtime and a Unix capability. The target, journey and attempt are fixed. The prompt gives a Cart objective and public assertion schema. | Jointly freeze the first run's permitted actions and exact authorization scope. Keep the operator's seeded scenario and scoring plan outside the prompt. |
| Provider | `OpenAIModel` constructs one bounded Chat Completions request and rejects non-mock transport. `MockAttemptBroker` runs in the supervisor and checks capability, sequence and current lease. | Confine a separate credential principal and broker, validate a provider-only relay at the OS boundary, and bind one authorized send to one reservation. |
| Accounting | The ledger reserves uncertainty before transport, settles known mock usage and preserves ambiguity. The offline reconciliation method now prevents using the same digest for more than one reservation. | Authenticate the upstream evidence and bind a stable provider request identifier to the reservation, attempt, model and project. Digest equality detects exact duplicates. It cannot authenticate a receipt or detect a differently encoded copy of the same charge. |
| Publication and evaluation | Native Chromium and a separate detector namespace exercise the synthetic target. Independent replay and the signed gate decide publication. The evaluation runner distinguishes attempted, reliable and missing-usage trials. | Retain the signed gate and complete receipt chain for the first run. Expansion and performance claims require separate evidence after a successful live run. |
| Production and operator interface | `ProductionWorker` has a preparatory adapter and a distinct opt-in fake executable for offline conformance. Operator API transport and tenant scope exist on main. | [#55](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/55) still needs joint approval of the separate production transport. [#57](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/57) still needs a joint decision on actor mapping and token rotation and a controlled API outage response. Keep Web delegation disabled. The proposed first team-harness run can use a trusted operator path if its OS identity and grant mechanism are approved. |

## Ubuntu resource and sandbox evidence

Test host was Ubuntu 24.04.3 LTS, x86_64, Linux 7.0.0-43-generic, bubblewrap 0.9.0 and Python 3.12.12. No host settings were changed. An unprivileged transient user unit applied real cgroup v2 CPU, memory and task controls. Separate disposable canaries observed a fork refusal at the group cap, increased CPU-throttling and OOM counters, and deadline termination of a child that had created a new session.

The launch identity matters. An ordinary transient user **service** started as AppArmor `unconfined`. On this host it failed the user-namespace UID mapping with `Operation not permitted`, the detector namespace checks skipped, and Chromium could not start with its native sandbox. The resource settings alone therefore did not qualify that service. A transient user **scope** inherited the working `vscode (unconfined)` launch context, and its detector namespace preflight passed. It remains under the workstation user's identity.

The previously proposed 128-task budget is too small for the combined offline acceptance run. At 2 GiB and one CPU's quota, the tested 128-task scope hit `pids.events:max` repeatedly and seven Chromium or isolated Cart cases failed. The kernel counts threads as tasks. Do not size a live unit using that limit. The 256-task scope passed all 46 cases with zero skips, including all eleven namespace cases. The kernel recorded a peak of 163 tasks, no PID-limit hits, and peak memory of 356,315,136 bytes with no OOM events. This is a characterization of the mock fixture, not a production resource approval or a proof of separate broker confinement.

### Reproduce the scoped mock acceptance

Run from a clean checkout on the intended Ubuntu workstation with the locked Python toolchain and working sandbox. The scope inherits the caller's existing AppArmor launch context. The fixture command has no real transport.

```bash
qa_python="$(uv run --offline --no-sync python -c 'import sys; print(sys.executable)')"
systemd-run --user --scope --collect --quiet \
  -p MemoryMax=2G -p TasksMax=256 -p CPUQuota=100% \
  /usr/bin/env -i HOME="$HOME" PATH=/usr/bin:/bin LANG=C.UTF-8 \
  "$qa_python" -m pytest -q -ra \
  tests/control_plane/test_first_model_policy.py \
  tests/control_plane/test_mock_broker.py \
  tests/integration/test_isolated_mock_broker.py \
  tests/harnesses/test_first_model_smoke.py
```

Inspect the test summary for skips. A scope acceptance report must account for all eleven namespace cases. Individual disposable cgroup deadline tests used a transient service with `RuntimeMaxSec` and `KillMode=control-group`. This scope command does not install an independent whole-run deadline. The existing application attempt and request bounds still apply.

## Before any live request

1. Choose an approved launch service identity that preserves the working sandbox. Demonstrate the complete detector, Chromium and broker process trees under its resource and teardown controls on the intended host.
2. Implement and verify broker-only credential delivery, a separate confined broker principal and actual OS-enforced provider-only egress. A working mock network namespace alone cannot establish provider access policy.
3. Bind authenticated provider usage to the exact request. Keep uncertain holds across restart and cancellation when upstream evidence is unavailable. The new digest guard is offline defense in depth.
4. Freeze the exact provider, model, rates, allowlist, limits, Cart benchmark and one-run authorization only after these checks pass. Use the existing [candidate experiment profile](FIRST_MODEL_EXPERIMENT_PROPOSAL.md) as the discussion record.
5. Obtain explicit approval of the scoped run and both owners' applicable security decisions. Keep the key outside the checkout. Revoke a credential if exposure is known. No existing dotenv credential is part of this procedure.
