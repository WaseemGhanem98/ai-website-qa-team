# Ledger spend against OpenAI's records (E5)

The budget ledgers price every request themselves. This page checks them against what OpenAI recorded, using two files Elad exported from the OpenAI dashboard on 2026-12-05. No admin key is involved, and the command makes no network call.

## Result

| UTC day | Recorded here | OpenAI's export | Verdict |
|---|---|---|---|
| 2026-12-04 | 50 requests, 172,886 input and 3,727 output tokens | 50 requests, 172,886 input and 3,727 output tokens | **Match**, exactly |
| 2026-12-03 | 17 requests, 21,400 input and 971 output tokens | Nothing | **Not in this export** |

- **Dec 4 is everything sent with the key that went in on 2026-12-04:** the smoke check (9 requests) and the ten Codex CLI runs (41 requests).
- **The ledger's price covers the bill.** The ledgers say $0.1915 for Dec 4. OpenAI billed $0.0612. The rate card charges $1.00 and $5.00 per million input and output tokens. The bill works out to $0.75 and $4.50, with cached input at $0.075, and 73% of the input was cached. So the ledger is an upper bound, about three times the bill on that day.
- **One uncertain hold** of $0.0422 on Dec 4 isn't a request. It's the call sent with the old key after OpenAI had revoked it, and it was refused.

## What this does not cover

**The $17.55 spent before the key changed is not reconciled.** Every live run up to 2026-12-04 13:37 used the September service-account key: the two studies ($6.26 and $11.26) and the first two demo checks ($0.026). The export has no usage at all on Dec 3, so that key belongs to an organization or project this export doesn't include. Reconciling it would need the same two exports from that account. Elad decided on 2026-12-05 to leave it unreconciled, so that $17.55 rests on the ledgers alone.

Two smaller limits:
- **Only one ledger file from Dec 3 still exists** (`var/ai-run/qa.sqlite3`, the demo stack). The studies' ledgers were not kept as files; their totals are in `MODEL_EVALUATION.md` and `MODEL_EVALUATION_WIDE.md`.
- **The Codex runs are read from their committed record** (`docs/results/2026-12-04-codex-cli-live.json`). Their ledger lived in the container's scratch space.

## How to run it

```bash
uv run python -m scripts.reconcile_openai_usage --usage var/openai-usage/completions_usage_2026-11-29_2026-12-05.csv --cost var/openai-usage/cost_2026-11-29_2026-12-05.csv --ledger var/ai-run/qa.sqlite3 --record docs/results/2026-12-04-codex-cli-live.json
```

- **The exports** come from the dashboard's usage page: the completions usage export and the cost export, grouped by day. Keep them under `var/`, which git ignores. They name the organization, project, user and key.
- **Verdicts,** one per UTC day and model:

  | Verdict | Meaning |
  |---|---|
  | `match` | Requests, input tokens and output tokens are equal. |
  | `mismatch` | Both sides have the day, and a count differs. |
  | `missing_from_export` | Recorded here, and the export covers the day but shows nothing. |
  | `unrecorded` | OpenAI shows usage that no ledger recorded. |
  | `outside_export` | Recorded here on a day the export doesn't cover. Not judged. |

- **Money** is checked one way: the ledger's price for the day must be at least the bill.
- **Exit code.** 0 only when every covered day matched and no bill was above the ledger. Today's run exits 1, because of Dec 3.

The report from this run is `docs/results/2026-12-05-openai-reconciliation.json`. It holds counts, dates and model names, and no account ids.
