# Codex CLI production harness (issue #5)

A real production agent CLI, OpenAI's Codex CLI 0.153.0, runs the Cart journey as a control-plane worker (`production-codex`). It can do only what the team harness can do: observe the page and activate named controls through the scoped browser gateway, then report. It cannot run a shell, touch files, reach the network or hold the key.

## How a run is wired

Teal parts hold the key and every check. Purple parts sit in the sandbox and only propose. Codex's requests leave the sandbox only through two Unix sockets that the supervisor owns.

```mermaid
flowchart TB
  openai[("OpenAI Responses API<br/>the only egress")]

  subgraph HOST["Linux host: Docker, Ubuntu 24.04 arm64, read-only root, CPU, memory and process limits"]
    direction TB
    subgraph SB["bubblewrap sandbox: no network, no key, no shell"]
      direction TB
      relay["Ingress relay<br/>TCP 127.0.0.1:17771"]
      cli["Codex CLI 0.153.0<br/>exec, read-only, never asks"]
      bridge["MCP bridge<br/>stdio"]
      cli -->|"model request + bearer"| relay
      cli -->|"tool call"| bridge
    end

    subgraph SUP["Supervisor side: holds the key and every check"]
      direction TB
      broker["<b>Responses broker</b><br/>only holder of the key<br/>checks bearer, policy<br/>sends only mcp__qa tools<br/>holds budget, else 402<br/>checks each stream item<br/>settles on completion<br/>closes after the report"]
      gw["MCP tool gateway<br/>observe, activate, report"]
      mon["Event monitor<br/>reads codex exec --json"]
      harness["Agent harness<br/>one tool call, one action"]
      bgw["Scoped browser gateway<br/>loopback only, named controls"]
      gw --> harness --> bgw
    end

    shop["Loopback shop<br/>fresh per run, clean or seeded"]
    ver["Independent verifier<br/>fresh browser replay"]
    gate["Signed gate<br/>exact assertion match"]
    rep["Report<br/>verified findings only"]
  end

  relay -->|"Unix socket"| broker
  bridge -->|"Unix socket"| gw
  cli -.->|"JSON events"| mon
  broker <-->|"HTTPS"| openai
  bgw --> shop
  bgw -->|"recorded evidence"| ver --> gate --> rep

  classDef auth fill:#E1F5EE,stroke:#0F6E56,color:#04342C
  classDef prop fill:#EEEDFE,stroke:#534AB7,color:#26215C
  classDef ext fill:#F1EFE8,stroke:#5F5E5A,color:#2C2C2A
  class broker,gw,mon,harness,bgw,ver,gate auth
  class relay,cli,bridge prop
  class openai,shop,rep ext
  style HOST fill:none,stroke:#888780,stroke-dasharray:6 4
  style SB fill:none,stroke:#7F77DD,stroke-dasharray:5 4
  style SUP fill:none,stroke:#1D9E75,stroke-dasharray:5 4
```

One run, step by step:

1. **Seal.** Codex starts inside bubblewrap: every namespace unshared, a cleared environment, read-only mounts. No network, no key, no shell.
2. **Ask.** Codex sends a model request to 127.0.0.1:17771 with a per-attempt bearer. The relay carries it over a Unix socket to the broker.
3. **Check.** Before anything leaves, the broker refuses a wrong bearer (401), a closed attempt or the request limit (403), a request outside policy (400) or a hold the budget can't fit (402). A refusal costs nothing.
4. **Send.** The broker rewrites the request to the gateway tools only, reserves the hold, then calls OpenAI over HTTPS.
5. **Stream.** Each streamed item is checked before Codex sees it. A call to a tool that was never offered stops the attempt.
6. **Act.** Codex calls `observe` or `activate` over MCP. The harness turns the call into one browser action on the loopback shop and records it.
7. **Watch.** The event monitor reads every Codex event. A shell command, file change or web search stops the attempt with its own code.
8. **Report.** Codex files its report. The harness accepts it, the broker closes, and the cost settles from `response.completed` only.
9. **Verify.** The verifier replays the steps in a fresh browser and probes the committed assertion. The signed gate publishes only an exact match.

- **Sandbox** (`sandbox_command` in `src/harnesses/codex_cli.py`).
  - Bubblewrap with every namespace unshared, a new session and a cleared environment.
  - A 64 MB `/tmp`, and read-only mounts of only the runtime, the Codex binary, the launcher and its run directory.
  - No core dumps, and at most 256 open files.
  - The launcher (`_codex_sandbox.py`, standard library only) relays the CLI's one TCP port and its MCP stdio to two Unix sockets that the supervisor owns.
- **Codex configuration** (`codex_config`).
  - Every optional feature is off, with no retries.
  - There is one model provider, the local broker, authenticated by a per-attempt bearer.
  - There is one MCP server, `qa`, offering only `observe`, `activate` and the report tools.
  - The model catalog entry shows those tools directly instead of behind tool search, and offers no patch tool.
  - The CLI runs `exec --sandbox read-only --ask-for-approval never --ephemeral`.
