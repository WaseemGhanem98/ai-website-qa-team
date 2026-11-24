# Outside-user session

Issue #9's acceptance asks for "an outside-class user" to complete the controlled workflow, and the demo plan opens with one. This is the protocol for that session. No session has been run yet. Results go in the table at the end, including the tasks that failed.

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
2. Start the three services from [WEB_FRONTEND](WEB_FRONTEND.md#run-it) exactly as documented, with the seeded defect `cart.total_ignores_quantity`.
3. Create the participant's account, for example `uv run python -m frontend.web.users p1 --tenant outside`. It asks for a password of at least 12 characters. Use a throwaway one and give it to them on paper. Don't reuse a real password.
4. Open http://127.0.0.1:8003 on the login page and step away from the keyboard.

## Tasks

Read each task aloud as written. If they ask for help, say "What would you try?" Give a hint only if they're still stuck after two minutes, and record it.

| # | Task as read aloud | Done means |
|---|---|---|
| 1 | "Sign in with the account on the paper." | They reach the job list. |
| 2 | "Start a check of the shop's Cart." | A Cart job exists, and they confirmed the authorization statement themselves. |
| 3 | "Wait until it's finished. Tell me what it's doing while you wait." | They can say whether it is still being checked or finished. The detector finishes in about 2 seconds, and the independent check takes about 10 more. |
| 4 | "Did it find a problem? Tell me what it is, how serious it is, and why you believe it." | They describe the cart total ignoring the quantity, give its severity, and point to the replay steps or a screenshot. |
| 5 | "Show me the picture that proves it." | They point to the verifier's screenshot showing quantity 2 and a $12.00 total. |
| 6 | "Now check the shop's Search." | A Search job finishes with no verified findings. |
| 7 | "Which of its results were double-checked, and which weren't?" | They say the Cart problem was confirmed by a second, independent check, and that the detector's own results were not. |

## Not covered by this session

- **Cancelling a job.** In rehearsal, a Search job went from queued to completed in under a second, and the cancel button was gone before the page loaded. A person can't cancel on this benchmark, so cancelling is covered only by automated tests (`test_owner_can_cancel_a_pending_job`).
- **Escalation and approval.** These need #7's approval API.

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

## Recording results

For each task, record one of: done unaided, done with a hint (say what the hint was), or not done (say where they got stuck). Record the time from reading the task to done. Quote short answers to the questions, or paraphrase them.

Add a dev-log episode for each session. Label it as a real outside-user session, give the commit the operator ran, and fix nothing during the session. Product problems it finds go in as issues, each with a reproduction. A session is outside-user evidence only if the participant is not in the class and did not help build the project.

## Results

| Session | Date | Commit | Tasks done unaided | With a hint | Not done | Notes |
|---|---|---|---|---|---|---|
| none yet | | | | | | |
