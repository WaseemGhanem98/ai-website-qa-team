# Waseem Ghanem’s reflection

## My contribution and decisions

After we switched to website QA, I took responsibility for how agent runs start, stop, and stay within budget. I worked with Codex on the queue, the agent harness, and the offline evaluation runner. I also worked on isolating agents and keeping API credentials out of their reach, so they could act only through the tools we allowed. Elad led the benchmark, browser gateway, verifier, and live studies. Later, I worked with Codex on the web redesign, where Elad’s review helped us keep screenshots readable on phones.

## What the evidence showed

In the live study, journey-level detection was 24/36 for one agent and 26/36 for three specialists. The specialists finished faster. With only three repetitions and credit given at the journey level, those numbers tell me little about whether the specialists found more of the specific bugs. The next two studies stopped early because too many model runs were unreliable.

## A failure and my response

When I ran the Cart check, I saw that the agent had observed incorrect totals and still reported a pass. That changed how I read a passing report. A single agent could see the evidence and miss what it meant. The verifier can reproduce a claim once an agent raises it. I wanted a second independent look at the journey in case the first agent missed something.

## Human corrections to agent-generated work

My biggest correction was to give Deep Scan agents the same journey. Swarm splits Login, Search, and Cart among specialists. Deep Scan gives each agent its own session and lets it decide what to test. My informal live smoke test was a quick check of that early version. Later, I asked for separate goals for functional, edge-case, and consistency testing. Codex implemented the roles and tested that sessions stayed separate, all agents shared one budget, and cancellation stopped the whole group. The verifier independently replays each claim before grouping duplicates.

## What I would change next

I would compare Solo and Deep Scan over repeated trials with the same scenarios and total budget. I would decide up front how to count failed runs and check whether each finding matches the actual defect.
