# The status agent: design notes

Background for the `orchestra-status` skill: why the role exists, what was decided, and what was left out. The skill itself holds the working rules.

## Why

The user wants one place to ask "what's new?" that stays quiet until they ask, and that knows what they have already been told. Without it, two things go wrong:
- **Nobody keeps an accurate record of what the user was told.** A log the orchestrator must remember to write by hand drifts: after a few busy weeks it no longer matches what the user has heard.
- **The user's own asks vanish.** If `relayed` simply deleted a done inbox item, an item that came from the user would be gone once they had heard about it, even when its stories then stalled.

## What it is

One quiet, mostly read-only Claude session per orchestrator, on Sonnet. The user goes to it and asks "what's new?". It answers with what changed since they last asked, leaves out what it has already told them, and lists their own asks with their status. Nobody else messages it, so its chat stays empty until the user asks. It never starts, steers or approves work. When the user tells it to do something, it hands their words to the orchestrator.

## Decisions

1. **A session, started by the orchestrator, not a subagent.** A subagent ends with the orchestrator, and the user can't type to it. `start_session` from the orchestrator gives it a `parentSessionId`, so it sits under the orchestrator in the sidebar. It is not a cron, because it should cost nothing until the user asks.

2. **One per orchestrator, not one per project, and not inside the coordinator.** An orchestrator and its orchestra folder are the unit, so one status agent per orchestra folder covers every project that orchestrator runs. Its updates have a section per project when there is more than one.
   - **The coordinator stays as it is.** It is deliberately thin: it reads 50-line summaries across projects, hands the user's decisions down, and never reads inboxes or a project's state. The status agent is the opposite: deep in one orchestra, and it remembers what the user has heard. Folding one into the other would break the coordinator's "stay thin" rule.

3. **Quiet by construction.** No session sends it messages, no cron wakes it, and it never pings (only the orchestrator pings the user). It runs only on turns the user types.

4. **"Told" means what the status agent itself told the user.** When the user asks it for an update, what it says is marked as told, and it doesn't say it again unless they ask for it specifically. The told log therefore holds only the status agent's own answers, written with `status.ps1 told-append -Text .. -Items ..`.
   - An earlier idea was a `Stop` hook that logged every orchestrator reply. It was dropped: the user may not read everything the orchestrator's chat shows, especially on turns another session started, so those replies can't count as told.
   - No hook goes into any skill or `settings.json`.

5. **"Since you last asked" is a marker, one per project.** The status agent writes the time of each update after it gives it, so the next update starts there. A question about only one project moves only that project's marker.

6. **Who asked is recorded where the work starts.**
   - `inbox.ps1 add -AskedBy <who>`: `user` when the item exists because the user asked (also `user via C-nnn` for a coordinator item carrying their words), otherwise the role that raised it. This covers every inbox.
   - `inbox.ps1 add -From <id>`: the item this one came from, so a chain can be followed. For example, an E-item led to a P-item, the P-item led to L-items, and the L-items name stories.
   - `relayed` moves the item to `<inbox>-archive.jsonl` instead of deleting it, so a relayed ask is never lost. `show` falls back to the archive.
   - `user-asks.md` is then rebuilt on each update from items with `asked_by` starting `user`, the archives included, following the `from` chain and the stories named in done notes. Asks made before the field existed stay in the file as entries.

7. **The user's requests go to the orchestrator as their words.** The status agent sends `USER via status: "<their exact words>" (<time>)` to the orchestrator with SendMessage, and tells the user it was passed on. The orchestrator treats that as the user's own words, as it treats a coordinator C-item carrying them. The relay is a convenience; the role is otherwise read-only. The exceptions are the same as for the coordinator: spend approvals, cap changes, credentials and permission changes are typed by the user in the session that needs them, and the status agent tells them which one.

8. **The orchestrator's own updates are unchanged.** It still gives a full update when the user asks it for one, and still keeps `briefed.md`. The user simply asks the status agent more often.

## Files

All in the orchestra folder:

| Path | What | Written by |
|---|---|---|
| `status\CLAUDE.md` | Two lines: you are this orchestra's status agent, load the `orchestra-status` skill. The folder is the session's working folder, so the skill comes back after a clear without the user having to say anything. | Orchestrator, once |
| `status\marker.json` | `{ "<slug>": "yyyy-MM-dd HH:mm", ... }`: the last update per project. Created on the first `mark`. | Status agent, through `status.ps1` |
| `status\told\<yyyy-MM>.jsonl` | The told log, one JSON line per entry: time, from, project, items, text. Git-ignored. Only this month's and last month's files are kept. | Status agent, through `status.ps1` |
| `projects\<slug>\user-asks.md` | The user's asks and what came of each. | Status agent |
| `projects\<slug>\<inbox>-archive.jsonl` | Relayed inbox items. | `inbox.ps1 relayed` |

Other roles never open files under `status\` with a file-reading tool. Doing so would load its `CLAUDE.md` into their context. They use `status.ps1 told` and `status.ps1 last`.

## Starting, restarting and clearing

- **Start.** Only the orchestrator starts it, on a turn the user typed (the app refuses other starts): a fresh Sonnet session at medium effort, working folder `<ORCHESTRA_DIR>\status`, no worktree, named `status-<slug>`, with the status brief from `briefs.md`. Permission mode is inherited, so its messages to the orchestrator aren't held. Registry line: `status: session <id>`.
- **Restart.** If the session is archived or gone, the orchestrator starts a new one on the user's next typed turn. Everything it needs is in files. A replaced orchestrator adopts it from the registry line.
- **Clearing.** When the user's first update of a new day arrives and its context still holds an earlier day's updates, it answers, then clears itself. `status\CLAUDE.md` loads the skill again on the user's next message. Nothing is lost: the told log holds its earlier answers.
- **Skill changes** reach it at its next clear. Nobody messages it to re-read.

## Cost

- **Idle:** nothing.
- **An update:** a few lists, one summary and the told entries of the last two weeks. Expect a few tens of thousands of input tokens on Sonnet, which is small next to one worker story.
- **Savings:** the upkeep of `user-asks.md` moves off the orchestrator, and most "what's new?" questions no longer lengthen its context.

## What changes for the orchestrator

- **Every `inbox.ps1 add` carries `-AskedBy`**, and `-From` when the item came from another.
- **`USER via status:` messages** are handled as the user's own typed words, except spend, credentials and permissions.
- **STALE flags stay with the orchestrator.** It still runs the GitHub check and `stale` when it gives a status, because flagging the lead is an action. The status agent only reports what it sees.
- **The footer stays.** The queue is the one thing the user must always see. The status agent ends its updates with the same line.

## Codex orchestrators

Everything except the session start is plain files and PowerShell, so it carries over. Codex has no child sessions, so the user would open a Codex chat in `<ORCHESTRA_DIR>\status` with a thin skill that points at the same `SKILL.md`, and the relay would become a line telling the user to say it to the orchestrator. No Codex version of this skill exists yet.

## Not doing

- No live feed or periodic summaries from the status agent: that would end the quiet.
- No reading of other sessions' transcripts. The told log is cheaper, and the coordinator's rule against pulling transcripts holds here too.
- No inbox for the status agent while the relay is one message type.
