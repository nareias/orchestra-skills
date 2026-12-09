# Orchestra skills

A reusable set of role skills for running one or more software projects through a hierarchy of AI sessions, for Claude Code and Codex, with launchers for running workers on Codex, Claude Code or the Antigravity CLI. One orchestrator is the user's single interface. Each project gets a lead that plans and runs workers, and optionally a planner, a troubleshooter and an escalation session. Questions and manual tasks for the user go into a shared queue.

This repo is generalized from a setup in daily use. It is not a mirror: nothing here is synced from, or to, anyone's running copy.

## Prerequisites

- **Claude Code in the Claude desktop app.** The skills call its session-management MCP tools, such as `mcp__ccd_session__start_session` and `mcp__ccd_session_mgmt__get_session`, to start and track sessions.
- **Codex** (optional), for the Codex skills in `codex/skills/` and the `codex_task.py` launcher.
- **Antigravity CLI (`agy`)** (optional), for the `agy_task.py` launcher.
- **Windows with PowerShell 5.1** for the helper scripts (`queue.ps1`, `inbox.ps1`, `planner-inbox.ps1`, `status.ps1`).
- **Model ids** are pinned in [`claude/skills/orchestrator/references/briefs.md`](claude/skills/orchestrator/references/briefs.md), and the subagent definitions in `claude/agents/` set their own. Change them there to match the models you have.
- **gh CLI**, if your backlog is GitHub issues: `project-kit/BACKLOG-CLI.md` maps the backlog contract onto it.

## Roles

| Role | What it does |
|---|---|
| `orchestrator` | The user's interface. Starts and tracks leads, relays decisions, keeps the registry, queue and inboxes. Never builds. |
| `orchestra-lead` | Runs one project: reads the state, plans, launches workers (as background subagents by default), reviews and integrates their work, filters questions for the user, reports to the orchestrator. |
| `orchestra-worker` | Does one scoped task on a branch, verifies it, reports `DONE`, `BLOCKED`, `FAILED` or `QUESTION`. `claude/agents/orchestra-worker-agent.md` is the subagent form a lead launches per story. |
| `orchestra-planner` | Keeps the project's long-term plan, docs and backlog coherent, works out what each user decision implies, sends planning notes. Never builds. |
| `orchestra-troubleshooter` | Fresh second opinion on a stuck story: reads the story, attempt log and evidence, posts one diagnosis with one verdict. Never builds. |
| `orchestra-escalation` | One long-running higher-model session per project for deeper diagnoses and a weekly health check. Never builds. |
| `orchestra-status` | One quiet, mostly read-only session per orchestrator that the user goes to for updates. Says what changed since the last update, lists the user's own asks with their status, and passes requests to the orchestrator. Never starts or steers work. |
| `coordinator` | The level above the orchestrators, for several projects at once. Reads each orchestrator's `summary.md` digest, gives the user one view across projects, and hands cross-project decisions down as durable `C-nnn` items in each unit's `coordinator-inbox.json`. A coordinator can itself be a unit of a higher coordinator. |
| `orchestra-adopt` | Surveys an existing repo read-only before it joins the orchestra: maps it onto the project-kit checklist with evidence, describes its existing merge and deploy process as it is, and writes a report and draft context files outside the repo. `claude/agents/orchestra-adopter.md` is the subagent form. |

The planner and troubleshooter can run either as sessions or as one-shot subagents (`claude/agents/orchestra-planner.md`, `orchestra-troubleshooter.md`).

## Getting started on a new repo

1. **Install** the skills and agents (see Install below), including the project kit for the adopter.
2. **Run the adopter** on your repo: ask Claude Code to use the `orchestra-adopter` agent with the target repo path and an output folder outside the repo (Codex: `$orchestra-adopt`). It changes nothing in the repo.
3. **Review its drafts.** Read `adoption-report.md`, check its description of your merge and deploy process, answer its questions, and resolve every `TODO(owner)` in the drafts.
4. **Commit them through your normal process.** The repo files go in on a branch and PR, with your team's reviews and checks. The orchestra files go into your orchestra state folder, and the project gets a row in `registry.md`.
5. **Start the orchestrator** (`/orchestrator`) and ask it to start a lead on the project.

[`project-kit/README.md`](project-kit/README.md) has the full checklist, for doing it by hand or checking the adopter's work.

## Project kit

`project-kit/` holds what a repo needs beyond the skills. The kit describes and defers to your team's existing merge, CI and deploy process; it never imposes one.

- `templates/repo/`: AGENTS.md (with a "Merge and deploy" section that describes your pipeline), CLAUDE.md, WORK.md, DIRECTIVES.md, story difficulty and orchestra guide templates.
- `templates/orchestra/`: registry, directives digest and log, crons, health checks, settings notes, and the usage-log schema.
- `BACKLOG-CLI.md`: the contract for `<backlog-tool>` (`ready`, `start`, `new`, `set`, optional `show`), with GitHub and Jira mapping notes.
- `recommended-practices.md`: the planning and execution practices, each with the incident behind it, plus optional pipeline specs for projects that have none.
- `example/`: a worked example on a fictional web app.
- `reference/`: a BOM-stripping pre-commit hook, guardrail tests, harness tips, and an optional changelog stamp.

