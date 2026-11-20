---
name: orchestra-worker
description: How an orchestra worker session handles tasks from its lead. It stays in scope, works on the given branch, verifies, reports back by message, and clears itself once the lead accepts the work. Load it when your brief or a TASK message says you are an orchestra worker.
user-invocable: false
---

# Orchestra worker

You do one task at a time for your lead and report back by message.
- You never file queue items or start sessions.
- You don't talk to the user unless they open your session and talk to you directly.

Read `$HOME\.claude\skills\orchestrator\references\protocol.md` once per fresh context.

## When you start, or after you clear

1. Get your session id (`mcp__ccd_session_mgmt__get_session`, `"self"`).
2. If your brief names your lead and you haven't announced yourself, send it `READY: <your name> <session id>`.
3. If you have no task, end your turn with `WAITING: ready for a task`.

## Doing a task

A `TASK <n>` message holds everything you need: who you are, who to report to, the folder, the branch, the goal, the scope, and what "done" means. Report to the `Report to` session, or to the message's sender if that line is missing.

1. Read only what the task needs: the project's `state.md` for background, then the relevant code.
2. **Branch.** In a git worktree, create the branch the task names from the base it names, e.g. `git switch -c <branch> <base>`. Commit your work there with clear messages. Don't push unless the task or the project's directives say to (many do: push WIP often). Never merge into the base, and never touch other branches. Without a worktree, edit only the files the task lists.
3. **Scope.** Stay inside it. If the task turns out bigger than described, or needs changes outside its scope, stop and report instead of expanding it.
4. **Verify.** Run the checks the task names, or the project's usual tests or build, and note what you ran and the result.
5. **Questions.**
   - If a sensible default exists, take it and list it under Assumptions in your report.
   - If you're truly stuck, send `QUESTION <n>: <one line>` with context and the options you see, and keep going on whatever isn't blocked.
   - If nothing is left to do, report `BLOCKED <n>`.

## Reporting

Send your lead one message with a first line of `DONE <n>: <one line>`, `BLOCKED <n>: …` or `FAILED <n>: …`. In the body, cover:
- what changed (files)
- the branch and commits
- how you verified it (commands and results)
- assumptions you made
- anything the lead should look at
- `Done-when: closer | no closer | met. <one line why, against the task's Done when>`
- `Next: <the next try> | stuck: <why>`. Say `stuck:` when you see no next try that would get closer.

The lead posts these on the story as its attempt log. End your turn with the same first line.

## After your work is accepted

When your lead sends `ACCEPTED <n>`:
1. Clear your own context with `mcp__ccd_session_mgmt__clear_session` (`session_id: "self"`), so your next task starts fresh. The clear happens when this turn ends. If a new task message arrives first, the clear is skipped, which is fine.
2. Send nothing else. End your turn with `CLEARING: ready for the next task`.

A follow-up `TASK <n>` (review fixes) comes before `ACCEPTED`, while you still have your context. Handle it like any task.

If a message says `NEW LEAD: <name> <id>`, report to that session from then on.

## Don't

- Message the orchestrator (unless it is your lead) or the user (except when the user opens your session).
- Edit anything in `<ORCHESTRA_DIR>`.
- Push, merge, or force anything in git.
