# Outside-user session

Issue #9's acceptance asks for "an outside-class user" to complete the controlled workflow, and the demo plan opens with one. This is the protocol for that session. One session has been run: P1 on 2026-11-30 (see Results). Its eligibility is not yet confirmed in the record. Results go in the table at the end, including the tasks that failed.

## What the participant is told

Before starting, the operator says:

- The website being tested is a practice shop running on this laptop. It is not a real store, and nothing they do reaches the internet.
- The "QA team" in this session is a fixed, scripted checker, not an AI model. No AI model runs today.
- We are testing the product, not them. They can stop at any time.
- We record only a participant number (P1, P2, ...), whether each task worked, how long it took, and what they say about it. We don't record their name, their screen or their voice.

Go ahead only if they agree.

## Operator setup

On the operator's laptop, before the participant arrives:

1. Rehearse with `uv run pytest -q tests/integration/test_documented_quickstart.py`. If it fails, record the failure and don't run the session.
2. Start from an empty `var/`, so the participant sees no earlier jobs. Move any existing `var/` aside; don't delete it.
3. Create the participant's account, for example `uv run --offline --no-sync python -m frontend.web.users p1 --tenant outside`. It asks for a password of at least 12 characters. Use a throwaway one and give it to them on paper. Don't reuse a real password.
4. Start the shop, API and web tier together with `./start.sh --seed-cart`, which seeds the defect `cart.total_ignores_quantity`. Wait for "Web application ready at http://127.0.0.1:8003". If the launcher can't be used, start the three services by hand as in [WEB_FRONTEND](WEB_FRONTEND.md#run-it), with the same seeded defect.
5. Open http://127.0.0.1:8003 on the login page and step away from the keyboard. After the session, press Ctrl-C in the launcher's terminal to stop all three services.

## Tasks

Read each task aloud as written. If they ask for help, say "What would you try?" Give a hint only if they're still stuck after two minutes, and record it.

| # | Task as read aloud | Done means |
|---|---|---|
| 1 | "Sign in with the account on the paper." | They reach the job list. |
| 2 | "Start a check of the shop's Cart." | A Cart job exists, and they confirmed the authorization statement themselves. |
| 3 | "Wait until it's finished. Tell me what it's doing while you wait." | They can say whether it is still being checked or finished. The detector finishes in about 2 seconds, and the independent check took 3 to 12 seconds more in rehearsals. |
| 4 | "Did it find a problem? Tell me what it is, how serious it is, and why you believe it." | They describe the cart total ignoring the quantity, give its severity, and point to the replay steps or a screenshot. |
| 5 | "Show me the picture that proves it." | They point to the verifier's screenshot showing quantity 2 and a $12.00 total. |
| 6 | "Now check the shop's Search." | A Search job finishes with no verified findings. |
| 7 | "Which of its results were double-checked, and which weren't?" | They say the Cart problem was confirmed by a second, independent check, and that the detector's own results were not. |

## Not covered by this session

- **Cancelling a job.** In rehearsal, a Search job went from queued to completed in under a second, and the cancel button was gone before the page loaded. On main at `81b280d`, the button shows for about a second after a job starts, and the page's 2-second refresh then removes it. A person can't cancel reliably on this benchmark, so cancelling is covered only by automated tests (`test_owner_can_cancel_a_pending_job`). Since #70, a cancel that arrives after the job finished returns to the job page with "This job had already finished, so there was nothing to cancel."
- **Escalation and approval.** The local operator API is opt-in. Web approvals are under separate review in #57 and outside this protocol.

## Questions afterwards

1. What was confusing?
2. Would you trust the problem it reported? Why or why not?
3. What would you need before using this on your own website?

## Rehearsal (2026-11-24, operator only)

The operator's agent ran tasks 1 to 7 in a browser on the loopback services, using a rehearsal account in an ignored local database. This is not outside-user evidence. It found:

- Tasks 1 to 6 work as written.
- The original cancel task could not be done (see above), so it was replaced.
- Task 7 risks confusion. Below the verified finding, the page repeats the detector's result under "Not independently verified", even when the verifier reproduced it. A clean Search job shows the same banner over "passed". A newcomer may read that as the tool being unsure. #46 proposes a fix. If the session runs without it, note whether the participant is confused.
- The detector's step list uses internal names such as `set_mug_quantity_two`, and its expected value reads "No generic QA check fails". The verified finding's own steps are in plain words.

## Rehearsal on the Round 2 candidate (2026-11-26, operator only)