## Compaction tuning

Both harnesses include `compaction-tuning`, a skill for choosing compaction settings from recent agent usage. It groups sessions by role and model, measures cache use and interruptions, compares candidate windows, and estimates how much rework a wider window would need to prevent to pay off.

Ask an agent to use `$compaction-tuning` to compare settings for recent sessions. Its Python helper reads Claude Code logs directly and accepts normalized traces from other harnesses. The skill requires current pricing and an explicit reserve, and reports replay assumptions and sensitivity. See either skill's `references/method.md` for commands and the trace schema. The two skill folders are self-contained, identical copies. Keep them identical when updating them.

## Layout

- `claude/skills/` holds the Claude Code skills. `orchestrator/` also has `references/` (protocol, briefs, state and summary templates) and `scripts/` (`queue.ps1`, `inbox.ps1`, `planner-inbox.ps1`, `status.ps1`, Windows PowerShell 5.1).
- `claude/agents/` holds the subagent definitions.
- `codex/skills/` holds condensed Codex versions of the orchestrator, lead, planner, troubleshooter, worker and adopt roles.
- `project-kit/` holds the templates, backlog contract, practices, example and reference files for adopting a repo.
- `launchers/` holds `codex_task.py`, `claude_task.py` and `agy_task.py`, which let a lead run a story on another harness (Codex, Claude Code, or the Antigravity CLI) as a worker subagent, plus a pre-push guard hook. `agy_task.py` checks the agy quota before each launch and answers the agent's shell permission requests from your Claude Code allow and deny rules. See [`launchers/README.md`](launchers/README.md).

## Install

Claude Code, either copy or link (a directory junction on Windows):

```powershell
$repo = '<path to this repo>'
New-Item -ItemType Junction -Path "$HOME\.claude\skills\orchestrator" -Target "$repo\claude\skills\orchestrator"
# repeat for each folder in claude\skills, and for each file in claude\agents -> "$HOME\.claude\agents"
```

The adopter looks for the project kit at `$HOME\.claude\skills\orchestra-adopt\kit`. Link it there, or name the kit folder when you run the adopter:

```powershell
New-Item -ItemType Junction -Path "$HOME\.claude\skills\orchestra-adopt\kit" -Target "$repo\project-kit"
```

Codex: copy or link each folder in `codex/skills/` into your Codex skills directory (usually `~/.codex/skills/`).

Role instructions refer to the helpers as `$HOME\.claude\skills\orchestrator\scripts\...`, so keep that install location or adjust the paths.

## Configuration

- `ORCHESTRA_DIR`: the orchestra state folder. Defaults to `~\Documents\orchestra`. Docs call it `<ORCHESTRA_DIR>`.
- `ORCHESTRA_PROJECT`: default project slug for `inbox.ps1`. Otherwise pass `-Project <slug>`; there is no built-in default.
- `<PROJECT_DIR>`: a project's checkout, named in each brief.

State folder layout (created as you go):

```
<ORCHESTRA_DIR>/
  registry.md                   projects, role owners and modes
  settings-notes.md             harness permissions and settings in plain language, with Codex equivalents
  queue/                        Q-nnn questions and T-nnn tasks for the user (queue.ps1)
  projects/<slug>/
    state.md                    the lead's state file
    summary.md                  the orchestrator's digest for a coordinator, when there is one
    directives.md               the user's standing rules, a compact digest
    directives-log.md           the full history of those rules
    plan\                       the planner's notes, one file per thread
    lead-inbox.json  planner-inbox.json  troubleshooter-inbox.json  escalation-inbox.json
    coordinator-inbox.json      C-nnn items from a coordinator, worked by the orchestrator
    briefed.md                  what the user has been told
    crons.md                    the orchestrator's recurring session crons (their only durable record)
    health-checks.md  health/   the log of weekly health checks and expiring credentials; the reports
    usage-log.jsonl             plan usage at each worker launch and report (the lead)
    slots.json                  what each worker slot is doing, for a dashboard (the lead)
    relay.md                    messages the send cap held, for the orchestrator to forward
```

Templates for the files you create up front are in `project-kit/templates/orchestra/`.

## Project rules belong in the project

These skills hold the generic protocol only. A project's own rules (branching and merge policy, how its backlog works, what costs money, files nobody may edit, worker model routing) belong in that project's `AGENTS.md` and the files it links. Briefs point each role at them. The backlog is assumed to be an issue tracker with stories, and the skills call the project's tooling for it `<backlog-tool>`. `project-kit/` has templates for those files and the contract `<backlog-tool>` implements.

## Not included

Cost and usage reporting is project-specific (it depends on which paid platforms a project uses), so there is no spend skill here. Write one for your project if you need it.
