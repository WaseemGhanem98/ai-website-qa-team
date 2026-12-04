# Codex CLI production harness (issue #5)

A real production agent CLI, OpenAI's Codex CLI 0.153.0, runs the Cart journey as a control-plane worker (`production-codex`). It can do only what the team harness can do: observe the page and activate named controls through the scoped browser gateway, then report. It cannot run a shell, touch files, reach the network or hold the key.

## How a run is wired

```mermaid
flowchart LR
  subgraph S[bubblewrap sandbox: no network, no key]
    C[Codex CLI 0.153.0] -->|HTTP to 127.0.0.1:17771| I[ingress relay]
    C -->|MCP over stdio| B[bridge]
  end
  I -->|Unix socket| R[Responses broker: holds key, ledger]
  B -->|Unix socket| G[MCP tool gateway]
  R -->|HTTPS| O[OpenAI Responses API]
  G --> H[AgentHarness] --> W[scoped browser gateway] --> Shop[loopback shop]
  H --> V[verifier and signed gate]
```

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

`test` runs offline (`--network none`) on a read-only checkout. In this container the repository's isolated tests run instead of skipping.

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