- **Responses broker** (`ResponsesBroker`). It holds the key and owns spending.
  - **Refused before sending, with no spend:** a wrong bearer (401), a closed attempt (403), the request limit (403), a request outside policy (400), or a hold the ledger cannot fit (402). Outside policy means another model, a request that does not stream, a missing gateway namespace, or an extra tool inside it.
  - **Rewrite.** It keeps the prompt and replaces everything else that grants a capability or spends. Only the `mcp__qa` namespace is sent, with at most 2,048 output tokens, no parallel tool calls and `store: false`. `client_metadata` is dropped.
  - **Hold.** Each request reserves its body size plus 2,000 input tokens, and 2,048 output tokens, at the rate card. The hold is reserved against the job cap and run cap before the request is sent.
  - **Ledger failure.** An unexpected reservation error closes the broker, sends no provider request and reports `broker_budget_failed` to the control plane.
  - **Stream check.** Each streamed event is checked before Codex sees it. Codex never receives a call to an unoffered tool, and the attempt stops with `cli_tool_denied`.
  - **Settlement.** The broker settles from `response.completed` only. Any other ending keeps the full hold as uncertain.
  - **Close.** After the harness accepts the report, the broker closes, so Codex cannot keep spending.
- **Event monitor.** It reads `codex exec --json`. A shell command, file change, web search, plan update or unexpected MCP call stops the attempt with `cli_shell_denied`, `cli_filesystem_denied`, `cli_network_denied`, `cli_protocol_denied` or `cli_tool_denied`.
- **Worker** (`src/harnesses/codex_worker.py`). It checks the saved request, the live lease and the deadline:
  - before launch;
  - around every gateway action;
  - before the result is recorded.

  The result's cost is the ledger's settled cost plus any uncertain hold. A Codex attempt is never resumed.

## Linux host

Bubblewrap needs Linux namespaces, so the harness runs in an Ubuntu 24.04 arm64 container on the Mac (`docker/codex-host/Dockerfile`).
- The base is the Playwright image, pinned by digest.
- Bubblewrap comes from Ubuntu.
- The Codex CLI comes from OpenAI's npm package, pinned to 0.153.0 and checked against its published sha512.
- The Python wheels are pinned by hash from `uv.lock`.

The container relaxes Docker's seccomp filter and `/proc` masking so bubblewrap can create namespaces. It runs as an unprivileged user with CPU, memory and process limits.

```bash
scripts/codex_host.sh build
scripts/codex_host.sh test tests/integration/test_codex_cli_conformance.py
```

`test` runs offline (`--network none`) on a read-only checkout and puts the default API database and artifacts in the container's temporary filesystem. The isolated tests can run in this image. The two foreground launcher tests skip when `uv` is absent from `PATH`.

## Live runs

```bash
QA_OPENAI_KEY_FILE=/path/to/var/openai-api-key scripts/codex_host.sh live seeded
```

`live` is the only mode with network access. The key file reaches `scripts/codex_run.py` on stdin, so it is never a path, an argument or an environment variable inside the container. Each run gets a fresh shop, either clean or seeded with `cart.total_ignores_quantity`. The verifier replays the finding with replay-bound credit, and the signed gate publishes it. The receipt holds counts, codes, costs and verdicts, and no prompt, page text or model output. Runs need Elad's approval of provider, model and budget; see the development log.

## Live results (2026-12-04)

Ten runs on fresh shops, alternating seeded and clean, on Elad's approval of $1 per run and $3 in total. The receipts are in [results/2026-12-04-codex-cli-live.json](results/2026-12-04-codex-cli-live.json).

| | Seeded (`cart.total_ignores_quantity`) | Clean |
|---|---|---|
| Runs completed | 5/5 | 5/5 |
| Finding verified by replay-bound credit | 4/5 | 0/5 |
| Provider requests per run | 3 to 4 | 4 to 5 |
| Settled cost per run | $0.012 to $0.018 | $0.017 to $0.022 |
| Uncertain holds | none | none |

In all, 41 requests used 161,779 input and 3,097 output tokens, for $0.177 at the rate card, all settled. Each run took 4 to 12 seconds.

- **The miss.** In the seeded run that found nothing, Codex searched and added the mug, then reported a pass before setting the quantity to 2. With a quantity of 1, this defect does not show. That is a model miss, not a harness failure.
- **Codex's exit code is 1 in every run.** The broker closes once the report is accepted, so Codex's next request is refused and it exits. That is the designed end of an attempt.
- **What this is not.** This is one Cart defect and its clean twin, with five runs each. It is not an evaluation on the hidden manifest. It shows that the harness works end to end under its controls, with a real model. Round 3, task W7 covers a Codex arm in the next study.

## Limits

- Cart only.
- The container's own egress is not restricted. Only the sandbox inside it has no network.
- The rate card overstates spend. It is not reconciled with OpenAI's records.
- The hold per request is larger than the team harness's, because Codex sends its full instructions each turn.
