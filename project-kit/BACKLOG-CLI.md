# The backlog CLI contract

The orchestra skills never talk to an issue tracker directly for writes. They call `<backlog-tool> <verb>`, and each project supplies a small command-line tool that implements these verbs against its tracker (GitHub Issues, Jira, Linear, a Markdown file, anything). This file is the contract: the verbs, their flags, the validation they must do, and what they print. It holds no implementation.

Name the tool whatever you like (`python scripts/work.py`, `./bin/backlog`, `npx backlog`) and write the exact invocation into your WORK.md, so every role can expand `<backlog-tool>`.

## Who calls what

| Verb | Called by | Where in the skills |
|---|---|---|
| `ready` | lead (filling worker slots), escalation (health check) | orchestra-lead "The loop"; orchestra-escalation "HEALTHCHECK" |
| `start` | worker or lead (claiming a story) | WORK.md "Picking up a story"; codex lead "Claim through the project backlog workflow" |
| `new` | planner (new directions), lead (findings in its own work: bugs, flakes, follow-ups) | orchestra-planner "What you may change"; orchestra-lead "Your inbox" |
| `set <n> --comment-file` | lead (attempt logs), troubleshooter and escalation (Diagnosis comments), anyone (handoffs) | orchestra-lead "Stuck stories"; orchestra-troubleshooter step 6; orchestra-escalation step 5 |
| `set <n> --status needs-refinement --comment` | lead (parking at the time box) | orchestra-lead "Stuck stories" |
| `set <n> --status ready --comment` | a worker giving up a claim | WORK.md "Changing a story" |
| `show <n> --comments` (optional) | troubleshooter, escalation (reading the attempt chain) | The skills call `gh issue view <n> --comments` today. Provide `show` if your tracker is not GitHub, and say in AGENTS.md that it replaces `gh issue view`. |

Story numbers appear in the skills as `#<n>`. If your tracker uses keys (`WEB-142`), the tool accepts the key wherever `<n>` appears, and your AGENTS.md says "`#<n>` means a tracker key here".

## Common rules for every verb

- **Exit codes.** 0 on success. Non-zero on any failure, with one line on stderr that says what was wrong and how to fix it. Never a stack trace for a user error.
- **All or nothing.** Check every input before the first write. A refused `new` creates nothing; a refused `set` changes nothing.
- **Idempotent where it can be.** `start` on a story already in progress by the same session says so and exits 0. `new` with a title that matches an open story prints the existing one with `(already open)`.
- **UTF-8 in, BOM stripped.** Every `--*-file` flag reads UTF-8 and strips a leading BOM (PowerShell 5.1 writes one).
- **No secrets on screen.** The tool reads its tracker token from the environment or the platform's credential store, and never prints it, even in errors.
- **Plain text out.** Output is for agents to read in a terminal: short lines, no colour codes, no tables wider than 120 characters. An optional `--json` flag is welcome but not required.
- **Prefer the tracker's plain REST API.** Some sandboxes (cloud sessions, CI runners) block GraphQL or browser-style auth. If a secondary feature (a board sync) needs something else, it degrades to a one-line `(board not synced: <why>)` and the verb still succeeds.

## The story body

A story is ready to start only when its body has, in this order:

```markdown
## Goal
## Context
## Scope
- **Touches:** <files and folders it will change>
- **Difficulty:** routine | hard
- **Out of scope:** <optional>
## Done when
- <at least one checkable item>
## Notes
```

Validation for `ready` status (on `new --status ready` and `set --status ready`):
- every heading above is present, as a line of its own
- a `**Touches:**` line with non-empty text after it
- a `**Difficulty:**` line whose value is one of the classes your WORK.md defines (default `routine`, `hard`)
- `## Done when` has at least one non-empty list item

The refusal names every missing piece in one message, for example:
`#142 can't be ready: missing a **Difficulty:** line; ## Done when has no items`.

A story without these may still be filed with status `needs-refinement`.

## Statuses

