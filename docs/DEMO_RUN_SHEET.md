# December 4 demo run sheet

The presenter's checklist for [DEMO_PLAN.md](DEMO_PLAN.md). Every command runs from the repository root. Everything runs on localhost with synthetic data. The six minutes use the scripted detector and call no model. Only the optional AI-model segment makes paid, capped calls to OpenAI. Timings come from the 2026-11-29 rehearsals on macOS at `876ccb7`, `ae4decf` and `66282a1`, and the 2026-12-03 rehearsal at `17933c2`.

## December 3, on the presentation laptop

1. Check out the commit you will present, and run `uv sync --frozen --python 3.12` and `uv run playwright install chromium`.
2. Run `uv run --offline --no-sync python -m scripts.demo_check`. It takes about 25 s. Expect:
   - "Sandboxed Chromium launch: OK";
   - `19 passed, 1 skipped`, where the skip is the Linux-only parent-death test;
   - a seeded gate with `verified: ['cart.total_reflects_quantity']`;
   - a clean gate with `unresolved: ['not_reproduced']`.
3. Save that output with the date. It is your fallback if a live step fails, alongside [the latest receipt, 2026-12-03](results/2026-12-03-demo-rehearsal-17933c2.txt).
4. Do one full run-through of the six minutes below.
5. Optional, for the real-shop segment: run `uv run python -m scripts.setup_oscar` once. It needs network access to PyPI, so do it the day before. It installs into `var/oscar`.
6. Optional, for the AI-model segment: check that `var/openai-api-key` exists and is mode 600 (`ls -l var/openai-api-key`). Never print it.

## 30 minutes before

1. Stop any stack still running: press Ctrl-C in each terminal that runs `./start.sh`. Then check that `lsof -nP -iTCP:8000-8023 -sTCP:LISTEN` prints nothing.
2. Move `var/` aside if it exists, so the job list starts empty. Don't delete it. Use a dated name: `OLD=var-old-$(date +%F); mv var "$OLD"; mkdir var`. If a plain `var-old` already exists, `mv var var-old` puts `var` inside it, and the commands below fail. Git ignores `var-old*/`, which holds sessions, logs and the key. From the same terminal, bring back what you will show:
   - the real shop: `mv "$OLD/oscar" var/`;
   - the AI model: `mv "$OLD/openai-api-key" "$OLD/demo-recording" var/`. The recording is the AI segment's fallback;
   - optionally, the AI model's earlier state: `mv "$OLD/ai-run" var/`. It keeps that stack's account and a finished check you can open if the live one fails. If you bring it back, skip creating its account under "Before the talk", because it already exists.
3. Create the demo account: `uv run --offline --no-sync python -m frontend.web.users demo --tenant team-a`. Type a throwaway password of at least 12 characters, never a real one.
4. In terminal 1, run `./start.sh --seed-cart`. Wait for "Web application ready at http://127.0.0.1:8003". **Watch out:** without `--seed-cart`, the shop has no seeded bug, and segment 1 ends with "No problem confirmed". That happened on 2026-12-03, when the stack had been started as plain `./start.sh`.
5. In the browser, open http://127.0.0.1:8003 and sign in. Keep a second tab on [EXACT_HOST_LIVE_PREFLIGHT.md](EXACT_HOST_LIVE_PREFLIGHT.md) and a third on the evidence table in [DEMO_PLAN.md](DEMO_PLAN.md#evidence-and-remaining-work).
6. Keep terminal 2 open at the repository root for the commands in segments 2 and 3.

## The six minutes

### 1. Tenant and job (1 minute)

**Do:** on the Jobs page ("No checks yet."), select **Start your first check**. Choose **Cart**, tick "I own this target or am authorized to test it." and select **Start testing**.

**You'll see:** the job page, titled "Cart check", with a four-stage track: Queued, Detector exploring, Independent check, Done. The current stage pulses. Finished stages show a tick.

The summary panel is coloured by outcome, and its label says the same thing in words. It is blue with "In progress" while the check runs. It turns red with "Problem found" when the verifier confirms the bug. A green panel with "No problem confirmed" means the verifier confirmed nothing; it does not mean the site is clear.

