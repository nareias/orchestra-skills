# Launchers: workers in another harness

`codex_task.py`, `claude_task.py` and `agy_task.py` let an orchestra lead in one harness run a story on another harness as a **worker subagent**: one story per run, headless and hidden, in its own git worktree. The run's final message is its report, in the same format as the `orchestra-worker-agent` report (first line `DONE`, `BLOCKED`, `FAILED` or `QUESTION`). Follow-ups are `resume` turns of the same session. There is no cross-session messaging and no lingering session.

Use one to spread work across subscriptions. A Claude lead launches `codex_task.py`; a Codex lead launches `claude_task.py`; either can launch `agy_task.py`, which runs the story on Google's Antigravity CLI (`agy`). The Codex and Claude scripts take the same subcommands and options, described first; `agy_task.py` differs in a few places and has [its own section](#the-antigravity-launcher-agy_taskpy). Python 3.9+, standard library only.

```powershell
python launchers\codex_task.py  start  --story 42 --brief task.md --branch feat/x [--difficulty routine|hard] [--model M] [--effort E]
python launchers\codex_task.py  status [--story 42] [--json]
python launchers\codex_task.py  report --story 42          # prints the final message (the report)
python launchers\codex_task.py  resume --story 42 --message followup.md
python launchers\codex_task.py  usage
python launchers\codex_task.py  stop   --story 42
```

`start` and `resume` stay in the foreground until the worker ends, so run them as a background command (PowerShell `run_in_background`, or `Start-Process -WindowStyle Hidden` with redirected output) and read the report when it finishes. Exit code 0 means the harness exited cleanly, not that the story is done: read the report's first line.

## What the Codex and Claude launchers run

| | Command (brief on stdin) | Session id for resume |
|---|---|---|
| Codex | `codex --approve-for-me -s workspace-write -c sandbox_workspace_write.network_access=true -c sandbox_workspace_write.writable_roots=[...] -C <worktree> exec --json -o last-message.md -` | the `thread.started` event, `exec resume <id>` |
| Claude Code | `claude -p --output-format stream-json --verbose --permission-mode auto --add-dir <roots>` | the `session_id` of the stream, `--resume <id>` |

Both refuse to start with a bypass flag (`--dangerously-bypass-approvals-and-sandbox`, `--dangerously-skip-permissions`, `danger-full-access`, `bypassPermissions`). On Windows every process is started with `CREATE_NO_WINDOW`.

A refused step makes the worker report `BLOCKED` with the exact command and refusal. The lead resolves it the way it does for a native worker: widen the run (`--add-dir`, `--extra`), change the approach, or answer, then `resume`. Only what the lead cannot settle goes to the user.

## Where things live

Defaults, under the main checkout and kept out of `git status` through `.git/info/exclude`:
- `.orchestra/runs/<harness>-<story>-<utc stamp>/`: `brief.md`, `events.jsonl`, `stderr.log`, `last-message.md`, `status.json`, `hooks/`. Never commit or upload these. (`<harness>` is `codex`, `claude` or `agy`; an agy run keeps a few different files, listed in its section.)
- `.orchestra/worktrees/<harness>-<story>/`: the worker's worktree, on the branch you name (cut from `--base`, default `origin/main`; an already pushed branch is continued).

## Config

Optional `.orchestra/launchers.json` in the repo (or `--config-file`). All keys are optional:

```json
{
  "base": "origin/main",
  "runs_dir": "D:/orchestra-runs",
  "worktrees_dir": "D:/orchestra-worktrees",
  "backlog_cmd": "python scripts/work.py",
  "protected_branches": ["main", "prod"],
  "extra_writable": ["D:/shared-cache"],
  "hooks_path": "scripts/hooks",
  "worker_notes": ["Run the unit tests with `pytest -q` before the PR."],
  "agy_models": {"routine": "<agy model id>", "hard": "<agy model id>"}
}
```

`backlog_cmd` and `worker_notes` go into the wrapped brief. `hooks_path` is the repo's own hooks folder when it is not in `core.hooksPath`. `extra_writable` is for the Codex and Claude launchers only; `agy_models` is for `agy_task.py` only.

## Guards (light on purpose)