| Status | Meaning |
|---|---|
| `needs-refinement` | Too thin to start, or parked. Not picked up. |
| `ready` | Written up. Startable once every blocker is closed. |
| `in-progress` | Claimed. The claiming comment names who. |
| closed | Done. Normally closed by the merge that names it (`Closes #<n>` or your tracker's equivalent). |

"Blocked" is derived, not set: a `ready` story with an open blocker.

## Verbs

### `ready`

```
<backlog-tool> ready
```

Lists what can start now and what is already in progress, so the caller can pick work whose Touches don't overlap.

Selects open stories that are `ready`, owned by agents (not a human-only owner), with every blocker closed. Stories with a priority marker your project defines (for example `priority:blocker` for a red mainline) sort first; then by the tracker's own rank, or by number.

Output:

```
Ready to start:
  #142 Search results under 500 ms  size:S  [epic #120]
      touches: app/search/, app/db/indexes.sql
      difficulty: hard
  #150 Fix date format on invoices  size:S  [epic #121]  [priority:blocker]
      touches: app/invoices/format.py
      difficulty: routine
In progress:
  #139 Rate limit the login form  (worker-3)
      touches: app/auth/
```

Each empty section prints `  (none)`.

### `start`

```
<backlog-tool> start <n> "<who>"
```

Claims a story: status `ready` becomes `in-progress`, and a comment `Started by <who>.` is posted. `<who>` is the session or agent name.

- Refuses a story that isn't `ready`, has an open blocker, or belongs to a human-only owner.
- Prints `#<n> is in progress (<who>).`

### `new`

```
<backlog-tool> new "<title>" --epic <n> --owner agent|<human> --size S|M|L --area <area> --body <file> [--status needs-refinement|ready] [--blocked-by 15,20] [--priority <marker>]
```

Files one story under an epic, labels it, links its blockers.

- Required: `--epic`, `--owner`, `--size`, `--area`, `--body`. Allowed values for owner, size and area come from your WORK.md; unknown values are refused with the list of allowed ones.
- `--status` defaults to `needs-refinement`. `ready` runs the body validation above.
- If the epic is full (GitHub caps sub-issues at 100), follow a `Continued in #<n>.` line in the epic's body; refuse with that explanation if there is none.
- Prints `#<n> <title>` and the URL on the next line, or `#<n> <title> (already open)` for a duplicate title.

### `set`

```
<backlog-tool> set <n> [--status needs-refinement|ready|in-progress] [--owner ...] [--size ...] [--area ...] [--epic <n>] [--block 15,20] [--unblock 15] [--comment "<text>" | --comment-file <file>]
```

Changes one story. Any combination of flags; `--comment` and `--comment-file` are mutually exclusive.

- `--status ready` runs the body validation.
- `--comment-file` posts the file's contents as one comment, Markdown, several lines. Attempt logs, Diagnosis comments and handoffs all use it, because inline quoting breaks in PowerShell 5.1.
- Prints `#<n>: <what changed, comma-separated>`, or `#<n>: no changes`.

### Optional verbs

| Verb | Does |
|---|---|
| `show <n> [--comments]` | Prints the story body, labels, blockers and, with `--comments`, every comment in order with author and time. Needed when the tracker is not GitHub (the skills read with `gh issue view`). |
| `pr --title <t> --head <branch> --body-file <file> [--base <b>]` | Opens a PR over REST and prints its URL. Refuses a body that doesn't link the story. Only if your team's PR process allows agents to open PRs this way. |
| `sync` | Updates a board view from the issues. Labels are the source of truth; the board is derived. |

## Mapping notes: GitHub Issues

- **Statuses, owner, size, area, priority:** labels with a prefix (`status:ready`, `owner:agent`, `size:S`, `area:search`, `priority:blocker`). Create them once (see the kit README).
- **Epics:** issues labelled `type:epic`, with stories attached as sub-issues (REST `.../issues/<epic>/sub_issues`). Without sub-issues, a `Epic: #<n>` line in the story body works.
- **Blockers:** GitHub's issue dependencies ("blocked by"). Without them, a `Blocked by: #15, #20` line in the body that `ready` parses.
- **Closing:** a PR body with `Closes #<n>` closes the story when it merges into the default branch. Only the default branch does this.
- **Comments:** `POST /repos/<owner>/<repo>/issues/<n>/comments` with the body as Markdown.
- **Auth:** the `gh` CLI's login (`gh api ...`) is the easiest route and keeps the token out of the tool.

## Mapping notes: Jira

- **Keys, not numbers.** `<n>` is a key like `WEB-142`. Tell agents in AGENTS.md that `#<n>` in the skills means a key.
- **Statuses:** map onto your existing workflow. Don't add statuses your company's Jira admin owns. A typical map: `needs-refinement` = Backlog or To Refine, `ready` = Selected for Development or Ready, `in-progress` = In Progress, closed = Done. `set --status` performs the matching transition (`POST /rest/api/<v>/issue/<key>/transitions`) and refuses when the transition isn't allowed from the current status, naming the allowed ones.
- **Touches and Difficulty:** keep them in the description (the validation reads them there), or in custom fields if your admins provide them. Labels (`difficulty-hard`) work as a fallback.
- **Owner, size, area:** labels or components; size can map to story points if the team already uses them (S = 1-2, M = 3-5, L = 8+, as an example; use your team's scale).
- **Epics:** the Epic Link or parent field. Blockers: issue links of type "is blocked by".
- **Comments:** Jira Cloud's v3 API takes Atlassian Document Format, not Markdown; v2 takes wiki markup. Convert the file's Markdown, or post through v2, so attempt logs stay readable.
- **Closing:** Jira doesn't read `Closes #<n>`. Use whatever your team already uses to link PRs to tickets (the key in the branch name or PR title, smart commits, or a manual transition after merge) and write it into AGENTS.md "Merge and deploy".
- **Reads:** provide `show <key> --comments`, since the skills' `gh issue view` won't work.
- **Auth:** an API token in an environment variable or the OS credential store. The tool never prints it.