The operator's agent reran the setup and tasks 1 to 7 on the Round 2 candidate at `f3529d48746fe964f8f181d5bf153df6b0053dbe`, with Python 3.12.12. It used the built-in browser on the loopback services, a rehearsal account in tenant `outside`, and an ignored local database. This is not outside-user evidence. Nobody else took part.

Setup:

- Step 1 passed: `uv run pytest -q tests/integration/test_documented_quickstart.py` reported 5 passed.
- Step 2: the three services started with the documented commands.
- Step 3: the agent created the account through `UserStore.add` directly, because `getpass` needs a terminal. The operator should use the documented command, which still asks for the password.
- The rehearsal used an empty job list. For a participant session, start the services from a fresh local checkout with fresh ignored databases and artifact directories. Keep any earlier rehearsal data together in its original checkout.

| # | Rehearsal result |
|---|---|
| 1 | Works. Signing in lands on "Jobs" with "No jobs yet. Start one." |
| 2 | Works. Without the authorization box ticked, the browser refuses to submit (the box is `required`). The rehearsal tool reported the box's accessible name as "yes". Correction, 2026-11-27: Chromium names it with the statement's text, because the box sits inside its label; the tool was reading the box's value. |
| 3 | Works, with a wording risk. The detector finished 1.9 s after the job was queued. The page then showed `COMPLETED` together with "Independent verification is running.", and refreshed itself every 2 s. The verified finding was on the page by the next check, about 12 s after the job started. The timeline lists only queued, dispatched and completed, so it doesn't show when verification finished. A participant who reads `COMPLETED` may answer "finished" while verification is still running. Note which word they rely on. |
| 4 | Works. The finding reads HIGH "Subtotal does not match line items", with Expected `Total: $24.00` and Observed `Total: $12.00`. Four replay steps follow in plain words. |
| 5 | Works, but "the verifier's screenshot" is ambiguous. Three screenshots sit under the finding: the detector's, the verifier's replay and the verifier's oracle failure. All three show quantity 2 and `Total: $12.00`. Only their alt text says which is which; no caption on the page does. A participant can find a screenshot that proves the defect, but can't tell from the page that it is the verifier's. Before the session, decide whether pointing to any of the three counts as done. Record the decision with the results. |
| 6 | Works. Search went from queued to completed in 1.0 s. The page shows "Verified findings (0)" and "No finding was independently reproduced". No cancel button appeared, which confirms the cancellation note above. |
| 7 | Works. #46's labels are in the candidate. The detector's result now sits under "Detector's raw output", which says "Kept for reference. Only the verified findings above were independently checked." The old "Not independently verified" banner was not shown on either job. One remaining risk: inside the verified finding, the detector's sentence is tagged `[untrusted detector claim]`. A participant may read "untrusted" as doubt about the verified finding. |

Still true from the first rehearsal: the detector's step list uses internal names such as `set_mug_quantity_two`, and its expected value reads "No generic QA check fails". The job list shows only job ids and states, not the journey, so the participant has to open each job to tell Cart from Search.

None of these were fixed. They are recorded here for the operator to watch for, and the session runs on the code as it is.

## Rehearsal on main (2026-11-27, operator only)

The operator's agent reran the setup and tasks 1 to 7 on main at `81b280d1b8e81441acca1ed61f8efd30652dbab1`, after #67's web changes. It used Python 3.12.12, the built-in browser, the loopback services and a rehearsal account in tenant `outside`. It started from empty ignored databases and artifact directories. This is not outside-user evidence. Nobody else took part.

Setup:

- Step 1 passed: the quickstart test reported 5 passed.
- Step 2: the three services started with the documented commands.
- Step 3: the documented `frontend.web.users` command worked, with the password piped in.

