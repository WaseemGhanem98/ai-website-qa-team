# #5: Production agent harness

Read [README.md](README.md) first. It has the rules, the branch to start from and the open decisions.

## Goal (from the issue)

> Two finished harness types run the same task contract; vendor process IDs, costs and cancellation acknowledgements are recorded without host credentials.

The spec asked the instructor whether a sandboxed Codex CLI agent is an acceptable production harness. The default "Codex CLI, showing start, status, cancel and resume" stands, because no objection was recorded (`docs/INSTRUCTOR_APPROVAL.md`, question 2). That approval covers the choice of harness only. **The sandbox still needs an isolation review, and no paid run is approved.**

## What exists (at `389bff7`)

- **`src/harnesses/production.py`: `ProductionWorker`.** A provider-neutral V1 adapter over a `BackendSession` protocol. The backend gets a job ID, attempt, journey and deadline, and no URL, credentials, filesystem, browser or shell. A strict `Completion` carries a session ID, outcome, evidence token and usage. Evidence tokens resolve through a trusted attempt-bound callback. It is tested only with trusted test doubles. It registers no provider and runs no command.
- **`docs/PRODUCTION_HARNESS_PREP.md`.** Why Codex CLI's read-only sandbox isn't enough on its own, and the isolation direction: a fixture-only working directory, no host mounts or credential files, general tools disabled, and only gateway and provider channels allowed.
- **The isolation pieces from #42 and #44,** which a Codex runtime could reuse:
  - `src/control_plane/isolated_team.py`: `detector_sandbox_command()` (bwrap: user, PID, mount and network namespaces), plus a projected read-only runtime and an 8 MiB scratch;
  - `src/control_plane/mock_broker.py`: `MockAttemptBroker`, an attempt-bound capability over one Unix socket.

## Start here

**Read first:** `docs/PRODUCTION_HARNESS_PREP.md`, `docs/ISOLATED_MOCK_EXECUTION.md`, `src/harnesses/production.py`, `src/control_plane/isolated_team.py`, `src/control_plane/mock_broker.py`, `docs/FIRST_MODEL_LAUNCH_READINESS.md`.

**Interfaces you'll use:**

```python
# src/harnesses/production.py
ProductionRequest   # job ID, attempt, journey, deadline: what the backend may see
Completion(Strict)  # session ID, outcome, evidence token, usage
BackendSession(Protocol)   # what a Codex transport implements
ProductionWorker    # V1 Worker over a BackendSession; resolves evidence tokens via a trusted callback

# src/control_plane/isolated_team.py
detector_sandbox_command() -> list[str]   # bwrap argv: user/PID/mount/net namespaces
detector_python() -> str
detector_sandbox_available() -> bool      # tests skip when False
```

**Focused tests:**

```bash
uv run pytest -q tests/harnesses tests/control_plane/test_mock_broker.py tests/integration/test_isolated_mock_broker.py
```

**Pitfalls:**
- The bwrap sandbox needs Linux x86_64 and bubblewrap 0.8 or later. It binds `/usr/lib64`, which arm64 Ubuntu lacks, so it fails closed there (Elad's comment on #44, with a repro script). Ubuntu 22.04 CI ships bubblewrap 0.6.1 (unconfirmed whether that skips the isolation tests). Don't read a skipped isolation test as a pass.
- On macOS none of the namespace tests run. Use the Docker recipe in `HANDOFF_TO_WASEEM.md` section 5, with `--platform linux/amd64 --security-opt seccomp=unconfined --security-opt apparmor=unconfined --security-opt systempaths=unconfined`, and `apt-get install bubblewrap` as root.
- Codex's event stream can include command, file, search and MCP events. Treat any of them other than the gateway's own MCP tools as a policy violation, not as data.

## Round 2 (2026-11-25): continue on #55

Work on [#55](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/55), branch `milestone/05-production-design`, from `5457141`. The Round 1 tasks it finished are ticked below. Elad reviewed it at `5457141`. The review is a comment on the PR, and the confirmed findings are the tasks here. Use the gstack loop for each task (README, "Test-first with gstack"), and record in the dev log which skill ran.

- [ ] **Answer Elad's four design questions in `docs/PRODUCTION_HARNESS_ISOLATION.md`.** Docs only. This is the longest path to a second finished harness, so do it first.
  1. **Model access without the key.** The Codex CLI makes its own HTTPS calls. Name the local broker endpoint it uses as its provider base URL, and the exact CLI configuration that points it there. The broker holds the key, applies the budget hold and forwards. Say what happens if the CLI tries the real provider host directly: no route in the namespace, and the attempt counts as a violation.
  2. **The intended host.** The isolated launcher fails closed on arm64, and hosted CI skips the namespace tests. Name the machine for the real run (architecture, kernel, bubblewrap version), as `FIRST_MODEL_LAUNCH_READINESS.md` does for the mock run.
  3. **The CLI's own settings.** Which sandbox and approval-policy settings it starts with, and which built-in tools are off. Enforcement stays out of process. Pinning these too makes a misconfiguration show up as a refused event rather than a silent capability.
  4. **Violations.** A test-ready list of event types that stop the attempt (shell, file write, MCP, search and so on). Say how each is recorded: the final state, a specific error code, and whether it shows in the report.
- [ ] **Offline Codex transport with a fake binary.** Still blocked until Elad and Waseem agree the design (Round 1, task 2). The four answers above become its first tests.

## Round 1 tasks (written at `389bff7`)

- [x] **Isolation design note, before any code.** Drafted in #55 and under joint review. Elad's questions are in Round 2. Write `docs/PRODUCTION_HARNESS_ISOLATION.md`, proposing how Codex CLI runs inside the same bwrap sandbox. Cover:
  - which binary and config are mounted;
  - how its built-in shell, file and MCP tools are disabled or kept from reaching the host;
  - how the only browser is Elad's gateway, reached through the broker socket (an MCP server exposing `observe` and `activate`);
  - how provider traffic would leave, which is blocked today;
  - how a hard kill is confirmed.

  This is a joint security decision (README, decision 4), so open it as a PR for Elad's review. Don't implement past it.
- [ ] **Offline Codex transport with a fake binary.** Once the design is agreed, write a `BackendSession` that launches a **fake** `codex` executable: a test script emitting the documented JSONL event stream. Tests to write first:
  - the session ID and usage are recorded;
  - SIGTERM, then SIGKILL, is acknowledged, and the acknowledgement is stored;
  - a tool-call event for `shell` or a file write fails the attempt closed;
  - no host environment variable reaches the child.
- [ ] **Same task contract, two harnesses.** One parametrized test that runs the same `Job` (Cart, `cart.total_ignores_quantity`) through `TeamAgentWorker` (scripted model) and `ProductionWorker` (fake backend). Both must produce a finding the real verifier accepts. This is the acceptance criterion, offline.
- [ ] **Recording a real Codex run** stays blocked until the gates in `FIRST_MODEL_LAUNCH_READINESS.md` pass and both of you approve a provider, model and budget.

## Don't

- Don't run `codex` against this repository, the home directory or any credential. `PRODUCTION_HARNESS_PREP.md` explains why.
- Don't install or invoke a real Codex binary in tests. Unit tests have no network and no paid API.
- Don't give the harness a shell, filesystem or browser of its own.

## Done means

The design note has been reviewed by Elad. The fake-binary transport and the two-harness test pass with red and green runs logged. A mutation that lets a `shell` event through fails a test.