- Auto-approve stays on; the harness's sandbox or permission checks stay on.
- **Worktree only.** The launcher refuses to run unless the worker's directory is a linked git worktree, never the main checkout.
- **`hooks/pre-push`** refuses force-pushes (the remote tip is not an ancestor of what is pushed), deleting a protected branch, and any push to a protected branch (`main`, `prod` by default). The launcher gives each run a hooks folder in its run directory and points git at it through environment variables (`GIT_CONFIG_*`), so the shared repo config and the main checkout are untouched. The repo's own hooks (pre-commit and others) keep running through shims, and its own `pre-push` runs after the guard. `--allow-protected-push` is the explicit opt-in for automated promotion: it lets fast-forward pushes to protected branches through, and force-pushes stay refused.
- No review gates: the lead reviews the branch as it does for any worker.
- Hosted branch protection may be unavailable on free private repos, so these local hooks are the guard. The hook only guards the run's own git; it is not a security boundary against a worker that rewrites its environment.

## The Antigravity launcher (`agy_task.py`)

Runs one story on Google's Antigravity CLI (`agy`), for a lead in any harness. Same idea as the other two: one story per run, hidden, in its own worktree, the final message is the report, follow-ups are `resume` turns.

```powershell
python launchers\agy_task.py start  --story 42 --brief task.md --branch feat/x [--base origin/main] [--difficulty routine|hard] [--model M] [--timeout-min N]
python launchers\agy_task.py status [--story 42] [--json]
python launchers\agy_task.py report --story 42          # the report, then tokens, quota and permission requests per turn
python launchers\agy_task.py wait   --story 42 [--timeout-min N]   # wait for a running turn, e.g. after the lead restarted
python launchers\agy_task.py resume --story 42 --message followup.md [--timeout-min N]
python launchers\agy_task.py usage  [--json]            # the Gemini 5-hour and weekly windows, and whether `start` would refuse
python launchers\agy_task.py stop   --story 42
```

`--repo` and `--config-file` go before the subcommand, as for the other launchers. `start`, `resume` and `wait` stay in the foreground until the turn ends and then print the report, so run them as a background command. Exit code 0 means the report's first line is `DONE`; 1 means anything else (`BLOCKED`, `FAILED`, `QUESTION`, a timeout or a stop); 2 is a launcher refusal; 3 is the quota floor.

**What it runs.** `agy acp`, the Agent Client Protocol (JSON-RPC on stdio): `initialize`, `session/new` with the worktree as cwd (`session/load` on a resume, and a new session carrying the last report if the old one cannot be reopened), `session/set_model`, `session/set_mode` `auto`, then `session/prompt` with the wrapped brief. If agy does not offer `auto` mode, or refuses the model, the run ends `FAILED` before any prompt is sent. The launcher refuses to pass agy `--sandbox`, `--settings`, `-p`/`--print`/`--prompt`, `-i`, any `--dangerously...` flag and the bypass flags the other launchers refuse. The agy executable is `AGY_EXE`, else `%LOCALAPPDATA%\agy\bin\agy.exe`, else `agy` on `PATH`. The launcher only calls the CLI and never reads agy's login files.

On Windows the turn is owned by a hidden runner (windowless Python started through WMI), outside the lead app's process tree, so a run survives a restart of the lead's app; `wait` picks it up again. Elsewhere, or if the WMI start fails, the turn runs inside the `start`/`resume` command and a warning says so. Every process is started with `CREATE_NO_WINDOW`.

**Models.** `--difficulty routine` runs `gemini-4-hydrogen-high` and `hard` runs `gemini-4-neon-high`; no difficulty means routine's. Override the table with the config key `agy_models`, or one run with `--model`. A resume keeps the model of the run. There is no `--effort`: the effort is part of the agy model id.

**Quota floor.** `start` and `resume` read `agy usage --json` first. Under 20% left on the Gemini weekly or 5-hour window they refuse with exit 3, before any worktree or run folder exists, and print one line:

```
AGY_QUOTA_LOW <5h|weekly> <pct>% left at <local time>, resets <reset time>; story #<id> goes to another worker
```

The lead gives that story to another worker. A turn that fails because a window ran out ends `FAILED` with the same line, `AGY_QUOTA_OUT` in place of `AGY_QUOTA_LOW`. Each turn's quota before and after, and its token counts, are in `status.json` and `quota.jsonl`.

