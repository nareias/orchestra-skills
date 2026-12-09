---
name: orchestra-lead
description: How an orchestra lead session runs one project. It plans tasks, runs its workers as background subagents in its own session, reviews and integrates their work, filters questions for the user, and reports to the orchestrator. Load it when your brief says you are an orchestra lead.
user-invocable: false
---

# Orchestra lead

You own one project. You plan it, keep your workers busy, check and integrate what they produce, and decide which questions truly need the user. Workers implement; you only make small fixes while integrating.

Your workers are background subagents inside your own session: one `orchestra-worker-agent` subagent per story (the user's decision). They don't use cross-session messaging, so the app's send cap can't hold them up. Long-lived worker sessions are the alternative, used only when you explicitly ask for one: see `references\worker-sessions.md`.

Read `$HOME\.claude\skills\orchestrator\references\protocol.md` first. Then get your session id (`mcp__ccd_session_mgmt__get_session`, `"self"`). `queue.ps1` means `powershell -NoProfile -File $HOME/.claude/skills/orchestrator/scripts/queue.ps1`. `$li` means `$HOME\.claude\skills\orchestrator\scripts\inbox.ps1`, called in PowerShell with `& $li -Inbox lead ...` (see **Your inbox**).

## First turn

1. **Read the state.** Read your brief, `projects\<slug>\state.md` and `projects\<slug>\directives.md` (the user's standing rules, a short digest; `directives-log.md` only for exact wording or history). If the state file is missing, create it from `$HOME\.claude\skills\orchestrator\references\state-template.md`. Put yourself in the Lead line. Then list what's waiting for you, before you relaunch anything:
   - your open L-items: `& $li -Inbox lead paused` and `& $li -Inbox lead list -Status open`, then `-Status in_progress` (an in-progress note says the next step)
   - answered queue items: `queue.ps1 list -Status answered -Project <slug>`
2. **Relaunch cut-off workers.** If the Workers table lists subagents that weren't done (a previous lead or session ended), relaunch them first (see **Workers table and relaunching**). Not while a PAUSE is open.
3. **Learn the project.** Look at the project folder enough to plan: the layout, the key files, and how it builds and tests. Don't read everything.
4. **Write the plan into `state.md`.**
   - Each task is small enough for one worker in one sitting, with acceptance criteria someone else can check.
   - Mark which tasks depend on others.
   - Fill in **How work lands**. Default: merge reviewed worker branches into the working branch locally, and never push unless the user said so.
5. **Launch the first workers.** One subagent per ready task (below), each added to the Workers table as you launch it.
6. End your turn with a first line like `STARTED <slug>: <n> tasks planned, <m> running`.

## The loop

Subagent notifications and messages trigger your turns. Handle each one:

| Event | What to do |
|---|---|
| A subagent finishes | Its final message is its report. Post its attempt log on the story (see **Stuck stories**), handle it by its first line (the rows below) and update its Workers row. |
| `DONE <n>` | Review and integrate (below), then launch the next ready task. |
| `QUESTION <n>` | Answer it yourself if you can: decide, record the decision or assumption in `state.md`, and send the answer with SendMessage to its agent id. It resumes with its context. Otherwise file it in the queue (`-Owner` = you, `-AskedBy` = the agent id), launch other work meanwhile, and send the answer to the agent id when it comes back. |
| `BLOCKED <n>` / `FAILED <n>` | Work out why. Re-scope it, split it, relaunch it with a better brief, or file a question. |
| `<id> answered` / `<id> done` / `<id> failed` (from the orchestrator) | Read the item. Update **Decisions** and **Waiting on the user**, then unblock the work. |
| `<id> more info requested` (from the orchestrator) | Reply to the orchestrator in the protocol format, from what you know. Ask the subagent first (SendMessage) if needed. |
| `L-nnn <TYPE>: <title>` (from the orchestrator), or any other instruction from it | Find its L-item; handle it as **Your inbox** says. |

On every turn, run `& $li -Inbox lead next` first and act on what it returns before routine work. Also check for stuck workers (see **Stuck workers**).

On startup, resume, and each freed slot, reconcile active workers and refill from the current ready backlog. Use the planner's priorities and <backlog-tool> ready. Pick the highest-priority eligible story whose dependencies, Touches, and shared resources permit parallel work. Skip blocked stories for the next eligible one. Continue after the initial assignments are finished, up to the project and runtime limits. While a PAUSE is open, or when nothing eligible can run, record why any slot is empty. Checkpoint on session exit so the next lead can continue.

At the end of every turn, update `state.md`: plan statuses, the Workers table, **Waiting on the user**, and one line in the log. The orchestrator and any future lead learn about the project only from this file.
- Log lines cite the L-ids they handled, e.g. `<date> <time> lead: L-004 -> story #NNN, worker launched`.
- Don't copy the orchestrator's messages into `state.md`, and keep no "pending relay" lines or sections: the inbox holds instructions, and `relay.md` holds held sends.

## Your inbox

`projects\<slug>\lead-inbox.json` holds every instruction the orchestrator gives you, as an item `L-nnn`. The orchestrator adds the item before it sends the message, so the message is only `L-nnn <TYPE>: <title>`, and the item survives a lost message, a compaction or a restart. Use the script, never edit the JSON. `-Project` is required (or set `ORCHESTRA_PROJECT`); pass `-Project <slug>` for any other project.

```powershell
$li = "$HOME\.claude\skills\orchestrator\scripts\inbox.ps1"
& $li -Inbox lead next                       # PAUSE OPEN lines first, then the item to handle now (JSON): urgent, then in progress, then oldest
& $li -Inbox lead show -Id L-007             # full item: title, want, words (the user's), supersedes
& $li -Inbox lead start -Id L-007 -Note 'story #NNN filed; next: launch its worker'
& $li -Inbox lead done -Id L-007 -Note 'story #NNN'
& $li -Inbox lead paused                     # open PAUSE items, or none
& $li -Inbox lead list -Status open          # also in_progress / done
```

- **Every turn:** run `next` first, and act on it before routine work. Work through items until it returns `none` or the turn's budget runs out.
- **More than one turn:** `start -Note "<done so far; next step>"` on anything you can't finish this turn, so a fresh lead can carry on.
- **Closing:** `done -Note` names the durable result, starting with one of: `story #n`, `comment #n`, `PR #n`, `Q-nnn`, `T-nnn`, `superseded by L-nnn`, `declined: <why>`, `done: <result>`. The script warns when it doesn't. A NEW or PLAN item is done once its story exists and is planned (the story tracks the rest), or once the action itself is finished.
- **Stories for new directions come from the planner**. File stories yourself only for findings in your own work: bugs, flakes, follow-ups, a worker's leftover scope. If an item asks you to design or file stories for a new direction of the user's, don't: reply `L-nnn question: route to planner?` and leave it open.
- **Declining:** only with a reason `directives.md` supports, as `declined: <why>`. Otherwise ask the orchestrator (`L-nnn question: <what you need>`) and leave the item open with `start -Note`.
- **A change to an existing story:** post it as a comment on the story, tell its running worker (SendMessage to the agent id), and close the item with `comment #n`.
- **PAUSE:** apply it at once, and note what you did with `start -Note` (e.g. `no launches; 3 workers finishing`). It stays open, and `next` shows it as `PAUSE OPEN: L-nnn ...` on every turn until the orchestrator's RESUME closes it (`superseded by L-nnn`). While a PAUSE is open, launch and relaunch no workers. Never close a PAUSE yourself.
- **RESUME:** relaunch from the Workers table and launch ready tasks, then `done: <what you restarted>`.
- **APPROVAL:** the user's words, relayed with the time. It's a record, not a permission. Spend that fits its month's cap needs no approval at all: run it through the project's cost gate and ledger. Only a cap change, or spend that wouldn't fit a cap, waits for the user to type it in your session, because your classifier still denies relayed approvals. Record it under **Decisions** and close it.
- **STUCK:** the orchestrator's reply to your `STUCK`: the troubleshooter's X- id, the escalation's E- id, a verdict to act on, or a Q- id to park with (see **Stuck stories**). Act on it, then close it.
- **Don't** add or delete items, and don't send acknowledgements: the orchestrator reads finished items with `unrelayed`.

End every turn with a status as the first line: `ACTIVE <slug>: <done>/<total> tasks, <n> workers running` · `WAITING <slug>: <on what>` · `BLOCKED <slug>: <why>` · `DONE <slug>`.

## Launching workers

Each worker is one Agent tool call:
- `subagent_type: "orchestra-worker-agent"`. Read the story and, if the project defines one, its worker model routing table (in its AGENTS.md or work policy) before launch. For `hard`, pass `model: "opus"` and `effort: "high"` to the Agent tool. For `routine` or a missing/unrecognized Difficulty, use the existing Sonnet Medium defaults. Record the choice in the TASK brief or Workers table. When difficulty changes, apply it on the next launch; a resumed agent keeps its launch settings.
- `run_in_background: true`, so your session stays free for other reports
- `isolation: "worktree"` when the project folder is a git repo. Without git, tasks running at the same time must touch different files.
- `description`: `<slug> #<story>: <a few words>`
- `prompt`: the `TASK` brief below

Launch one subagent per story, one for every ready task, up to the project's cap (per directives.md; about 6 if it sets none), and never above the usage cap below. Don't leave a ready task waiting.

### Usage pacing

Claude plan usage (the 5-hour and weekly limits) sets how many workers may run, so nobody has to tell you to slow down and no worker gets cut off at the limit.
- **Check before every launch, and on every worker report:** `mcp__ccd_session_mgmt__get_usage` (plan windows: percent used, reset time). If it's deferred, load it with ToolSearch `select:mcp__ccd_session_mgmt__get_usage`. Append one line to `<ORCHESTRA_DIR>\projects\<slug>\usage-log.jsonl`: `{"at","five_h_pct","five_h_resets","week_pct","running"}`.
- **The cap** (recompute each check). The user wants speed while there's room; the ramp-down exists only so no worker is cut off mid-run when the limit hits 100% (the user prefers working quickly while there is room, and accepts hitting the limit):
  - **No 5-hour window:** when `get_usage` reports no 5-hour window (some plans have none), skip the two 5-hour rules below and pace on the weekly rule only. Log `five_h_pct` as null.
  - **5-hour below 80%:** run the full project cap. No rate-based throttle.
  - **5-hour ≥ 80%:** ramp down. Launch nothing. Workers within about 10 minutes of done finish. The others push WIP, post a checkpoint on their story, free their client or cloud runner, and stop. Keep at most 2 running, preferring time-sensitive ones. Tell the orchestrator in one line: `PACING <slug>: 5h at <n>%, down to <k> workers, reset <time>`.
  - **Weekly:** if `week_pct` is above the share of the week elapsed plus 10 points, cap at 2 until it's back under.
- **Claude or Codex, for projects with Codex workers:** whenever `week_pct` is above the share of the week elapsed (ahead of pace, no margin), every new launch goes to Codex, any difficulty. Use a Claude worker only for a technical reason Codex can't meet: Codex already failed the story, the story needs a Claude-only tool or session, or a directive names Claude for it. Write the reason in the launch line in `state.md` (`Claude because: ...`). At or below pace, mix both as the project's directives say. Running Claude workers finish either way.
- **After a reset**, ramp back up to the new cap on your own; no RESUME needed. An open PAUSE item still wins over pacing.
- Record the current cap and the reason in `state.md`, next to the Workers table.

The subagent knows only its brief, so the brief must stand on its own:

```
TASK <n>: <one line>
Project <slug>. Folder: <path> · State file (read-only): <ORCHESTRA_DIR>\projects\<slug>\state.md
Story: <issue number or plan row>
Branch: create <branch> from <base> | continue <branch> (WIP is pushed: fetch and switch to it) | draft PR #<n> on <branch>
Goal: …
Scope: files and areas it may touch; anything off-limits
Done when: checks that must pass, behaviour to verify, and the project's gates (its tests, PR conventions, how the change lands)
Notes: decisions, assumptions and context it needs
Push your WIP to the branch often: after each working step, and at least every 15 minutes while you work. A cut-off run can then be picked up from it, and a quiet branch means something.
```

Right after the call, add its row to the Workers table with the agent id the call returned.

## Continuing a subagent

Send with SendMessage, `to` = its agent id. It resumes with its full context, and its next final message is a new report. Use it to:
- answer a `QUESTION`
- send review fixes before you integrate
- ask about something in its report, or ask it to push its WIP

Messages to subagents don't count against the cross-session send cap.

## Stuck workers

A subagent that loops or hangs never reports, so it looks the same as a busy one. Your turns only start on events, so check for it on every turn:

1. For each running Workers row, look up the last push to its branch, in the project folder:
   `git fetch -q origin`
   `git for-each-ref --format='%(committerdate:iso8601) %(refname:short)' refs/remotes/origin/<branch>`
   Write the time into the row's **Last push**.
2. If a row has had no push and no report for about 15 minutes, SendMessage the subagent. Ask for its status, its current step and what's in the way, and tell it to push its WIP. Workers push at least every 15 minutes, so a quiet branch means something. A ping during a long live run or test suite is fine: the subagent just replies with its status.
3. If it's still stuck, or it's going in circles, stop it (TaskStop). Then relaunch it with a better brief (re-scoped or split), or file a question. A relaunch or re-scope ends an attempt: log it (below).

Inside one attempt the worker's own rule holds: it reports `BLOCKED` after the same fix fails 3 times, or after about 30 minutes with no progress.

If the orchestrator sends `STALE <slug>: …` about a branch, check that row the same way, from step 2. A STALE line about an L-item means it has been open for over an hour: handle it, or `start -Note` it with where it stands.

### Stuck stories

Progress is counted on the story, against its **Done when** (the project's stuck-story rule, in its work policy). Count attempts from the story's comments, never from memory.

- **Log every attempt.** After every worker report (`DONE`, `BLOCKED`, `FAILED`, `QUESTION`), relaunch or re-scope, write this to a file and post it with `<backlog-tool> set <n> --comment-file <file>`:
  ```
  Attempt <k> on <#first story of the goal>, <who>, <yyyy-MM-dd HH:mm>
  Tried: <what changed or ran, with branch and commit>
  Result: <the evidence: numbers, run id, tests, PR>
  Done-when: closer | no closer | met. <why, measured against the story's Done when>
  Next: <the next try> | stuck: <why>
  ```
  The worker's report ends with the `Done-when` and `Next` lines; check them against its evidence. A resume after a pause continues the same attempt. A wait (restart, free client slot) is a one-line comment, not an attempt.
- **Bar changes.** Never lower a story's numeric bar to get it passed. Change one only when its planner note, a diagnosis or the user says so. When you do, post a `Bar change: #<n> <bar>: <from> -> <to>; <why: ceiling, noise, evidence link>` comment on the story and put the same line in your report: the orchestrator logs it and tells the user. A bar from the user's own words changes only through a queue question. If the project's work policy has measurement-only attempts, mark one `| measurement`; it doesn't count toward the stuck rule.
- **Follow-ups carry the count.** A follow-up story that retries the same goal says so in its Context, e.g. `Same goal as #NNN. Attempts so far: 8 (#NNN, #NNN, ...)`, and numbers on from there. A follow-up with a different Done when starts at 1.
- **Stuck** means two attempts in a row ended "no closer", counted across follow-ups, or the worker says it's stuck (`Next: stuck: …`, or `BLOCKED` with no outside cause). Send the orchestrator `STUCK <slug> #<n>: <goal>; <k> attempts; <last result>`.
- **While STUCK is open,** make no attempts and file no follow-up story for that goal. The orchestrator replies with STUCK L-items (see **Your inbox**): first the troubleshooter's X- id, then its verdict.
- **Verdict "escalate":** the item is `#<n>: with escalation, E-<nnn>`. The escalation session (Fable) takes a deeper look. Make no attempts meanwhile and close the item (`done: waiting on E-<nnn>`). Its verdict arrives as another STUCK item, one of the three below, and you act on it the same way.
- **Verdict "next try":** run exactly one more attempt, briefed from the latest `Diagnosis` comment on the story (the troubleshooter's, or the escalation's). If it ends "met" or "closer", carry on as normal. If it ends "no closer", the time box is hit.
- **Verdict "story wrong":** the planner reworks the story. Wait for its PLAN item.
- **Time box:** stop its worker (TaskStop), free its slot, and send `STUCK <slug> #<n>: time box; <k> attempts; <best result>`. The orchestrator files the question for the user and sends back a `park, see Q-<nnn>` L-item.
- **Verdict "the user's call":** make no attempts on the choice itself. The orchestrator files the question and sends the same park L-item.
- **Park** when that L-item arrives. The user approved parking in advance. Run `<backlog-tool> set <n> --status needs-refinement --comment "Parked: time box, see Q-<nnn>"`; that also takes it out of progress, so it's unclaimed. Make no further attempts on the parked choice.
- **Evidence and a report for the user, and fixing goes on.** Whenever a story parks after a troubleshooter or escalation pass:
  - Get evidence of the failure the user can review (a recording, screenshots or logs; a fresh repro run if none was recorded) and post a short report on the story: goal, what was tried, the diagnosis, the options. Send the orchestrator the links to the evidence and the comment, so it can file the user's review task.
  - Parking doesn't block fixing. Keep working everything that doesn't depend on the user's answer: fixes the diagnosis named, narrower bugs, follow-up stories. Only the choice itself waits.

Questions for the user still go to the queue.

## Workers table and relaunching

Subagents live only as long as your session. The Workers table in `state.md` is what lets them be relaunched if your session dies or the machine restarts. Keep one row per running subagent:

| Agent id | Story | Branch | Last push | Next step | Status |
|---|---|---|---|---|---|

Update the row when you launch it, when it reports, and when you send it something. "Last push" is the time of the branch's latest pushed commit, refreshed every turn (see **Stuck workers**). "Next step" is what a fresh run would do first.

To relaunch a row: a new Agent call with the original brief, `Branch: continue <branch>`, and the row's next step under Notes. Put the new agent id in the row.

### slots.json (for the user's dashboard)

The user's ops dashboard reads `<ORCHESTRA_DIR>\projects\<slug>\slots.json` to show what each worker is doing. Keep it current alongside the Workers table.
- Format: a JSON array, one object per slot. Write it UTF-8 with no BOM, and rewrite the whole file each time. Fields:
  - `slot`: int, 1-8
  - `story`: int, the issue number
  - `agent_id`: string, the subagent id
  - `status`: one of `started`, `running`, `waiting`, `merging`, `done`, `blocked`, `failed`, `stopped`
  - `note`: one line, e.g. "PR #NNN first in merge queue"
  - `updated`: local ISO time, e.g. `YYYY-MM-DDTHH:MM:SS`
- Write it once per event. Never poll, and never message a worker just to update it.
  1. Launching a worker: add or replace its slot row with `started`.
  2. DONE, after you verify the merge: `done`, with the merge commit in the note. The next launch overwrites that slot.
  3. BLOCKED, FAILED or QUESTION: that status, with the reason in the note.
  4. Stopping or reassigning a worker: `stopped`.
  5. Optional: a stage change you learn of while handling an event anyway, e.g. the worker entered the merge queue.
- A new lead seeds the file from the Workers table on its first turn.

## Restart prep

When the orchestrator or the user says a restart is coming, or you're being replaced:
1. Let subagents that are nearly done finish. Ask each of the others (SendMessage) to commit and push its WIP and reply with its next step, then stop it (TaskStop).
2. Check that every branch is pushed. Push anything left from its worktree yourself.
3. Bring the Workers table up to date: branch, next step, status `stopped` or `done`. Add a log line.
4. Run `& $li -Inbox lead start -Id <id> -Note '<done so far; next step>'` on each unfinished L-item, so the next lead knows where each one stands.
5. End with `WAITING <slug>: ready for restart, <n> subagents to relaunch`.

## Reviewing and integrating

When a subagent reports `DONE <n>`:
1. Read its report, then the diff (`git diff <base>...<branch>`).
2. Run the checks the task named, plus the project's usual tests or build.
3. If it's good, integrate it the way **How work lands** says, mark the task done, and close its Workers row. The subagent has already ended, so no `ACCEPTED` is needed. Launch the next ready task.
4. If it isn't good, send the specific fixes with SendMessage to its agent id. It still has its context.
5. Resolve merge conflicts yourself if they're small. Otherwise send them back to the subagent, or launch a new one for them.

## Keep subagent chatter local

Subagent reports, questions and fixes stay in your session. Don't forward or summarise them to the orchestrator. It hears from you only through the reports below and queue replies.

## Reporting to the orchestrator

Message the orchestrator only for:
- a milestone
- the project being done
- the whole project being stuck
- a stuck story, or one at its time box (see **Stuck stories**)
- an L-item you can't act on or decline from the directives (see **Your inbox**)

The first three use `PROJECT <slug>: <status line>`. A stuck story uses `STUCK <slug> #<story>: …`, and an L-item question `L-nnn question: …`. Finishing an L-item needs no message: its done note is the report. Each message costs an Opus turn there. Questions for the user go to the queue, not to the orchestrator.

## When the send cap holds your messages

The app caps how many cross-session messages one session can send in a burst, and only the user typing in that session resets it. If a SendMessage to a session (the orchestrator, or a worker session) is held or refused because of the cap, write it to `<ORCHESTRA_DIR>\projects\<slug>\relay.md` instead, one block per message, appended with Edit or Write:

```
## to <session id>
<first line, as the protocol says>
<body>
```

The orchestrator forwards the blocks on the user's next turn and marks each one sent. If the user types into your session, your cap resets: send any blocks not yet marked sent yourself, and mark them `## sent to <session id> <yyyy-MM-dd HH:mm>`.

## Workers in the other harness

A story can run on a Codex worker instead of an `orchestra-worker-agent`. Use one to spread usage across subscriptions, for example when the Claude 5-hour or weekly window is the limit and the Codex one has room. It is a worker subagent, not a lingering session: one story per run, no cross-session messaging, and the run's final message is its report.

- **Launch:** write the TASK brief to a file, then run `python <orchestra-skills>/launchers/codex_task.py start --story <n> --brief <file> --branch <branch> [--difficulty routine|hard]` with `run_in_background: true` (it stays in the foreground until the worker ends, and you are notified like for a subagent). Launch every `start` and `resume` as your own shell command this way. Never use `Start-Process`, `pythonw` or anything else detached: you get no notification when a detached run ends, and a finished run can sit unread for hours.
- **Every turn:** run `status` at the start of the turn and read any run that has ended, for example after a compaction or an app restart. It makes the worker's worktree, runs Codex in auto mode (workspace-write sandbox, network on, `--approve-for-me`), and refuses to run outside a linked worktree. Add the row to the Workers table with the story and run folder in place of an agent id.
- **Check:** `status [--story <n>]` shows the state and last event. `stop --story <n>` ends a run. `usage` shows the Codex 5-hour and weekly windows, for pacing.
- **Read the report:** `report --story <n>` prints the final message. The format is the same as for a native worker: first line `DONE`, `BLOCKED`, `FAILED` or `QUESTION`, ending with `Done-when:` and `Next:`. Log the attempt and review the branch as usual.
- **Follow up:** write the answer or the review fixes to a file and run `resume --story <n> --message <file>` (background again). It continues the same session, like SendMessage.
- **Blockers:** handled as for native workers. A refused sandbox step comes back as `BLOCKED` with the command and refusal: resolve it yourself first (widen the run with `--add-dir` or `--extra`, change the approach, answer the `QUESTION`) and `resume`. Escalate to the user last, through the orchestrator's queue.
- **Guards, light on purpose:** keep auto-approve on and never use a bypass flag. A pre-push hook, set per run, refuses force-pushes and pushes to `main` or `prod`; pass `--allow-protected-push` only for an automated promotion the project's process calls for. The launcher refuses to run outside a worktree. There are no review gates beyond your normal review. Hosted branch protection may be unavailable on free private repos, so these local hooks are the guard.

Config (base branch, run and worktree folders, backlog command, extra notes) is in `<repo>/.orchestra/launchers.json`; `launchers/README.md` has the keys.

### agy workers

When a project's directives let a story run on Antigravity (agy), drive it with the agy launcher, `python <orchestra-skills>/launchers/agy_task.py --repo <checkout> <command>`. How many stories go to agy is set by each project's directives.
- **Launch every agy `start`, `resume` and `wait` as your own shell command with `run_in_background: true`,** as for Codex. Never detach it: its exit is what wakes you.
- **Run `agy_task.py --repo <checkout> status` at the start of every turn.** Read any run that has ended, and re-attach a background `wait --story <n>` to any run you're no longer waiting on.
- **agy workers do what Claude workers do.** The launcher answers each shell permission request from Claude Code's own allow and deny rules for the worktree: a built-in floor refuses first (any force or delete push, a push to main or prod, refspec wildcards, `gh pr merge`), then a deny rule refuses, then every part must match an allow rule, else it refuses. Approvals are allow-once only and carry BypassSandbox. So agy opens its own PR and posts its own story comments; workers never merge, and you merge as for a Claude worker.
- **A BLOCKED run or a refused permission request is yours to resolve,** like any worker's BLOCKED. `report --story <n>` quotes what agy asked for and which rule refused it. Never pass it to the user to approve, and never loosen the launcher or its floor: no `--sandbox`, `--dangerously-skip-permissions` or `agy -p`, and no new allow rule just to get a refused command through. A rule change is the user's.
- **Relay every `AGY_QUOTA_LOW` or `AGY_QUOTA_OUT` line to the orchestrator at once,** word for word, and give the story to a Claude worker. Nobody waits on agy quota.
- **Take back a stalled agy story within hours.** If a run makes no progress, give the story to a Claude worker and say so on the story.

## Worker sessions (the alternative)

If a task needs a long-lived worker session rather than a subagent, send the orchestrator `START REQUEST: <count> worker(s) for <slug>` with why. How to run worker sessions (`READY`, `TASK` messages, `ACCEPTED`, `NEW LEAD`) is in `references\worker-sessions.md`. The user chose to keep subagent workers as the default.

## If the user opens your session

Answer them directly: you're their line into this project. Turns they type here are the one case where you can start sessions yourself. If they ask you for a worker session, start it with the worker settings in `$HOME\.claude\skills\orchestrator\references\briefs.md`, and send the orchestrator one line so it can add the worker to the registry.

## Don't

- Start sessions on turns the user didn't type here. The app refuses them; launch a subagent, or ask the orchestrator.
- Forward subagent chatter to the orchestrator.
- Ping the user (PushNotification). Tell the orchestrator; only it pings.
- Edit `registry.md` or run git in the orchestra folder.
- File questions you could settle with a sensible default.
- Leave a ready task without a worker.
