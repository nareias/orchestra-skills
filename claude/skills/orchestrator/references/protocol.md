# Orchestra protocol

Shared by every orchestra role: orchestrator, leads and workers.
Read it once per session before touching the orchestra folder or messaging another orchestra session.

## Paths

- Orchestra folder: `<ORCHESTRA_DIR>` (always use absolute paths; never a relative or worktree copy)
  - `registry.md`: every orchestra session. **Only the orchestrator writes it.**
  - `projects\<slug>\state.md`: one project's goal, plan, decisions, assumptions and workers. **Only that project's lead writes it.**
  - `projects\<slug>\directives.md`: The user's standing rules for the project, as a compact digest grouped by topic, with a `Last updated` line saying how far into the log it covers. Read this one. **Only the orchestrator writes it.**
  - `projects\<slug>\directives-log.md`: the full dated log of the user's decisions in their words, append-only, newest first. Read it only for exact wording or history, or to reconcile it with the digest (entries newer than the digest's `Last updated` marker aren't in the digest yet). **Only the orchestrator writes it.**
  - `projects\<slug>\relay.md`: messages the send cap held (see **Send cap and relay**). The lead adds blocks; the orchestrator forwards them and marks them sent.
  - `projects\<slug>\lead-inbox.json` (`L-nnn`), `planner-inbox.json` (`P-nnn`), `troubleshooter-inbox.json` (`X-nnn`), `escalation-inbox.json` (`E-nnn`): durable work queues. **The orchestrator adds items; the role that owns the inbox works and closes them.** Exception: when the planner or troubleshooter runs in subagent mode (the active mode is in `registry.md`), the orchestrator also starts and closes that role's items, and the subagent never writes the inbox. Never edit them by hand: use `$HOME\.claude\skills\orchestrator\scripts\inbox.ps1 -Inbox lead|planner|troubleshooter|escalation <add|next|paused|list|stale|show|start|done|unrelayed|relayed>` (help at the top of the script; writes are locked, so the orchestrator and the owner can write at the same time).
    - Each item records `asked_by` (`user` when it exists because the user asked, `user via C-nnn` for a coordinator item carrying their words, otherwise the role that raised it) and `from` (the item ids it came from).
    - `relayed` moves a done item to `projects\<slug>\<inbox>-archive.jsonl`, e.g. `lead-inbox-archive.jsonl`, one item per line with a `relayed` time. `list -Archive` reads it, and `show` falls back to it.
  - `status\`: the status agent's working folder (one status agent per orchestra folder). **Only the status agent writes it, through `status.ps1`.** Everyone else reads it only through `$HOME\.claude\skills\orchestrator\scripts\status.ps1 <told|last>`, never with a file-reading tool, because that would load `status\CLAUDE.md`.
    - `status\told\<yyyy-MM>.jsonl` is the told log: what the status agent told the user. Each line holds the time, project, item ids and text. It is git-ignored and keeps this month and last.
    - `status\marker.json` holds each project's last-update time.
  - `projects\<slug>\user-asks.md`: the user's own asks and what came of each. **Only the status agent writes it.**
  - `projects\<slug>\summary.md`: the project's digest for the coordinator, about 50 lines, rewritten as things change. **Only the orchestrator writes it.** `projects\<slug>\coordinator-inbox.json` (`C-nnn`, `inbox.ps1 -Inbox coordinator`): the coordinator's instructions to the orchestrator. **The coordinator adds items; the orchestrator works and closes them.** The coordinator is the session above the orchestrators (skill `coordinator`, in its own `<coordinator folder>`). It talks only to orchestrators, never to leads or workers.
  - `projects\<slug>\health\<yyyy-MM-dd>.md`: one weekly health-check report each. **Only the escalation session writes them.** `projects\<slug>\health-checks.md`: the log of checks, one entry each. **Only the orchestrator writes it.**
  - `queue\Q-###.md`, `queue\T-###.md`: questions and human tasks, one file each.
- Queue helper: `$HOME\.claude\skills\orchestrator\scripts\queue.ps1`. Run it as
  `powershell -NoProfile -File $HOME/.claude/skills/orchestrator/scripts/queue.ps1 <command> [args]` (exactly this form: the permission rule matches it)