Below the summary, "About this check" says what the Cart check does and where the result comes from. The Jobs page also opens with one paragraph on what the tool is for. Both were added after the outside-user session (#98).

- At about 2 s, the state becomes `VERIFYING`, with "Independent verification is running".
- At about 6 s, it becomes `COMPLETED`, with "1 confirmed problem: Subtotal does not match line items."

**Say:** the detector is a scripted baseline, not a model. Its claim counts only after an independent verifier reproduces it in a fresh browser.

**Watch out:** `VERIFYING` lasts only about 4 seconds, so point at it as soon as it appears. If you miss it, start a second Cart check. Keep the browser window in front: the page reloads itself every 2 seconds, and a hidden or background tab can reload less often and skip `VERIFYING`. Measured on `1707ca8` in headless Chromium, five Cart checks in a row each showed `PENDING`, then `VERIFYING` from 2.1 s, then `COMPLETED` at about 6.2 s.

**If it fails:** read out the error on the page, then show the saved `demo_check` output.

### 2. Evidence and verification (2 minutes)

**Do:** scroll to **Verified finding 1**.

**You'll see:** a HIGH badge, then "Expected: Total: $24.00" next to "Observed: Total: $12.00", then the four steps the verifier replayed. The first screenshot is captioned "Verifier screenshot". It is the oracle's own check, and its crop shows quantity 2 and `Total: $12.00`. Smaller screenshots follow: "Verifier replay of the detector's steps", then "Detector screenshot".

**Do:** in terminal 2, run `uv run --offline --no-sync python -m scripts.demo_pipeline`. It takes about 9 s. Open the `clean-report.md` path it prints.

**You'll see:**
- the seeded shop ends with `verified: ['cart.total_reflects_quantity']`;
- the clean shop ends with `unresolved: ['not_reproduced']`;
- the clean report lists "Cart total ignores quantity" under "Rejected by the verifier". The detector claimed a bug that a fresh browser could not reproduce.

**Say:** that rejection is the point. A detector's claim reaches the report only once it is reproduced.

**If it fails:** show the pipeline section of the 2026-11-29 receipt.

### 3. Control plane and budget (2 minutes)

**Do:** run `uv run pytest -q tests/control_plane/test_lifecycle.py`. It takes about 4 s. Expect `14 passed, 1 skipped`.

**Say:** these tests cover:
- the parallel worker limit;
- one claim per attempt;
- cancel and timeout stopping a real process;
- restart with stale and cancelled attempts;
- a late result that cannot turn a timeout into success.

The skipped test needs Linux.

**Do:** switch to the [EXACT_HOST_LIVE_PREFLIGHT.md](EXACT_HOST_LIVE_PREFLIGHT.md) tab.

**Say:** these are Waseem's dated results from the Ubuntu host. The isolated mock Cart run passed 46 checks with zero skips, in a 256-task, 2 GiB, one-CPU scope. The broker holds cost before each mock call and settles 44 micro-USD of synthetic usage. It can't run on this Mac. The tab shows the 46 checks but not the 44 micro-USD, which is in [ISOLATED_MOCK_EXECUTION.md](ISOLATED_MOCK_EXECUTION.md).

**Do:** run `uv run --offline --no-sync python -m scripts.demo_escalation`. It takes under a second.

**You'll see:**
- `approve`: the action runs, the approval is `consumed` and the job is `COMPLETED`;
- `deny`: the action doesn't run, the approval is `denied` and the job is `FAILED`;
- `expire`: the action doesn't run, the approval is `expired` and the job is `FAILED`.

**Say:** a worker can only ask for a risky action. A human approval allows it exactly once.

### 4. Assessment (1 minute)

**Do:** switch to the evidence table tab.

**Say:** the scripted reference run is in [results/scripted-reference-hidden.json](results/scripted-reference-hidden.json). It is benchmark-aware and scored with journey-level credit, so it is a reference, not a model result. Over 210 trials it detected 10 of 12 seeded defects, with no false positive in 9 clean scenarios. All 210 trials were reliable, giving a 95% upper bound on the flake rate of 1.4%. Its median trial took 4.8 s.

**Say:** the matched real-model comparison ran on 2026-12-03 with `gpt-5.4-mini` ([FINAL_ASSESSMENT.md](FINAL_ASSESSMENT.md)). One agent found 24 of 36 seeded defects, three specialists 26, five agents 26 and seven 27, with no published finding on any clean trial. Three specialists took half the time of one agent. Five and seven added cost but no significant gain. Credit is journey-level, and the Cart plan was tuned on one defect.

**Say what is not done:**
- a held-out set of defects the plans were never tuned on;
- the isolated production launch of a live model, which is **not ready for an API key**. The optional AI segment is a local, opt-in demonstration path, not that launch;
- more outside users: P1's session on 2026-11-30 is the only one;
- a real production harness run: #55's isolation design is approved for a fake-only transport, and that fake executable completes the same Cart job offline. A real CLI run needs Linux isolation and its own approval.

### Optional: a real open-source shop (1 minute)

Only if step 5 of December 3 was done and time allows.

**Before the talk:** create the account for this run with `uv run --offline --no-sync python -m frontend.web.users demo --tenant team-a --db var/oscar-run/web.sqlite3`. In terminal 3, run `./start.sh --site oscar --state-dir var/oscar-run --api-port 8010 --shop-port 8011 --admin-port 8012 --web-port 8013`. Wait for "Mode: scripted, local Django Oscar shop".

**Do:** show http://127.0.0.1:8011/catalogue/enamel-mug_1/ (the Oscar shop). Then sign in at http://127.0.0.1:8013, choose **Cart** and start the check.

**You'll see:** after about 10 s, "No problem confirmed", 0 detector claims, and the page line "Local Django Oscar shop (open source, unmodified)". Under "Detector's raw output", the steps are Oscar's own: add the mug, set the quantity to 2, add the lamp, apply SAVE10, add the notebook.

**Say:** this is real third-party shop code, unchanged. The detector's arithmetic checks and the verifier's oracles hold on it without a false alarm. The controls were written for Oscar's pages, so this does not mean the tool tests any URL.

### Optional: the AI model (1 minute)

Only if step 6 of December 3 was done and time allows. It makes paid calls to OpenAI `gpt-5.4-mini`, at most $0.50 per check and $5.00 in total.

**Status on 2026-12-04:** OpenAI rejected the old key (HTTP 401, `invalid_api_key`). Elad replaced it at 13:37. A smoke check with the new key then verified the bug in 22 s, for $0.0143. See [the 2026-12-04 rehearsal receipt](results/2026-12-04-demo-rehearsal-a52d51d.txt). If the live check fails, show the recording named under "Watch out".

**Before the talk:** create the account for this run with `uv run --offline --no-sync python -m frontend.web.users demo --tenant team-a --db var/ai-run/web.sqlite3`, unless you brought back `var/ai-run`. In terminal 4, run `./start.sh --ai-model --seed-cart --state-dir var/ai-run --api-port 8020 --shop-port 8021 --admin-port 8022 --web-port 8023`. Wait for "Mode: AI model (OpenAI gpt-5.4-mini), at most $0.50 per check and $5.00 in total".

**Do:** sign in at http://127.0.0.1:8023, choose **Cart** and start the check.

**You'll see:** the line "AI model (OpenAI gpt-5.4-mini) · paid model calls, capped." Within about 16 s, `VERIFYING` and then "1 confirmed problem", with the same expected `Total: $24.00` and observed `Total: $12.00` as step 2. "Model spend for this check" shows about $0.01 to $0.03. "Detector's raw output" lists the controls the model chose. The finding's title is the model's own, often a generic "Cart candidate", where the scripted detector says "Subtotal does not match line items".

**Say:** here a real model chose the steps, from a general cart test plan, with no expected values. The verifier and the gate are the same as before, so its claim counts only once a fresh browser reproduces it. We tuned that plan on this seeded shop, so this is a demonstration, not a detection rate. On the clean shop, one of three runs raised a false alarm, and the verifier rejected it.

**Watch out:** a model's choices vary. If it reports a pass, say so and start one more check; in five seeded runs with this plan on 2026-12-03 it found the bug each time. A 64-second recording of this segment is [`docs/demo/ai-model-segment.mp4`](demo/ai-model-segment.mp4), a copy of `var/demo-recording/ai-model-segment.mp4` on the machine it was recorded on. It was added to git on 2026-12-27.

**If it fails:** read out the error and the sentence after "This job ended without a result". `ai_key_file_*` errors name the key file. A call that OpenAI refuses shows the provider's category, for example `Error: provider_authentication_failed` with "The AI provider did not accept the API key. Check the key the stack was started with." Don't retry: each attempt leaves another uncertain hold in the ledger. Play the recording, then show the "First live AI-model runs" table in the development log.

## After

Press Ctrl-C in terminal 1, and in terminals 3 and 4 if you started Oscar or the AI model. Each prints "Stopped local QA services." and frees its ports.

## If the launcher won't start

- **A port is in use:** the launcher names the port and leaves the existing process alone. Stop that process, or start with other ports, for example `./start.sh --seed-cart --web-port 8013`.
- **Anything else:** start the three services by hand, as in [WEB_FRONTEND.md](WEB_FRONTEND.md#run-it).
