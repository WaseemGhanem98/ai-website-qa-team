# Handoffs for Elad

**Deadline December 11, 2026.** These briefs start from the draft Round 2 candidate on `integration/round2-offline`, based on #44 at `389bff7d06c067575473934585d2f894bd1375ab`. The branches named in each brief are starting points for Elad or for read-only verification. Use a new review branch if you are working without permission to push to a named branch. Draft composition is a test and review surface. Every landing decision remains with the team.

| Order | Brief | First action | Owner or dependency |
|---|---|---|---|
| 1 | [Web and operator approvals](web-operator-approvals.md) | Add per-request identity binding tests on #57 and review how the client handles credentials | Elad frontend plus Waseem API, Joint Decision |
| 2 | [Verifier and attribution](verifier-attribution.md) | Review the signed assertion contract and keep old and new scoring separate | Elad verification, Joint Decision on policy |
| 3 | [Benchmark and scoring](benchmark-evaluation.md) | Swap #56's filename coupling for #50's typed verdict after agreement | Elad fixtures/scoring, Waseem runner, Joint Decision |
| 4 | [Browser and isolation](browser-isolation.md) | Check the proposed gateway contract and canary evidence on the presentation host | Elad browser, Waseem supervisor and broker, Joint Decision |
| 5 | [Outside-user validation](outside-user-validation.md) | Schedule and rehearse the consented loopback protocol | Elad and a consenting outside user |
| 6 | [Final demo and documentation](demo-documentation.md) | Pin the final offline rehearsal SHA and reconcile Elad's PRD rows | Elad UI and docs, joint presentation |

Use [the dependency map](DEPENDENCIES.md) for exact inputs, test obligations, and merge-order advice. [The candidate readiness report](INTEGRATION_READINESS.md) gives current evidence and release blockers. The original [Waseem handoffs](https://github.com/WaseemGhanem98/ai-website-qa-team/tree/8e4bb546b89d2417a677153bb8c7a645e8fa6297/docs/handoffs) remain the source for the Round 2 review context.

## Status vocabulary

- **Done and verified** means the stated scope has actual test or inspected source evidence.
- **Implemented but awaiting integration/review** means a source PR or draft composition has a change awaiting a person.
- **Confirmed missing or failing** means a known gap or failed test with the evidence and reproduction scope named.
- **Blocked by a joint decision** means both teammates must agree before the contract or release behavior changes.

## Work in each brief

Use the locked Python 3.12 environment. After preparing it with `uv sync --frozen --python 3.12` and the pinned Chromium on the authorized host, run module entry points with `uv run --offline --no-sync python -m …`. Before review, run `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, and `uv run mypy`. This pass found no installed gstack skills and used the manual equivalent. For any behavior fix, log red, green, deliberate security mutation, exact host/scope, and human review in `docs/AGENT_DEVELOPMENT_LOG.md`. A namespace skip never counts as a host pass.

Web page content, screenshots, agent output and raw claims are untrusted. Use loopback fixtures and synthetic credentials. Preserve the approved scope, strict legacy expected failure, signed gates, owner leases and durable spending holds. Keep tokens, private manifests, session logs and raw artifacts outside Git. No provider, external benchmark, public deployment, or automatic merge is authorized.

Give an agent one brief at a time. Have it read `AGENTS.md`, this README, the named brief and source files. Ask it to verify the pinned branch, write the first runnable regression before a behavior change, and stop at the explicit joint decision while documenting independent results.