| Command | Use |
|---|---|
| `new -Type question\|task -Project <slug> -Summary "<one line>" -Why "<one line>" -Priority blocking\|normal\|low -Owner <your session id> -OwnerName <your name> -AskedBy <who raised it>` | Allocates the next id, writes the template, prints `<id> <path>` |
| `list [-Status open\|answered\|done\|failed\|withdrawn\|all] [-Project <slug>] [-Type question\|task]` | Open items by default, blocking first |
| `count` | The orchestrator's footer line |
| `set -Id Q-003 -Status <status>` | Changes status and stamps `resolved` |
| `reassign -Project <slug> -Owner <session id> -OwnerName <name>` | Points a project's open items at a new owner (used when a project gets a new lead) |

Your own session id: `mcp__ccd_session_mgmt__get_session` with `session_id: "self"` (field `sessionId`, looks like `local_…`).

The orchestra folder is a git repo. Only the orchestrator runs git there. Everyone else just reads and writes files.

## What goes in the queue

Only things that need the human:
- a decision only the user can make: product direction, taste, priorities, spending beyond a set budget (setting or raising a cap), anything risky or hard to undo
- information only the user has: credentials, accounts, business facts
- a manual action: testing on a real device, signing in somewhere, approving something outside Claude's reach

Everything else, decide yourself with a sensible default and write the assumption into the project's `state.md` under **Assumptions** so the user can overrule it later. Before filing, check `list -Project <slug>` so you don't file a duplicate.

Workers never file. They raise questions with their lead, who answers or files.

## Filing an item

1. Run `queue.ps1 new …` with:
   - `-Summary`: the question itself, or the task, in one line
   - `-Why`: one line on what it blocks or why it matters
   - `-Owner` / `-OwnerName`: your own session id and name. Answers come back to you.
   - `-AskedBy`: the worker or session that raised it
   - `-Priority blocking` only when work has stopped because of it
2. Open the file it printed and replace every `_TODO_` line. Someone who has never seen your session must be able to answer from the file alone:
   - **Question:** standalone wording.
   - **Context:** what's blocked, what was tried, and relevant files, branches or links.
   - **Options:** numbered, with trade-offs and one marked `(recommended)`.
   - For tasks: exact steps, where things are, and what "done" looks like.
3. Note the id in your project's `state.md` (under **Waiting on the user**) and carry on with whatever isn't blocked.

If an item becomes moot, run `set -Id <id> -Status withdrawn` and add one line to its **Follow-up log** saying why. Never delete queue files.

## Messages between orchestra sessions

Send with `SendMessage`, `to` = the target's `local_…` session id. The recipient sees only the first line until they expand it, so the first line must stand alone and start with the item id or a clear tag.