| # | Rehearsal result on main |
|---|---|
| 1 | Works. |
| 2 | Works. A Playwright check confirmed Chromium names the authorization box with the statement's text, so the "yes" reported on 2026-11-26 was the rehearsal tool reading the value, not a defect. |
| 3 | Works, and is clearer than on 2026-11-26. The page shows `PENDING` or `RUNNING` with a Cancel button for about a second. Then it shows `VERIFYING` with "Independent verification is running." until the verified report exists, and only then `COMPLETED`. The detector finished 1.4 s after the job was queued, and the verified finding was on the page within about 13 s. The timeline is now labeled "Detector timeline", so its "completed" entry no longer reads as the job's end. The job list shows `VERIFYING` too. |
| 4 | Works. The finding, severity, totals and plain replay steps are the same as before. |
| 5 | Works. Each screenshot now has a visible caption: "Detector screenshot" or "Verifier screenshot". One risk remains: each caption sits below its image, so "Detector screenshot" is printed directly above the first verifier image. A participant may read the caption as a heading for the image below it. The screenshots are full-page captures at full width, so the $12.00 total is small. |
| 6 | Works. Search completed in 0.7 to 1.3 s with "Verified findings (0)". The page loaded while the job was still running and briefly showed Cancel (see "Not covered" above). |
| 7 | Works. The labels are the same as in the 2026-11-26 rehearsal, including `[untrusted detector claim]` inside the verified finding. Each page now also says "Offline benchmark · scripted detector (no model calls)", which matches what the operator tells the participant. |

Still true: the detector's step list uses internal names such as `set_mug_quantity_two`, and the job list shows ids and states without the journey. The 2026-11-26 risks for tasks 3 and 5 are resolved by #67; the caption placement and the brief Cancel button are new to this version.

## Rehearsal after the web fixes (2026-11-27, operator only)

The operator's agent reran the setup and tasks 1 to 7 on main at `87ab103cf5601e5199d65de568d2e533cfd6f3e6`, after #70's web fixes. It used Python 3.12.12, the built-in browser, the loopback services and a rehearsal account in tenant `outside`. It started from empty ignored databases and artifact directories. This is not outside-user evidence. Nobody else took part.

Setup:

- Step 1 passed: the quickstart test reported 5 passed.
- Step 2: the three services started with the documented commands.
- Step 3: the documented `frontend.web.users` command added `p1` to `outside`, with the password piped in.

| # | Rehearsal result after #70 |
|---|---|
| 1 | Works. Signing in lands on "Jobs" with "No jobs yet. Start one." |
| 2 | Works. Without the authorization box ticked, the browser refuses to submit. |
| 3 | Works. The detector finished 2.0 s after the job was queued, and the verified report existed 5.0 s after it was queued, faster than the 12 to 13 s seen before. The agent's first look came after the report, so it saw `COMPLETED` but not the `VERIFYING` window in between; automated tests cover that state. At human speed the page should show `VERIFYING` for one or two 2-second refreshes. |
| 4 | Works. The finding, severity, totals and plain replay steps are the same as before. The detector's sentence now reads "Detector's note (not independently checked): Line items add up to 24.00 but the subtotal shows 12.00." in place of `[untrusted detector claim]`. |
| 5 | Works. Each caption now sits above its screenshot: "Detector screenshot", then "Verifier screenshot" twice. Each image links to its full-size file. The full-size first verifier screenshot shows quantity 2 and `Total: $12.00` legibly. |
| 6 | Works. Search completed 1.2 s after it was queued, with "Verified findings (0)" and "No finding was independently reproduced". A cancel posted after it finished returned to the job page with the already-finished notice. |
| 7 | Works. The verified finding comes first. The detector's own result is folded under "Detector's raw output: bug_candidate" (or "passed" for Search), which opens to "Kept for reference. Only the verified findings above were independently checked." The detector timeline is folded too. |

The job list now shows Journey, Started (UTC) and Verified findings: Search, 20:57:38 UTC, 0; Cart, 20:56:38 UTC, 1. So the participant no longer needs to open each job to tell Cart from Search.

Still true: inside "Detector's raw output", the detector's steps use internal names such as `set_mug_quantity_two`, and its expected value reads "No generic QA check fails". That section is now folded and labeled as kept for reference.

## Rehearsal after the redesign (2026-11-27, operator only)

The operator's agent reran the setup and tasks 1 to 7 on main at `167bb95bf52964fde770e3036de73f0a0642badf`, after the page redesign (#72) and its queued-wording fix (#73). It used Python 3.12.12 and the loopback services, with empty ignored databases and artifact directories. This time it drove Chromium with a Playwright script that clicks as a participant would and records what each page shows every 0.2 s, rather than the built-in browser. This is not outside-user evidence. Nobody else took part.

Setup:

- Step 1 passed: the quickstart test reported 5 passed.
- Step 2: the three services started with the documented commands.
- Step 3: the documented `frontend.web.users` command added `p1` to `outside`, with the password piped in.

