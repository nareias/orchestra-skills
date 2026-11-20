# Launchers: workers in the other harness

`codex_task.py` and `claude_task.py` let an orchestra lead in one harness run a story on the other harness as a **worker subagent**: one story per run, headless and hidden, in its own git worktree. The run's final message is its report, in the same format as the `orchestra-worker-agent` report (first line `DONE`, `BLOCKED`, `FAILED` or `QUESTION`). Follow-ups are `resume` turns of the same session. There is no cross-session messaging and no lingering session.

Use one to spread work across subscriptions. A Claude lead launches `codex_task.py`; a Codex lead launches `claude_task.py`. Both scripts take the same subcommands and options. Python 3.9+, standard library only.

```powershell
python launchers\codex_task.py  start  --story 42 --brief task.md --branch feat/x [--difficulty routine|hard] [--model M] [--effort E]
python launchers\codex_task.py  status [--story 42] [--json]
python launchers\codex_task.py  report --story 42          # prints the final message (the report)
python launchers\codex_task.py  resume --story 42 --message followup.md
python launchers\codex_task.py  usage
python launchers\codex_task.py  stop   --story 42
```

`start` and `resume` stay in the foreground until the worker ends, so run them as a background command (PowerShell `run_in_background`, or `Start-Process -WindowStyle Hidden` with redirected output) and read the report when it finishes. Exit code 0 means the harness exited cleanly, not that the story is done: read the report's first line.

## What each launcher runs

| | Command (brief on stdin) | Session id for resume |
|---|---|---|
| Codex | `codex --approve-for-me -s workspace-write -c sandbox_workspace_write.network_access=true -c sandbox_workspace_write.writable_roots=[...] -C <worktree> exec --json -o last-message.md -` | the `thread.started` event, `exec resume <id>` |
| Claude Code | `claude -p --output-format stream-json --verbose --permission-mode auto --add-dir <roots>` | the `session_id` of the stream, `--resume <id>` |

Both refuse to start with a bypass flag (`--dangerously-bypass-approvals-and-sandbox`, `--dangerously-skip-permissions`, `danger-full-access`, `bypassPermissions`). On Windows every process is started with `CREATE_NO_WINDOW`.

A refused step makes the worker report `BLOCKED` with the exact command and refusal. The lead resolves it the way it does for a native worker: widen the run (`--add-dir`, `--extra`), change the approach, or answer, then `resume`. Only what the lead cannot settle goes to the user.

## Where things live

Defaults, under the main checkout and kept out of `git status` through `.git/info/exclude`:
- `.orchestra/runs/<harness>-<story>-<utc stamp>/`: `brief.md`, `events.jsonl`, `stderr.log`, `last-message.md`, `status.json`, `hooks/`. Never commit or upload these.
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
  "worker_notes": ["Run the unit tests with `pytest -q` before the PR."]
}
```

`backlog_cmd` and `worker_notes` go into the wrapped brief. `hooks_path` is the repo's own hooks folder when it is not in `core.hooksPath`.

## Guards (light on purpose)

- Auto-approve stays on; the harness's sandbox or permission checks stay on.
- **Worktree only.** The launcher refuses to run unless the worker's directory is a linked git worktree, never the main checkout.
- **`hooks/pre-push`** refuses force-pushes (the remote tip is not an ancestor of what is pushed), deleting a protected branch, and any push to a protected branch (`main`, `prod` by default). The launcher gives each run a hooks folder in its run directory and points git at it through environment variables (`GIT_CONFIG_*`), so the shared repo config and the main checkout are untouched. The repo's own hooks (pre-commit and others) keep running through shims, and its own `pre-push` runs after the guard. `--allow-protected-push` is the explicit opt-in for automated promotion: it lets fast-forward pushes to protected branches through, and force-pushes stay refused.
- No review gates: the lead reviews the branch as it does for any worker.
- Hosted branch protection may be unavailable on free private repos, so these local hooks are the guard. The hook only guards the run's own git; it is not a security boundary against a worker that rewrites its environment.

## Tests

`python -m unittest launchers.test_launchers` from the repo root.
