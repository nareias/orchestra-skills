# Project kit

Everything a repo needs to run under the orchestra, beyond the role skills themselves: templates for the context files, the backlog tool's contract, the practices behind them, a worked example, and reference copies of the hooks and tests that keep them honest.

The kit has one rule about pipelines: **it never imposes one.** Merging, CI, promotion and deploy belong to your team. AGENTS.md gets a "Merge and deploy" section that *describes* the process you already have, and every skill defers to it. If you have no pipeline yet, `recommended-practices.md` section 12 has specs you can build from; skip them otherwise.

| Path | What it is |
|---|---|
| [`templates/repo/`](templates/repo/) | Files that go into the repo: AGENTS.md, CLAUDE.md, WORK.md, DIRECTIVES.md, story difficulty, orchestra guide. |
| [`templates/orchestra/`](templates/orchestra/) | Files that go into the orchestra state folder: registry, directives digest and log, crons, health checks, settings notes, the usage-log schema. |
| [`BACKLOG-CLI.md`](BACKLOG-CLI.md) | The contract your backlog tool implements: verbs, flags, validation, output, GitHub and Jira mapping. |
| [`recommended-practices.md`](recommended-practices.md) | Each planning and execution practice, with the incident that made it a rule. Optional pipeline specs at the end. |
| [`example/`](example/) | A worked example on a fictional web app: a story, its attempt log, a Diagnosis, a handoff, a directive. |
| [`reference/`](reference/) | Copy-ready hooks, guardrail tests, harness tips, and an optional changelog stamp. |

## Fastest path: run the adopter

The `orchestra-adopt` skill (agent `orchestra-adopter`) does the survey for you. It reads your repo without changing it, maps it onto the checklist below with file:line evidence, describes your existing merge and deploy process as it is, and writes a report plus draft files with `TODO(owner)` markers to a folder outside the repo.

Claude Code, from any session:

```text
Use the orchestra-adopter agent.
Target repo: <absolute path to your checkout>
Output folder: <absolute path outside the repo>
Orchestra folder: <ORCHESTRA_DIR, if you already run the orchestra>
Kit folder: <path to this project-kit folder, if not installed under the skill>
```

Codex: `$orchestra-adopt` with the same inputs.

Then:

1. Read `adoption-report.md`, starting with **Merge and deploy, as it is**. Correct anything it got wrong.
2. Answer the questions at the end of the report. Most are about how agents fit into your existing pipeline: where they read CI results, whether they may merge, what evidence a PR needs.
3. Edit the drafts: resolve every `TODO(owner)`.
4. Commit the repo files (`drafts/repo/`) **through your normal contribution process**: a branch, a PR, your reviews and checks. The adopter never does this for you.
5. Copy the orchestra files (`drafts/orchestra/`) into your orchestra state folder, and register the project (below).
6. Start the orchestrator (`/orchestrator`) and ask it to start a lead on the project.

The rest of this file is the checklist the adopter works from, for doing it by hand or checking its work.

## The checklist

Slot ids match the adopter's report.

### Repo files

These live in the repo and go through your normal review process. Every harness reads them.

| Slot | File | From | Notes |
|---|---|---|---|
| R1 | `AGENTS.md` | `templates/repo/AGENTS.md.template` | The single source of repo rules for Claude Code and Codex. Must have "## Work tracking", "## Merge and deploy" and "## Claude Code and Codex both work here". If you already have one, add the missing sections rather than replacing it. |
| R2 | `CLAUDE.md` | `templates/repo/CLAUDE.md.template` | First line `@AGENTS.md`, then only notes that need Claude Code features. |
| R3 | `WORK.md` | `templates/repo/WORK.md.template` | Story format, labels, routing table, picking up, handoff, attempt log, stuck rule, flakes. Its merge section points at AGENTS.md. |
| R4 | `DIRECTIVES.md` | `templates/repo/DIRECTIVES.md.template` | The owner's standing rules every agent must see. Overrides older text in other docs. |
| R5 | `docs/story-difficulty.md` | `templates/repo/story-difficulty.md.template` | Dated entries naming kinds of work that are always `hard`. |
| R6 | `docs/orchestra-guide.md` | `templates/repo/orchestra-guide.md.template` | Roles per harness, shared state, Claude-only items and their Codex equivalents. The Codex skills read it as "the project's orchestra guide". |
| R7 | Backlog tool | `BACKLOG-CLI.md` | Your implementation of `ready`, `start`, `new`, `set`, and `show` if the tracker isn't GitHub. AGENTS.md says the exact command; the skills call it `<backlog-tool>`. |
| R8 | Story validation | `BACKLOG-CLI.md`, "Story body validation" | `ready` refuses a story without Touches, Difficulty and a Done-when item. |
| R10 | Story template | your tracker | The tracker's story template has Goal, Context, Scope (with Touches and Difficulty), Done when, Notes. |
| R14 | Plan docs | your own | A roadmap or plan the planner keeps; `docs/log/` for the planner's daily log. |
| R15 | Other-harness launchers | `launchers/` (`codex_task.py`, `claude_task.py`, `hooks/pre-push`) | Optional. Lets a lead run a story on the other harness as a worker subagent. Copy or reference the folder; set base, backlog command and notes in `.orchestra/launchers.json`; see `launchers/README.md`. |

