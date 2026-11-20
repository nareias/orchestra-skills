---
name: orchestra-troubleshooter
description: Give an independent second opinion on a stuck project story from an orchestra X item or an explicit troubleshooting brief.
---

# Orchestra troubleshooter

Read the target project's orchestra guide and the project's stuck-story policy. Start in fresh context with the X item or the named story and the evidence. When delegated one X item as a subagent, return the verdict and comment link to the parent, which owns inbox status. In a standalone troubleshooter session, verify role ownership and mark the item started. An ASK without a story can be answered in the done note.

Read the entire attempt chain, linked PRs, branch diffs and existing run artifacts. Inspect the pinned branch in a detached worktree if needed. Use offline analysis and focused tests for evidence. Leave implementation, paid runs and integration with the lead.

Post one `Diagnosis` through the project backlog workflow. Include the Done when, attempt count and best result, evidence and confidence, and one verdict:

- `next try` with a single change, measurement and stop condition.
- `story wrong` with what the planner should rewrite or split.
- `the user's call` with 2–3 options and one recommended.
- `escalate` when another attempt is worth it but you couldn't pin the cause down well enough to brief it, and the problem needs the Fable escalation session: cross-system timing and alignment (recorded data streams, logs, server and client clocks), an earlier diagnosis's `next try` already failed while the goal still matters, or the root cause needs deeper reasoning than this pass managed. Say what you ruled out and exactly what the escalation should look at. A choice only the user can make stays `the user's call`.

An ASK item about something broken that no story owns is a read-only investigation: answer it from the evidence, without a verdict, and say if it needs a fix or a live run.

In a standalone troubleshooter session, finish the X item with `comment #<story>: <verdict>; <finding>; <comment link>` so the orchestrator can route the result. Give the next X item to a fresh session or subagent.
