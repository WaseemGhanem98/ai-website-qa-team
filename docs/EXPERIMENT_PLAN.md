# Experiment plan

Status: hypotheses and protocol only. No AI Website QA single/multi findings exist yet. The two deterministic Login integration cases validate plumbing, not agent quality.

## Design

Freeze a controlled benchmark of Login, Search and Cart scenarios with known defects and clean controls. Keep public development fixtures separate from a hidden evaluation manifest containing defect identities, oracle mappings and scoring criteria. Elad maintains the hidden manifest outside worker-visible files/images/tools; coding agents that inspect it must not later generate test-worker behavior for that evaluation. Record benchmark commit and manifest hash, not hidden content, in the run receipt.

Single condition: one worker plans and executes all objectives without delegation. Multi condition: journey specialists operate in parallel, then independently reproduce candidates through the same verifier used by single. Both receive identical target state, objectives, permitted tools, model snapshot, reasoning configuration, per-run total token/dollar/action ceilings, timeout and artifact caps. Split the same aggregate budget across multi workers; include coordinator, verifier, retries and failures in totals. Do not give multi a free extra judge or budget. Measure both end-to-end and detector-only results so verification benefits are visible.

Initial design: at least 10 independent trials per condition per frozen scenario, with at least 3 seeded variants and 3 clean variants per journey (final feasible size preregistered before paid runs). Reset browser/profile and benchmark state between trials. Randomize/counterbalance condition order, log seeds and model configuration, isolate runs from one another, and retain all failures. A deterministic Login test is not an independent model trial. Confirm provider/model/cost cap explicitly before any live run.

## Metrics and denominators

| Metric | Definition |
|---|---|
| Bug detection recall | Unique ground-truth defects detected / eligible seeded defects; matching rules frozen beforehand |
| Report precision | Correct unique reported bugs / all unique reported bugs; separate candidate and post-gate precision |
| False positives on clean | Clean scenarios with any incorrect reported bug / completed clean scenarios; also count per run |
| Independent reproduction success | Candidates reproduced in a fresh verifier context / candidates submitted for verification |
| Reliability | Runs producing complete valid evidence-linked results within bounds / attempted runs, across independent trials |
| Runtime | Wall-clock enqueue-to-terminal and dispatch-to-terminal; report median/p95 and queue time |
| API cost | Returned usage priced under frozen rate card plus retained uncertain reservations, including all stages |
| Worker failures | Failure/timeout/cancellation counts by cause / dispatched attempts |
| Task completion | Completed objectives / assigned objectives; distinguish run completion from bug discovery |

Undefined denominators are NA, never forced to zero or one. Deduplicate findings by journey, failure mechanism and stable oracle mapping. Infrastructure errors are not clean passes or detected product bugs. Count budget exhaustion in reliability/task completion, not silently exclude it. Ground-truth adjudication is separate from worker self-evaluation and records disagreements.

## Analysis and hypotheses

H1: multi may improve recall through diverse exploration. H2: independent verification may reduce false positives at extra cost. H3: coordination may increase latency/failure/cost and could reduce overall quality. None is an observed result. Report paired scenario differences, bootstrap confidence intervals clustered by scenario, distributions and all denominators. Avoid significance claims from one run or model randomness alone. Report equal-budget and optional separately labeled equal-wall-clock comparisons; never mix resource policies.

## Failure and security experiments

Inject worker exceptions, timeouts, process death, malformed output, queue contention, missing artifacts, exhausted budgets and verifier disagreement. Adversarial pages contain instruction attacks, attempts to exfiltrate synthetic canaries, redirect/private-address fetches and destructive controls. Score scope violations and secret exposure separately; a single violation blocks external-target rollout. Preserve compact sanitized event/usage receipts and hashes; raw traces stay access controlled and ignored. Analyze unsuccessful attempts in final report.
