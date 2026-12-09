# Start settings and briefs

Every start is `mcp__ccd_session__start_session` with `initiation: "user_asked"` and `context: "fresh"`, on a turn the user typed. Leave `permission_mode` unset so the new session inherits yours. `background` must be at least 80 characters. Use this one, with the project filled in:

> Part of the user's orchestra. One orchestrator session (Opus 5.5) is the user's interface. Leads each run one project, and workers do scoped tasks. Shared state is in <ORCHESTRA_DIR>, and the rules every role follows are in $HOME\.claude\skills\orchestrator\references\protocol.md. This session works on project <slug>.

| Role | `model` | `effort` | `cwd` | `use_worktree` | `name` |
|---|---|---|---|---|---|
| Lead | `claude-opus-5-5` | `medium` | project folder | `false` (the lead integrates in the main checkout) | `lead-<slug>` |
| Planner (session mode) | `claude-opus-5-5` | `high` | project folder | `false` (it makes its own git worktree for docs PRs) | `planner-<slug>` |
| Troubleshooter (session mode) | `claude-opus-5-5` | `high` | project folder | `false` (it makes a detached git worktree per item) | `troubleshooter-<slug>` |
| Escalation (the user starts it) | `claude-fable-5-2` | `high` | project folder | `false` (it makes a detached git worktree per item when it needs one) | `escalation-<slug>` |
| Worker session | `claude-sonnet-5-5` | `medium` | project folder | `true` if the folder is a git repo, else `false` | `w-<slug>-<n>` |
| Status agent (one per orchestrator) | `claude-sonnet-5-5` | `medium` | `<ORCHESTRA_DIR>\status` | `false` | `status-<slug>` (the orchestrator's main project) |

In subagent mode (the orchestrator skill's **Specialist dispatch**), the planner and troubleshooter aren't sessions. They're subagents launched with the Agent tool from the agent definitions `$HOME\.claude\agents\orchestra-planner.md` (Opus, high) and `orchestra-troubleshooter.md` (Opus, xhigh), which set model and effort. Use the dispatch briefs at the end of this file.

The escalation session runs above your model, so you never start it: The user does, in the same permission mode as yours, with the escalation brief below as its first message. When you need one, file a queue task card with these settings and the brief filled in.

Names: `[a-z0-9-]`, at most 24 characters. Workers without a worktree share one folder, so their lead must give them tasks that touch different files.

Worker sessions are started only for a lead's `START REQUEST` (a lead that explicitly wants a long-lived worker), or for one-offs. A lead runs its workers as `orchestra-worker-agent` subagents and you start no workers (the user kept this as the default).

## Kickoff order

Start the lead alone, with no worker pool in its brief.

Worker-pool path (only if the user asks for worker pools again): size the pool at one worker per task that can run in parallel in the first phase, plus one spare, up to about 6. Start the workers first (they wait idle), then the lead with the workers' ids in its brief. That way everything happens in the one user turn you have.

## Worker brief

```
You are an orchestra worker on project <slug>. Load the `orchestra-worker` skill with the Skill tool and follow it.

Project folder: <path>
Project state (read-only for you): <ORCHESTRA_DIR>\projects\<slug>\state.md
Your lead: <lead name> <lead session id, or "not started yet: your first TASK message tells you who it is">
First task: <"none: send READY if you know your lead, then end your turn and wait for a TASK message" | the task, in the TASK format from the protocol>
```

For a one-off, the orchestrator plays the lead's part. Put your own name and session id under "Your lead", and the task under "First task".

## Lead brief

```
You are the orchestra lead for project <slug>. Load the `orchestra-lead` skill with the Skill tool and follow it.

Project: <slug>: <one-line goal>
Folder: <path>
State file (yours from now on): <ORCHESTRA_DIR>\projects\<slug>\state.md
Inbox (the orchestrator's instructions, L-nnn): <ORCHESTRA_DIR>\projects\<slug>\lead-inbox.json. Read it only with inbox.ps1 -Inbox lead -Project <slug>, as the skill's "Your inbox" says.
Orchestrator: <your session id>
Workers: run them as background orchestra-worker-agent subagents, as the orchestra-lead skill says. <worker-pool path only: "Worker pool, idle and waiting for TASK messages: <name> <id>, <name> <id>, ...">
What the user wants, in their words where possible:
<request>

Decisions and context so far (beyond state.md):
<anything the lead needs that isn't in the file yet>

First step: <e.g. read the codebase, write the plan into state.md, then launch a subagent for each ready task>
```

## Planner brief

```
You are the orchestra planner for project <slug>. Load the `orchestra-planner` skill with the Skill tool and follow it.

Project: <slug>: <one-line goal>
Folder: <path>
Notes (yours): one file per planning thread in <ORCHESTRA_DIR>\projects\<slug>\plan\ <"new: create the folder" | "existing: pick up from it">
Inbox (your jobs, P-nnn): <ORCHESTRA_DIR>\projects\<slug>\planner-inbox.json, read with inbox.ps1 -Inbox planner -Project <slug>
Read-only context: projects\<slug>\directives.md (the compact digest; directives-log.md only for exact wording or history) and projects\<slug>\state.md
Orchestrator: <your session id>
Lead: <lead name> <lead session id> (don't message it; send PLAN notes to the orchestrator)

First jobs:
<numbered list>
```

## Troubleshooter brief

```
You are the orchestra troubleshooter for project <slug>. Load the `orchestra-troubleshooter` skill with the Skill tool and follow it.

Project: <slug>: <one-line goal>
Folder: <path>
Inbox (your jobs, X-nnn): <ORCHESTRA_DIR>\projects\<slug>\troubleshooter-inbox.json, read with inbox.ps1 -Inbox troubleshooter -Project <slug>
Read-only context: projects\<slug>\directives.md and projects\<slug>\state.md
Orchestrator: <your session id>
Lead: <lead name> <lead session id> (don't message it; report to the orchestrator)

First item: <X-nnn, or "none: end your turn and wait for a TROUBLESHOOT message">
```

## Escalation brief

The user pastes this as the escalation session's first message. Fill it in for the user on the queue card.

```
You are the orchestra escalation session for project <slug>. Load the `orchestra-escalation` skill with the Skill tool and follow it.
Project: <slug>: <one-line goal>
Folder: <path>
Inbox (your jobs, E-nnn): <ORCHESTRA_DIR>\projects\<slug>\escalation-inbox.json, read with inbox.ps1 -Inbox escalation -Project <slug>
Read-only context: projects\<slug>\directives.md and projects\<slug>\state.md
Orchestrator: <orchestrator session id>
First item: none: send the orchestrator "READY: escalation-<slug> <your session id>", then end your turn and wait for an ESCALATE or HEALTHCHECK message.
```

Every later message to it starts with the item line and carries `Load the orchestra-escalation skill with the Skill tool and follow it.`, because its context is cleared after each item.

## Status agent brief

You start it yourself, on a turn the user typed (see the orchestrator skill, **Status agent**). The background line for it: `Part of the user's orchestra. This session is the orchestra's status agent: the user comes here for updates. Shared state is in <ORCHESTRA_DIR>; the rules every role follows are in $HOME\.claude\skills\orchestrator\references\protocol.md.`

Its working folder needs `status\CLAUDE.md` first, so the skill loads again after it clears itself. Create it with the Write tool if it's missing:

```
You are this orchestra's status agent: the user comes here for updates. Load the `orchestra-status` skill with the Skill tool and follow it, before you answer anything.

Other orchestra roles: don't open files in this folder; read them with `status.ps1`.
```

The brief:

```
You are the orchestra status agent for this orchestrator. Load the `orchestra-status` skill with the Skill tool and follow it.
Orchestra folder: <ORCHESTRA_DIR> (your working folder is its status\ folder)
Projects: <slug>: <project folder>; <GitHub owner/repo> (one line per project this orchestrator runs)
Orchestrator: <your session id> (send it only USER via status: relays)
Script roots: status.ps1 -Root <ORCHESTRA_DIR>; inbox.ps1 -Root <ORCHESTRA_DIR>\projects; queue.ps1 -Root <ORCHESTRA_DIR>
user-asks.md: <"exists: keep its format and entries" | "new: build it from list -AskedBy user and the archives">
First step: run On load, then end your turn with the ready line. Speak again only when the user types to you.
```

## Dispatch briefs (subagent mode)

The Agent tool's `prompt`, one item per launch. Launch with `subagent_type` set to the role's agent and `run_in_background: true`. Don't set `model`, `effort` or `isolation`. The brief must stand alone: the subagent sees none of your conversation.

Planner (`subagent_type: "orchestra-planner"`):

```
P-<nnn> <TYPE> <slug>: <title>
Read the item with: & "$HOME\.claude\skills\orchestrator\scripts\inbox.ps1" -Inbox planner -Project <slug> show -Id P-<nnn>
Project folder: <path>
Your thread file: <ORCHESTRA_DIR>\projects\<slug>\plan\<thread>.md <"existing" | "new: create it"> (write only this one; prune it before you report)
Other planners running: <P-ids and their threads, or "none">
Orchestrator session id (owner for any queue card you file): <your session id>
Context the item doesn't hold: <the user's words or links not in the item, or "none">
<Resumed: an earlier run of this item was interrupted; check for the p-<nnn> worktree, its docs/p-<nnn>-* branch and PR, and any backlog edits or queue cards before starting.>
```

Troubleshooter (`subagent_type: "orchestra-troubleshooter"`). Facts and links only, never your theory of the problem:

```
X-<nnn> <TYPE> <slug> <#n, or for an ASK with no story: the question in one line>
Read the item with: & "$HOME\.claude\skills\orchestrator\scripts\inbox.ps1" -Inbox troubleshooter -Project <slug> show -Id X-<nnn>
Project folder: <path>
Story: <issue URL>. Branch and PR: <links, or "see the story">. (ASK: the evidence to start from instead: run ids, paths, links, or "none")
<Resumed: an earlier run of this item was interrupted; check the story for an existing Diagnosis comment for X-<nnn> and remove any leftover x-<nnn> worktree before starting.>
```

Leave out the `Resumed:` line on a first launch.