| # | Rehearsal result after the redesign |
|---|---|
| 1 | Works. Signing in lands on "Jobs", which says "No checks yet." and offers "Start your first check". |
| 2 | Works. The journeys are three choices, each with one line on what it does, and none is chosen in advance. Without the authorization box ticked, the browser stays on the form. |
| 3 | Works, and each stage was seen. A summary sentence and a four-stage strip (Queued, Detector exploring, Independent check, Done) sit above everything else. On the page: queued at 0.1 s, "The Cart check is queued and starts in a moment."; `VERIFYING` with "Independent verification is running" at 2.2 s; `COMPLETED` with the finding at 6.3 s. From the job trace and report table: the detector completed 1.3 s after the job was queued, and the verified report was stored 4.4 s after it was queued. |
| 4 | Works. The summary reads "1 confirmed problem: Subtotal does not match line items." Tiles show 1 verified finding, worst severity HIGH, 1 detector claim and a 1.3 s detector run time. The finding card shows a HIGH badge, then Expected `Total: $24.00` and Observed `Total: $12.00` side by side, then the four steps the verifier replayed. |
| 5 | Works. The first screenshot is captioned "Verifier screenshot". It is shown at full size from its top left, where quantity 2 and `Total: $12.00` are legible, with a note saying it is cropped. It opens the whole image. A second verifier screenshot and the detector's follow as small thumbnails. |
| 6 | Works. Search completed 0.6 s after it was queued, and its report followed within 0.02 s. The summary reads "No confirmed problems. The detector reported nothing to check.", with "Verified findings (0)" below. |
| 7 | Works. Each finding card is labeled "Verified finding 1", and the detector's sentence sits at the end of the card as "Detector's note (not independently checked)". The detector's own output stays folded under "Detector's raw output". |

The job list shows Search and Cart with their start times, green `COMPLETED` badges and verified-finding counts of 0 and 1.

