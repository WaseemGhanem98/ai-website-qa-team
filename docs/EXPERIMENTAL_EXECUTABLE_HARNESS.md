# Offline executable Production Harness experiment

**NOT READY FOR API KEY.** This is an opt-in synthetic worker for Cart. It is separate from the legacy ProductionWorker and the proposed #55 Codex CLI architecture. API startup, ordinary demo runs and existing workers have no experimental registration.

## Reproduce

Use the locked Python 3.12 environment and its pinned Chromium on supported Linux with working bubblewrap user, mount, PID and network namespaces. The rehearsal prints the Git revision and dirty state, checks the host and sandboxed Chromium first and treats unexpected pytest skips as missing evidence.

```bash
uv run --offline --no-sync python -m scripts.demo_check --isolated
uv run --offline --no-sync python -m scripts.demo_check --isolated --experimental
uv run --offline --no-sync pytest -q -vv tests/harnesses/test_executable_harness.py -k same_cart
```

The normal isolated rehearsal leaves the new transport off. The experimental flag adds seeded and clean dual-harness cases and security regressions. Run on loopback only. No provider or credential is needed.

## Implementation and comparison

- A trusted Python caller must inject `FakeExecutable(FAKE_SCRIPT)` into `ExperimentalProductionWorker`. The accepted path is the single bundled fixture. The launcher stages it read-only inside bubblewrap, calls the fixed isolated Python interpreter and supplies only the explicit launcher environment. There is no installed-CLI lookup or fallback.
- Bounded JSONL events contain the host-selected run, job, worker, session, attempt and increasing sequence. The prototype accepts one start, the three Cart controls in order, one claim bound to action three, and one exact synthetic-usage event followed by successful EOF. Missing, duplicated, malformed, reordered, forged or trailing frames prevent a result.
- The child proposes actions. The parent reuses `AgentHarness`, the existing gateway and `project_team_result`. It checks the saved request and live lease before launch, around event and browser processing and at receipt materialization. The child does not receive browser text, tools, target URLs or file handles to the host. It cannot nominate an artifact path or a verdict.
- Both harnesses use the real localhost shop, real sandboxed Chromium, a declared zero-cost fixture budget and the same public quantity assertion. They record the same three actions and synthetic 8/4 tokens, with zero model spend. Fresh browser contexts and verifier resets keep the runs independent. The tests independently validate each signature and gate both outcomes. The seeded run publishes the one Cart finding. The clean run publishes none. Both results carry scripted provenance. Session identity is a trusted, process-local diagnostic; usage and evidence remain in the existing result contract.
- Timeout and cancellation stop the experimental subprocess. The tests fork a descendant into a separate session and require parent reaping and pipe EOF before returning. Lease loss during an action suppresses its late observation. Explicitly retry-safe synthetic jobs can resume as a new fenced attempt, subject to the existing two-attempt cap. A worker with unconfirmed cleanup refuses in-process resume.

## Evidence limits and handoff

The local tests demonstrate specified event, lease and evidence boundaries, environment and host-file canaries, a denied localhost canary connection with zero hits, and teardown for the tested descendant shape. Hosted namespace skips do not establish those properties. This is a deterministic subprocess fixture and a comparison of harness plumbing. It provides no result about real-agent discovery, general CLI capability confinement, exhaustive process escape prevention, authenticated provider billing, or aggregate launch resource containment.

Elad can review the restricted named-browser controls and signed replay comparison in `tests/harnesses/test_executable_harness.py`. Waseem owns the prototype launcher, lifecycle, and synthetic usage. Future #55 tool/transport design, credentialed provider-only egress, broker security identity, aggregate tree quotas, authenticated receipts and approval of an exact live run are joint decisions. The prototype supplies no live enable switch.