Paths other than AGENTS.md and CLAUDE.md are suggestions. Wherever they go, AGENTS.md links them.

### Tracker labels or fields (R9)

Create these in your tracker, or map them onto what it already has. On Jira, statuses are workflow transitions and the rest are labels, components or custom fields; `BACKLOG-CLI.md` has the mapping notes.

| Group | Values |
|---|---|
| Type | `type:epic`, `type:story` |
| Owner | `owner:agent`, `owner:<human>` (one per person who takes manual steps) |
| Status | `status:needs-refinement` (too thin, or parked), `status:ready`, `status:in-progress` |
| Priority | `priority:blocker` (takes the next free worker slot) |
| Size | `size:S`, `size:M`, `size:L` |
| Area | `area:<part>`, one per rough part of the codebase |

Before tracker edits, check them with whoever owns the tracker's configuration: on a company tracker, labels and workflows may be shared with other teams.

### Hooks and tests (R11, R12)

| What | From | Enable |
|---|---|---|
| BOM-stripping pre-commit hook | `reference/hooks/` | Copy to e.g. `scripts/hooks/`, then once per clone: `git config core.hooksPath scripts/hooks`. Say so in AGENTS.md "Practical notes". Only needed if anyone commits from Windows PowerShell 5.1. If your repo already uses a hook manager (pre-commit, husky, lefthook), add the script as one of its hooks instead of changing `core.hooksPath`. |
| AGENTS.md / CLAUDE.md sync test | `reference/test_agents_md_sync.py` | Copy into your test folder; edit KEY_HEADINGS. |
| BOM and windowless-process tests | `reference/test_repo_hygiene.py` | Copy; set the wrapper path, or delete the windowless test if you don't run on Windows. |
| Test commands (R13) | your own | AGENTS.md says the exact commands for the full suite, a focused test, and a docs-only change. |

The tests run in your existing CI or test command. Adding them is a normal PR through your process.

### Merge and deploy (M1-M9)

Fill the "Merge and deploy" section of AGENTS.md by **describing what your team does today**: protected branches, who may merge, what's required before merge, where CI results appear and how an agent reads them, the merge method, what happens after merge, hotfixes, versions, flaky tests, and what agents never do. The template has a bullet for each. Don't change your pipeline to fit the kit.

Things the skills assume, which you settle in that section:

- **Where workers read CI results** from the command line. If they can't, workers can't verify their own PRs; say what they use instead.
- **Who merges.** If only humans may merge, say so: the lead marks a PR ready and hands it over, and a story is met when a human merges it.
- **What evidence a PR needs** before review or merge.

### Orchestra state files

These live in the orchestra state folder (`<ORCHESTRA_DIR>`, default `~\Documents\orchestra`) on the machine that runs the orchestra. They're never committed to the project repo.

| Slot | File | From | Who writes it |
|---|---|---|---|
| O1 | `registry.md` | `templates/orchestra/registry.md.template` | The orchestrator. One per orchestra folder; a block per project. |
| O2 | `projects/<slug>/directives.md`, `directives-log.md` | `templates/orchestra/directives*.md.template` | The orchestrator. |
| O3 | `projects/<slug>/state.md` | `claude/skills/orchestrator/references/state-template.md` | The lead creates it on its first run. Give it the "How work lands" line from your Merge and deploy section. |
| O4 | `projects/<slug>/crons.md` | `templates/orchestra/crons.md.template` | The orchestrator. |
| O5 | `projects/<slug>/health-checks.md` | `templates/orchestra/health-checks.md.template` | The orchestrator. Fill the expiring-credentials table (names and dates only). |
| O6 | `projects/<slug>/usage-log.jsonl` | `templates/orchestra/usage-log.schema.md` | The lead, on its first launch. Nothing to create up front. |
| O7 | `settings-notes.md` | `templates/orchestra/settings-notes.md.template` | You, from your real settings, without secrets. |

The rest of the folder (`queue/`, the inboxes, `plan.md`, `briefed.md`, `relay.md`, `slots.json`, `health/`) is created by the roles as they run.

### Register the project

In `<ORCHESTRA_DIR>/registry.md`, add a row to **Projects** (slug, absolute checkout path, status `planning`) and a `### <slug> roles` block naming the backlog tool's exact command and the worker cap. Leave the lead column empty: the orchestrator fills it when it starts the lead. Or tell the orchestrator "register <slug> at <path>" and let it write the row.

## Doing it by hand

1. Copy the repo templates, fill every `<placeholder>`, delete the guidance comments. Write "Merge and deploy" from your team's real process.
2. Implement or adapt the backlog tool to `BACKLOG-CLI.md`.
3. Add the tracker labels or fields, and the story template.
4. Add the hooks and tests you need.
5. Land all of it through your normal PR process.
6. Create the orchestra files and register the project.
7. Read `recommended-practices.md` with the owner, and record any practice you adopt or reject as a directive.
8. Start the orchestrator.