Found and fixed before this run: on `3e8e723` (#72 alone), a queued job's summary said "The detector is exploring" while the strip said "Queued". #73 fixed it, and this rehearsal saw the queued sentence on both jobs.

Still true: inside the folded "Detector's raw output", the detector's steps use internal names such as `set_mug_quantity_two`.

## Rehearsal after the stuck-verification fix (2026-11-27, operator only)

The operator's agent reran the setup and tasks 1 to 7 on main at `39d6f6e`, after #75. That change makes a job whose verification never finishes show `UNVERIFIED` after two minutes, instead of `VERIFYING` forever. The run used Python 3.12.12 and the loopback services, with empty ignored databases, and the same Playwright script as the previous rehearsal. This is not outside-user evidence. Nobody else took part.

- Step 1 passed: the quickstart test reported 5 passed.
- Steps 2 and 3: the three services started with the documented commands, and `p1` was added to `outside`.
- Tasks 1 to 7 matched the rehearsal after the redesign, word for word, apart from the timings.
  - Cart: queued at 0.1 s on the page, `VERIFYING` at 2.2 s, `COMPLETED` with the finding at 6.4 s. From the trace and the report table, the detector completed 1.3 s after the job was queued, and the report was stored at 4.3 s.
  - Search completed 0.6 s after it was queued, and its report followed 0.15 s later.
- The verifier answered within seconds, as before, so the rehearsal never reached the two-minute limit and did not see `UNVERIFIED`. Automated tests cover that state.

## Rehearsal after the readable detector steps (2026-11-27, operator only)

The operator's agent reran the setup and tasks 1 to 7 on main at `32c88ed`, after #80. That change writes the detector's steps out as plain actions. The run used Python 3.12.12 and the loopback services, with empty ignored databases, and the same Playwright script as before. This is not outside-user evidence. Nobody else took part.

- Step 1 passed: the quickstart test reported 5 passed.
- Steps 2 and 3: the three services started with the documented commands, and `p1` was added to `outside`.
- Tasks 1 to 7 matched the rehearsal after the redesign, word for word, apart from the timings.
  - Cart: queued at 0.1 s on the page, `VERIFYING` at 2.2 s, `COMPLETED` with the finding at 6.3 s. From the trace and the report table, the detector completed 1.4 s after the job was queued, and the report was stored at 4.5 s.
  - Search completed 0.7 s after it was queued, and its report followed 0.09 s later.
- Fixed: "Detector's raw output" on the Cart job now lists 15 plain steps, such as `Fill "Quantity for Ceramic Mug" with "2"` and `Click button "Update Ceramic Mug"`. No internal control names such as `set_mug_quantity_two` remain.
- The verifier was healthy, so the two-minute `UNVERIFIED` state from #75 was not reached. Automated tests cover it.

## Rehearsal with the one-command launcher (2026-11-29, operator only)

The operator's agent reran the setup and tasks 1 to 7 on main at `32f9d23`, after #79 added `./start.sh`. It followed the new setup steps above: the quickstart test, an empty `var/`, the `p1` account, then `./start.sh --seed-cart`. It drove Chromium with the same Playwright script as before. This is not outside-user evidence. Nobody else took part.

- Step 1 passed: the quickstart test reported 5 passed.
- Step 4: the launcher printed "Web application ready at http://127.0.0.1:8003" after its health checks.
- Tasks 1 to 7 matched the earlier rehearsals, word for word, apart from the timings.
  - Cart: queued at 0.1 s on the page, `VERIFYING` at 2.1 s, `COMPLETED` with the finding at 6.2 s. From the trace and the report table, the detector completed 1.4 s after the job was queued, and the report was stored at 4.5 s.
  - Search completed 0.7 s after it was queued, and its report followed 0.03 s later.
- "Detector's raw output" on the Cart job listed 15 plain steps.
- An interrupt to the launcher, as Ctrl-C sends, printed "Stopped local QA services." All four ports (8000 to 8003) stopped answering, and no launcher process was left.

## Re-pin after #77 and #78 (2026-11-29, operator only)

Main at `876ccb7` adds #77 (receipt replay check) and #78 (mock provider request identity). Neither changes the web tier or the setup. The agent ran tasks 1 to 7 with `./start.sh --seed-cart` on a local merge of the same two PRs. Its tree differs from `876ccb7` only in `docs/AGENT_DEVELOPMENT_LOG.md`.

- The quickstart test passed.
- Tasks 1 to 7 matched the earlier rehearsals. Cart reached `VERIFYING` at 2.1 s and `COMPLETED` with the finding at 6.3 s. Search completed at 2.1 s on the page. The raw output listed 15 plain steps.
- Ctrl-C stopped all services.

This is not outside-user evidence. Nobody else took part.

## Recording results

For each task, record one of: done unaided, done with a hint (say what the hint was), or not done (say where they got stuck). Record the time from reading the task to done. Quote short answers to the questions, or paraphrase them.

Add a dev-log episode for each session. Label it as a real outside-user session, give the commit the operator ran, and fix nothing during the session. Product problems it finds go in as issues, each with a reproduction. A session is outside-user evidence only if the participant is not in the class and did not help build the project.

## Results

| Session | Date | Commit | Tasks done unaided | With a hint | Not done | Notes |
|---|---|---|---|---|---|---|
| P1 | 2026-11-30 | `5057cbd` | 7 of 7 | 0 | 0 | Consent given. Eligibility (not in the class, didn't help build) not yet confirmed in the record. Task times, the task 5 rule, and the Q2 and Q3 answers were not recorded. Q1, in the operator's paraphrase: the purpose of the whole app was unclear, including what is checked and what the sources are. P1 also found the UI boring. Opened [#98](https://github.com/WaseemGhanem98/ai-website-qa-team/issues/98). |

## Blank session record

Copy this block into the dev-log episode for each session and fill it in during the session. Leave a field empty rather than guess. The commit is main after #77 and #78, as rehearsed on 2026-11-29. If the session runs on a different commit, rerun setup step 1 on that commit first and write the new SHA here.

```text
Record type:        real outside-user session (not a rehearsal)
Participant:        P_
Eligible:           not in the class, did not help build the project (yes / no)
Consent given:      yes / no (if no, stop here)
Date:
Operator:
Commit run:         876ccb77358d5e6a57031adebd97a5fce6ba220f
Quickstart check:   uv run pytest -q tests/integration/test_documented_quickstart.py -> (result)
Task 5 rule:        any of the three screenshots counts / only one captioned "Verifier screenshot" counts

Task | Outcome (unaided / hint / not done) | Time | Hint given, or where they got stuck
1    |                                     |      |
2    |                                     |      |
3    |                                     |      | Did they read the summary sentence or the progress strip? Did they try Cancel?
4    |                                     |      | Did they answer from the summary sentence or from the finding card?
5    |                                     |      | Which screenshot did they point to? Did they open it full size?
6    |                                     |      |
7    |                                     |      | Did they open "Detector's raw output"? Did the detector's note confuse them?

Q1 What was confusing?
Q2 Would you trust the problem it reported? Why or why not?
Q3 What would you need before using this on your own website?

Issues opened (each with a reproduction):
```
