# Offline scope deadline preflight

The host check runs a disposable deadline canary and the existing mock Cart acceptance suite. It creates no service files, credentials, provider routes, or production launch path. It runs only named local repository fixtures.

## Reproduce on the intended Ubuntu host

Use the locked Python 3.12 environment from a shell whose existing security context can start the detector namespace and sandboxed Chromium.

```bash
uv run --offline --no-sync python -m scripts.offline_scope_preflight
```

The script creates two transient systemd user scopes with no ambient credential environment in the scope workload. Both use a cgroup v2 envelope of 256 tasks, 2 GiB of accounted memory, and one CPU of quota. Each child checks its actual kernel limits before running. The systemd user manager enforces the deadlines from outside the scopes. Scope cleanup checks the cgroup and, for the deadline canary, compares process start times so PID reuse cannot be mistaken for a surviving descendant.

1. The deadline canary uses a four-second manager deadline and a two-second stop interval. Both the original process and a child in a new session ignore TERM. The check requires a SIGKILL exit and an empty cgroup with neither original process still runnable.
2. The offline acceptance suite runs in a separate scope with a 180-second manager deadline and the same resource and termination policy. It runs the grant and ledger tests, mock broker regressions, isolated Cart and Chromium canaries, and the mock wire smoke tests. The JUnit result must contain executed tests with zero failures, errors, or skips.

A caller missing the user systemd manager, the required kernel controls, or working security context gets a failing check. The script leaves Chromium's sandbox settings intact.

## Exact-host result

On Ubuntu 24.04.3 LTS with Linux 7.0.0-43, user systemd 255, and the existing `vscode (unconfined)` AppArmor label, the kernel reported `memory.max=2147483648`, `pids.max=256`, and `cpu.max=100000 100000`. The manager deadline killed the TERM-ignoring canary and its detached child. The separate scope passed all 44 tests on `fdae984` with no skips, including the eleven detector and browser namespace cases and the full mock Cart path. This branch starts from main and does not include the two receipt tests from [draft PR #77](https://github.com/WaseemGhanem98/ai-website-qa-team/pull/77).

The focused preflight regressions passed nine cases. The initial test-first run failed at import of the missing tool. Ruff lint and formatting, mypy, and the diff check passed. Gstack was unavailable locally. No configuration, provider account, or priced service was used.

The test validates whole-scope enforcement under the current workstation user's launch context. The separate broker principal, credential delivery, authenticated provider receipts, provider-only egress, and production launch authorizations remain outside this result. Keep live execution disabled.
