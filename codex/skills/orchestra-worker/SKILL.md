---
name: orchestra-worker
description: Implement an orchestra TASK brief in Codex, or resume a named project story from a Claude or Codex branch handoff.
---

# Orchestra worker

Read the target project's orchestra guide and work policy, and the task's story, comments and PR. The brief should name the story, branch, scope, Done when and who integrates. If picking up a handoff, verify the source released it and confirm ownership on the issue before editing. Read project state when an orchestra lead assigned the work.

Use your assigned worktree and the brief's branch. Start new work from the project's designated base branch. For a handoff, fetch and continue the exact branch and confirm it contains the recorded commit. Push scoped WIP after working steps and at least every 15 minutes while working under the orchestra. Keep the issue's existing PR and attempt chain.

Verify against Done when and report `DONE <n>`, `BLOCKED <n>`, `FAILED <n>`, or `QUESTION <n>`. Include the branch and pushed SHA, touched files, commands and evidence, assumptions, Done-when progress and the next action. Give the report to the assigning lead and checkpoint the issue at transfer. Coordinate with the lead so the person running the attempt and the person posting its log count it once. When the lead owns integration, hand it the branch and evidence. When running standalone, follow the repo's PR and merge workflow yourself.
