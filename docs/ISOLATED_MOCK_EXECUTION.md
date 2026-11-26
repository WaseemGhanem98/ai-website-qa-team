# Isolated Cart execution with a mocked provider

The Control Plane can run one pre-provisioned Cart job through the Linux isolation path described here. Registration is explicit in trusted code. The public API still starts its deterministic workers. The broker and OpenAI adapter require an in-memory HTTP mock; there is no runtime setting that enables a real provider.

## Boundaries

```mermaid
flowchart LR
    subgraph host["Trusted supervisor domain"]
      cp["Control Plane and ProcessWorker"]
      db["SQLite attempt lease and Cost Ledger"]
      broker["Per-attempt broker and in-memory HTTP mock"]
      gw["Browser Gateway and attempt-owned evidence"]
      verifier["Independent verifier, signed gate and report store"]
      private["Private oracle code, manifest, reset and signing key"]
      cp --> db
      cp --> broker
      broker --> db
      broker -->|"Named controls only"| gw
      gw -->|"Checked evidence and actions"| verifier
      private --> verifier
    end
    subgraph sandbox["Detector user, PID, mount and network namespaces"]
      agent["Team-built AgentHarness and private scratch"]
    end
    subgraph bnet["Chromium network namespace and native sandbox"]
      browser["Chromium"]
    end
    cp -->|"Launch a fresh detector"| agent
    agent <-->|"One mounted Unix socket and attempt capability"| broker
    gw <-->|"Playwright pipe"| browser
    gw -->|"Authorized routed requests"| shop["Approved localhost shop"]
    verifier -->|"Fresh replay and trusted reset"| shop
```

- The supervisor owns the scheduled job, durable lease, job/run ceilings, and final publication. The isolated Cart worker accepts only its provisioned job, the fixed origin, Cart, attempt one, and a maximum 60-second deadline. It uses the existing process-group cleanup and Control Plane terminal fencing. Resume is disabled for this worker.
- The detector gets a read-only projection of harness code and dependencies with an 8 MiB temporary filesystem. Its filesystem omits the checkout, host home, evaluation files, benchmark package, SQLite database, verifier code and signing material, and all artifact roots. Ambient environment is cleared. The detector has a private network namespace with no host-facing interface. The mounted Unix socket is its only host service.
- The broker authenticates job, run, attempt, a random per-attempt capability and a monotonically increasing sequence. An active owner and lease are checked against SQLite. The broker constructs messages and tools from the fixed Cart policy and its own browser observations. The worker cannot submit prompt history, provider parameters, arbitrary tools or arbitrary browser requests. A broker-selected public assertion currently supports Ceramic Mug. Credentials and provider error text stay out of replies and evidence.
- The browser Gateway owns the named controls and action log. Chromium retains its native sandbox and starts in a separate Linux network namespace with a restricted environment. Playwright fulfills approved requests through the host-side Gateway. The existing origin, path, redirect, service-worker, popup, download and WebRTC controls still apply. With this extra boundary, Chromium traffic that bypasses Playwright routing cannot reach the host-side deny proxy either.
- The broker uses the existing attempt-bound Cost Ledger transaction before each provider transport call. The transaction creates a durable uncertain hold, checks the job/run caps and records the attempt number. Successful known usage is settled. Timeout, malformed response and interrupted I/O leave a conservative hold until trusted reconciliation. Cancellation prevents subsequent requests and publication. A request authorized just before cancellation may already be in flight.
- The independent verifier and gate run in the trusted host domain, outside the detector. The Gateway's evidence and the verifier's output have separate roots, both absent from the detector filesystem. The detector cannot submit a result file, usage receipt, evidence path or verdict. The supervisor builds the candidate and accounting fields from authorized broker replies and trusted Gateway records, then uses the existing verifier and gate to reproduce the claimed assertion independently.

## Threat model and limits

Assume arbitrary code in the detector, untrusted provider responses, and untrusted page text. The tested boundary restricts the detector's privileges, host file view, network and service calls. It also keeps a synthetic ambient key out of Chromium's process and separates Chromium's network namespace from the supervisor. The browser engine, Playwright driver, supervisor, installed runtime, ledger, benchmark operator, and verifier are trusted components. A kernel or Chromium sandbox escape, compromised host operator, malicious mock transport implementation, and production-scale CPU, PID or connection exhaustion are outside the demonstrated guarantee. The broker and verifier are separate components within the trusted host domain. The ordinary verifier Gateway still uses the repository's existing browser containment unless an operator adds an independent isolation deployment. Public or multi-tenant launch, credential rotation and provider reconciliation are outside this milestone.

The developer host had Ubuntu 24.04.3, Linux 7.0.0-43-generic, bubblewrap 0.9.0, CPython 3.12.12 and Playwright 1.65.2 Chromium. Isolation requires working unprivileged user, PID, mount and network namespaces plus a compatible bubblewrap and Chromium sandbox. The worker fails on launch failure and has no unsandboxed mode. The capability-dependent tests report a skip on hosts missing basic prerequisites. A skipped test does not establish containment on that host.

## Reproduce offline

Use the repository's locked Python 3.12 environment and an already installed Playwright Chromium. The commands run against local Unix sockets, synthetic loopback shops and in-memory provider responses.

```bash
uv run --offline --no-sync python -c 'from src.control_plane.isolated_team import detector_sandbox_available; raise SystemExit(not detector_sandbox_available())'
uv run --offline --no-sync pytest -q -ra tests/control_plane/test_mock_broker.py tests/integration/test_isolated_mock_broker.py
uv run --offline --no-sync pytest -q tests/browser tests/security tests/control_plane/test_lifecycle.py
```

The successful smoke drives three named Cart controls and four mocked model turns. The independent replay verifier publishes the quantity assertion with expected total $24 and observed total $12. The broker locks an attempt-bound hold before each mock request and settles 24 synthetic input tokens plus 4 output tokens for 44 micro-USD. The test inspects host-side evidence for canary bytes. Separate isolation probes establish positive control for three real localhost listener counters, then assert zero hits from the detector. They also check hidden files, path traversal by symlink, verifier mutation, the Chromium process environment and network namespace, and detached-child cleanup.

## Before an authorized real-model run

1. Obtain Waseem's explicit approval for the provider, model snapshot, exact job, budget and run duration. Confirm the course scope and operator permissions. Obtain Elad's review of the shared Chromium launch, evidence provenance, verifier execution and report wording.
2. Review and implement an operator-only transition to a credential source that the detector, Chromium and verifier cannot inherit. Give the broker a fixed authenticated provider endpoint, narrowly scoped OS network egress and a reconciler for uncertain charges. The adapter currently rejects live transports.
3. Validate the exact deployment host and identities. Repeat the canary, lifecycle, credential and egress checks there. Establish hard resource ceilings and decide how to isolate the Playwright/verifier host runtime from the credential broker for the live service. Prove that credentials and privileged artifacts do not cross that boundary.
4. Freeze the configuration, data scope, rate card, public assertion policy, attempt limits and audit receipts. Preserve the no-unsafe-retry rule. Run only the separately approved smoke after the preceding gates are met.