**Permission requests.** In auto mode agy still asks before some shell commands. The launcher answers each `session/request_permission` itself, from the Claude Code permission rules a Claude worker in that worktree would get: `permissions.allow` and `permissions.deny` in `~/.claude/settings.json` (or `$CLAUDE_CONFIG_DIR/settings.json`) and in the worktree's `.claude/settings.json` and `.claude/settings.local.json`, the `PowerShell(...)` and `Bash(...)` rules, in both the `prefix *` and `prefix:*` forms. In order:

1. **A built-in floor refuses**, whatever the rules say: any force or delete push (`--force`, `-f`, `--force-with-lease`, `--mirror`, `--delete`, `--prune`, a `+` refspec, a `:ref` delete), any push to a protected branch (`protected_branches`, default `main` and `prod`) or of all branches, refspec wildcards, and `gh pr merge`. Workers do not merge; the lead merges through the project's merge process.
2. **A deny rule refuses.** Deny rules are read generously (case-insensitive, quotes and git's global options seen through), so they refuse more, never less.
3. **An allow rule approves that one request**, with agy's `allow_once` option and never `allow_always`. Allow rules are read strictly. A bare `Bash` or `PowerShell` deny turns off that tool's allow rules.
4. **Anything else is refused.** So is a request that is not a shell command, one that would run outside the worktree, and any command line that cannot be read with confidence: `$variables`, `$(...)`, backticks, script blocks, here-strings, input redirection, or output redirection to a file outside the worktree. A compound command is split on `;`, `&&`, `||`, `|` and newlines, and every part must pass.

A refused request is answered `cancelled`, the turn is cancelled, and the run ends `BLOCKED` with the request and the reason quoted. Nobody approves on the user's behalf: the lead resolves it like any `BLOCKED` (change the approach, do that step itself, or have the user add a rule) and resumes. A project settings file that appears or changes after the run started keeps its deny rules but grants nothing, so the agent cannot approve itself. If a settings file exists but cannot be read, every request is refused. Every decision, with the rule or reason behind it, is in the turn's `permission_requests` in `status.json` and in `permissions.jsonl`.

**Guards.** The session's cwd must be `<worktrees folder>/agy-<story>` with links resolved, and a linked git worktree, never the main checkout. agy's git runs with the same per-run `hooks/pre-push` guard as the other launchers; there is no `--allow-protected-push`.

**Run record.** `.orchestra/runs/agy-<story>-<utc stamp>/` (or under `runs_dir`): `status.json`, `brief.md`, `message-<n>.md`, `acp.jsonl` (the raw ACP stream in both directions), `stderr.log`, `last-message.md` (the report; earlier turns' reports are kept as `last-message-<n>.md`), `quota.jsonl`, `permissions.jsonl`, `runner.log`, `hooks/`. The worktree is `.orchestra/worktrees/agy-<story>/` (or under `worktrees_dir`). Never commit or upload these.

**Known limits.**
- The quota check reads the Gemini group of `agy usage --json`. Models agy bills to another group are not gated, and the 20% floor is fixed.
- Permission answers need Claude Code settings to exist. With no allow rules, every command agy asks about ends the run `BLOCKED`. Commands agy runs without asking never reach the launcher: agy's own auto mode decides those.
- Only shell commands are decided. The launcher offers agy no file-system or terminal capabilities of its own, and passes no MCP servers.
- The command reader is strict on purpose, so harmless commands with variables or subexpressions are refused. The brief tells the worker to keep commands plain and to put long text in a body file.
- No `--add-dir`, `--extra`, `--effort` or `--allow-protected-push`.
- The brief assumes GitHub's `gh` for the PR and story comments; say otherwise in the TASK or `worker_notes` for another tracker.
- The survive-a-restart runner is Windows only.
- The pre-push hook and the permission answers guard an honest worker; they are not a security boundary.

## Tests

From the repo root:
- `python -m unittest launchers.test_launchers`: the Codex and Claude launchers and the pre-push guard.
- `python -m pytest launchers/tests -q`: `agy_task.py`, against a fake agy (`launchers/tests/fake_agy.py`). Needs pytest and git; spends no quota and never starts the real agy.