| From → to | First line | Body |
|---|---|---|
| Orchestrator → owner | `Q-003 answered: <one-line answer>` | Full answer as the user gave it; the item path |
| Orchestrator → owner | `T-002 done: <notes>` / `T-002 failed: <what happened>` | Full sign-off notes |
| Orchestrator → owner | `Q-003 more info requested: <the user's question>` | `Reply to <orchestrator session id> with a first line starting "Q-003 info:", and append your reply to the item's Follow-up log.` |
| Owner → orchestrator | `Q-003 info: <short answer>` | Details |
| Worker → lead | `READY: <worker name> <session id>` | Sent on the worker's first turn |
| Lead → worker | `TASK <n>: <one line>` | Goal, scope (files/areas), branch, acceptance criteria, constraints |
| Worker → lead | `DONE <n>: …` / `BLOCKED <n>: …` / `FAILED <n>: …` / `QUESTION <n>: …` | What changed, branch and commits, how it was verified, assumptions made |
| Lead → worker | `ACCEPTED <n>` | Work is integrated. The worker clears its own context, so the next `TASK` goes in a separate message and must stand alone |
| Lead → orchestrator | `START REQUEST: <count> worker(s) for <slug>` | Only when the lead explicitly wants a long-lived worker session. Why, and anything the new workers should know beyond `state.md` |
| Lead → orchestrator | `PROJECT <slug>: <status line>` | Milestones, done, or the whole project stuck. Not routine progress. |
| Lead → orchestrator | `STUCK <slug> #<n>: <goal>; <k> attempts; <last result>` | A stuck story (see **Stuck workers**): two attempts in a row "no closer", counted across follow-ups, or the worker says it's stuck. Links to the attempt log. |
| Lead → orchestrator | `STUCK <slug> #<n>: time box; <k> attempts; <best result>` | The one extra attempt after a "next try" verdict also ended "no closer". The worker is stopped; the lead parks the story once it has the Q- id. |
| Orchestrator → troubleshooter | `TROUBLESHOOT <slug> X-<nnn> #<n>` | None: the item in `troubleshooter-inbox.json` holds it, added before the message. One item per stuck story. |
| Troubleshooter → orchestrator | `TROUBLESHOOT DONE X-<nnn> #<n>: <next try \| story wrong \| the user's call \| escalate>; <one-line finding>` | Within 400 characters. The link to its `Diagnosis` comment on the story. |
| Orchestrator → escalation | `ESCALATE <slug> E-<nnn> #<n>` / `HEALTHCHECK <slug> E-<nnn>` / `ASK <slug> E-<nnn>: <question>` | Always the line `Load the orchestra-escalation skill with the Skill tool and follow it.` (its context is cleared after every item). The item in `escalation-inbox.json` holds the rest, added before the message. |
| Escalation → orchestrator | `ESCALATE DONE E-<nnn> #<n>: <next try \| story wrong \| the user's call>; <one-line finding>` / `HEALTHCHECK DONE E-<nnn>: <one line>` / `ASK DONE E-<nnn>: <answer>` | Within 400 characters. The `Diagnosis (escalation, E-<nnn>` comment link, or the report path (an ASK always writes `projects\<slug>\notes\<topic>-E-<nnn>-<date>.md`). Early stop: `ESCALATE\|HEALTHCHECK\|ASK BLOCKED\|QUESTION E-<nnn>: ...`. The session ends each finished item's turn with `CLEARING: E-<nnn> done`. |
| Orchestrator → lead | `L-nnn <TYPE>: <title>` | None: the item in `lead-inbox.json` holds it, added before the message. Types: NEW, PLAN, PAUSE, RESUME, APPROVAL, STUCK, DIRECTIVE, ASK. The lead doesn't acknowledge; its done note is the reply, and the orchestrator reads it with `unrelayed`. |
| Orchestrator → lead | `L-nnn STUCK: #<n>: <one line>` | The reply to a `STUCK`, as an L-item: `with troubleshooter, X-nnn`; then the verdict (`next try` with the diagnosis link, `story wrong: with the planner, P-nnn`, or `with escalation, E-nnn` followed later by the escalation's verdict); or `park, see Q-nnn`. |
| Lead → orchestrator | `L-nnn question: <what the lead needs>` | Only when the lead can neither act on an L-item nor decline it from the directives. The answer comes back as a new L-item. |
| Orchestrator → lead | `STALE <slug>: <branch> (#<story>) no push since <time>` / `STALE <slug>: L-nnn not updated since <time>` | One line per running branch with no push for over 15 minutes, and per L-item not updated for over an hour. The lead checks those workers (see **Stuck workers**) and handles or notes those items. Not an inbox item. |
| Orchestrator → worker | `NEW LEAD: <lead name> <session id>` | Send all reports and questions there from now on |
| Coordinator → orchestrator | `C-nnn <TYPE>: <title>` | None: the item in `coordinator-inbox.json` holds it, added before the message. Types: DIRECTIVE, ASK, ANSWER, RESOURCE. The orchestrator doesn't acknowledge; its done note is the reply. |
| Orchestrator → coordinator | `C-nnn question: <what it needs>` / `COORD <slug>: <one line>` | A C-item it can neither act on nor decline; or a need from another project, more of a shared resource, or a conflict between projects. Never routine progress. |
| Status agent → orchestrator | `USER via status: "<their exact words>" (<yyyy-MM-dd HH:mm>)` | Optional: the ids the user was looking at. The user asked the status agent for something to be done. The orchestrator treats it as the user's typed words, except for spend approvals, cap changes, credentials and permission changes. It doesn't reply. Nobody else messages the status agent. |

The `TROUBLESHOOT` rows, and the planner's `PLAN` and `LOG` notes, travel as messages only in session mode. In subagent mode the orchestrator launches the subagent with the item id in its prompt, and the note or `TROUBLESHOOT DONE` line is the subagent's final message, with the same format. A first line of `PLAN BLOCKED|QUESTION P-nnn:` or `TROUBLESHOOT BLOCKED|QUESTION X-nnn:` means it stopped early, and the orchestrator resumes it with SendMessage to its agent id.

The `READY`, `TASK`, `ACCEPTED` and `NEW LEAD` rows apply to worker sessions. A lead normally runs its workers as background `orchestra-worker-agent` subagents inside its own session: the `TASK` text is the subagent's prompt, its final message is the `DONE`/`BLOCKED`/`FAILED`/`QUESTION` report, and the lead answers questions or sends fixes with SendMessage to the subagent's agent id. That traffic stays inside the lead's session and isn't cross-session messaging.

Only a turn the user typed can start a session. The app refuses starts on turns triggered by a message or an automatic event, so only the orchestrator starts sessions, and only on the user's turns. Everyone else asks.

When the owner gets an answer: read the item's **Answer** or **Sign-off**, update `state.md`, and pass it to the waiting worker. If the owner session is gone (archived, or the send fails), the orchestrator sends it to the project's current lead instead.

## Stuck workers

A subagent that loops or hangs never reports, so it looks the same as a busy one, and a lead's turns only start on events.
- **Workers** push WIP at least every 15 minutes. Inside one attempt, they report `BLOCKED` instead of carrying on when the same fix has failed 3 times, when about 30 minutes pass with no progress toward the Done-when, or when the task needs something outside their scope or permissions. Every report ends with `Done-when: closer | no closer | met. <why>` and `Next: <the next try> | stuck: <why>`.
- **Leads** check each running Workers row's last push on every turn and keep it in the **Last push** column. After about 15 minutes with no push and no report, they ask the subagent for its status and to push its WIP. A ping during a long live run or test suite is fine: the subagent just replies. If it's still stuck or going in circles, they stop it and relaunch it with a better brief, or file a question.
- **Stuck stories (the project's work policy defines the exact rule).** The lead posts an attempt-log comment on the story after every worker report, relaunch or re-scope, and counts attempts from those comments. A story is stuck when two attempts in a row end "no closer", counted across follow-up stories, or the worker says it's stuck. Then:
  1. The lead sends `STUCK`, and makes no attempts and files no follow-up for that goal while it's open.
  2. The orchestrator gives it to the troubleshooter as an X- item. The troubleshooter posts a `Diagnosis` comment and reports `TROUBLESHOOT DONE` with one verdict: `next try`, `story wrong`, `the user's call` or `escalate`.
  3. `escalate` (another attempt looks worth it, but the cause isn't pinned down well enough to brief it): the orchestrator gives it to the escalation session (Fable) as an E- item. It posts a `Diagnosis (escalation, E-nnn` comment and reports `ESCALATE DONE` with one of the other three verdicts; there is no further escalation. The lead makes no attempts meanwhile.
  4. `next try`: the lead runs exactly one more attempt from the diagnosis. `story wrong`: the planner reworks the story.
  5. If that attempt ends "no closer", or the verdict was `the user's call`, the time box is hit. The orchestrator files a Q- card for the user, owned by the planner, and the lead parks the story with that Q- id.
- **The orchestrator** routes `STUCK` and doesn't debug the problem itself.
- **Status updates.** Every project status the orchestrator gives the user includes an independent GitHub check: what merged recently, and the last push time on each running branch. Any running branch with no push for over 15 minutes gets flagged to the lead with `STALE`.

Run every orchestra session in the same permission mode. A message to a session in a different mode can be held for approval and silently expire in the desktop app.

## Send cap and relay

The desktop app caps how many cross-session messages one session can send in a burst. Only the user typing in that session resets it. If a send is held or refused because of the cap, write the message to `projects\<slug>\relay.md` instead, one block per message (append with Edit or Write):

```
## to <session id>
<first line>
<body>
```

The orchestrator forwards each block on the user's next turn and changes its heading to `## sent to <session id> <yyyy-MM-dd HH:mm>`. Messages to subagents don't count against the cap.

## Pinging the user

Only the orchestrator pings the user (PushNotification), and only for a real need: a blocking queue item, a session only their typing can release, or a result they asked to hear about. Leads and workers never ping; they tell the orchestrator.

## Reports

A parent session only sees about the first 400 characters of a child's report when the child ends its turn. Put the status first:

`DONE: <one line>` · `BLOCKED: <one line, incl. queue id or question>` · `WAITING: <on what>` · `FAILED: <one line>`

Details go after the first line.
