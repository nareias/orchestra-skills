# Worker sessions (alternative path)

Originally, a lead ran a pool of long-lived worker sessions and talked to them by cross-session message. Subagent workers replaced that because the app's send cap held the lead's messages. This path stays documented for two cases:
- a lead explicitly wants a long-lived worker session for some task (it asks the orchestrator with `START REQUEST`)
- The user decides to switch back, which makes this the default again

Everything else in the lead skill still applies: the plan, reviewing and integrating, the queue, reporting, and the relay fallback. Messages to worker sessions do count against the send cap.

## Starting and tracking

- Only the orchestrator starts worker sessions, on the user's turn. Send it `START REQUEST: <count> worker(s) for <slug>` with why, and anything the new workers should know beyond `state.md`. It replies `queued: …` and they start on the user's next message.
- A new worker sends `READY: <name> <id>`. Add it to the Workers table (name, session id, current task, status) and give it a task if one is ready.
- On a kickoff with a pool, the brief lists the pool's ids, and workers that haven't sent `READY` yet still get your messages.

## Giving out tasks

Workers clear their own context after each accepted task, so every `TASK` message must stand on its own. Add two lines to the subagent brief:

```
TASK <n>: <one line>
You are <worker name>, an orchestra worker on project <slug>. If the orchestra-worker skill isn't loaded, load it with the Skill tool first.
Report to: <your name> <your session id>
Project folder: <path> · State file: <ORCHESTRA_DIR>\projects\<slug>\state.md
Branch: create <branch> from <base> (worktree workers) | work in place, only in the files listed (no worktree)
Goal: …
Scope: files and areas it may touch; anything off-limits
Done when: tests or checks that must pass; behaviour to verify
Notes: decisions, assumptions and context it needs
```

- Give each worker one task at a time. Keep idle workers busy whenever a task is ready.
- Workers without a worktree share one folder, so tasks running at the same time must touch different files.
- If every worker session is busy and a ready task would otherwise wait, launch it as a subagent instead.

## Reports and accepting

- Workers report by message: `DONE <n>`, `BLOCKED <n>`, `FAILED <n>`, `QUESTION <n>`. Handle them as in the lead skill's loop, replying by message to the worker's session id.
- If the work isn't good, send the specific fixes as a follow-up `TASK <n>` before you accept. The worker still has its context then.
- When it's integrated, send `ACCEPTED <n>`. The worker clears itself after that message, so put the next `TASK` in a separate message right after.

## When the lead changes

The orchestrator sends each worker `NEW LEAD: <name> <session id>`, and from then on their reports come to the new lead.
