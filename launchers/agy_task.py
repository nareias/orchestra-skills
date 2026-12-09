"""Run one story on a headless Antigravity (agy) worker, for an orchestra lead in any harness.

    python launchers/agy_task.py [--repo <checkout>] [--config-file <json>] <subcommand>
        start  --story <id> --brief <file> --branch <name> [--base origin/main] [--difficulty routine|hard]
               [--model M] [--timeout-min N]
        status [--story <id>] [--json]
        report --story <id>
        wait   --story <id> [--timeout-min N]
        resume --story <id> --message <file> [--timeout-min N]
        usage  [--json]
        stop   --story <id>

Standard library only, plus the shared launcher code in orchestra_launch.py (config file, per-run git hooks). `--repo`
defaults to the main checkout of the git repo around the current directory.

`start` and `resume` check agy's Gemini quota, fetch origin, then launch a hidden runner and wait for its report. On
Windows the runner is a windowless Python started through WMI, outside the lead's process tree, so a run survives a
restart of the lead's app; elsewhere, or when WMI fails, the turn runs in this process. The lead runs `start`, `resume`
and `wait` as its own background command, never detached: the command's exit is what wakes the lead.

The runner drives `agy acp` (the Agent Client Protocol on stdio, one JSON-RPC message per line): `initialize`,
`session/new` with cwd = the story's worktree (or `session/load` on a resume), `session/set_model`, `session/set_mode`
`auto`, then `session/prompt` with the wrapped brief. Never `--sandbox`, agy allow rules,
`--dangerously-skip-permissions` or `agy -p`: `acp_command` refuses them.

Permission requests: a `session/request_permission` for a shell command is decided from the Claude Code rules a Claude
worker in that worktree gets, read at the time of the request: `permissions.allow` and `permissions.deny` in
`~/.claude/settings.json` (or `$CLAUDE_CONFIG_DIR/settings.json`) and the worktree's `.claude/settings.json` and
`.claude/settings.local.json`, their `PowerShell(...)` and `Bash(...)` rules in both the `prefix *` and `prefix:*`
forms. First a built-in floor refuses, whatever the rules say (rule `builtin-floor`): force or delete pushes in any
form, any push to a protected branch (`main` and `prod` unless the config names others), refspec wildcards, and
`gh pr merge`. Then a deny rule refuses; otherwise an allow rule approves that one request (`allow_once`, never
`allow_always`); otherwise it is refused. A compound command is split on `;`, `&&`, `||`, `|` and newlines and every
part must pass; anything not parsed with confidence (subexpressions, variables, backticks, script blocks,
here-strings, redirection outside the worktree) is refused. A refused request is answered `cancelled` and the run ends
BLOCKED with the request quoted; nobody approves on the user's behalf. Every decision, with the rule or reason behind
it, is in the turn's `permission_requests` in status.json and in permissions.jsonl.

Quota: below 20% remaining on the Gemini weekly or 5-hour window, `start` and `resume` refuse with exit 3 and print
one line for the lead to act on at once:
    AGY_QUOTA_LOW <5h|weekly> <pct>% left at <local time>, resets <reset time>; story #<id> goes to another worker
A run that fails because a window ran out ends FAILED with the same line, AGY_QUOTA_OUT in place of AGY_QUOTA_LOW.

Runs live under `<repo>/.orchestra/runs/agy-<story>-<utc stamp>/` (status.json, brief.md, message-<n>.md, acp.jsonl
the raw ACP stream in both directions, stderr.log, last-message.md the report, quota.jsonl, permissions.jsonl,
runner.log, hooks/); worktrees under `<repo>/.orchestra/worktrees/agy-<story>/`. Both folders can be moved with the
`runs_dir` and `worktrees_dir` keys of `.orchestra/launchers.json` (see README.md) and are kept out of `git status`
through `.git/info/exclude`. This script only calls the agy CLI and never reads agy's login files.
"""
from __future__ import annotations

import argparse
import base64
import functools
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import orchestra_launch as ol  # noqa: E402

# Difficulty -> agy model id. Override per project with the config key `agy_models`, per run with --model.
MODELS = {"routine": "gemini-4-hydrogen-high", "hard": "gemini-4-neon-high"}
DEFAULT_DIFFICULTY = "routine"
MODE = "auto"
QUOTA_GATE = 0.20
DEFAULT_TIMEOUT_MIN = 240
EXIT_QUOTA = 3
FORBIDDEN = ("--dangerously-skip-permissions", "--sandbox", "-p", "--print", "--prompt", "--settings",
             "--prompt-interactive", "-i")
RESULT_RE = re.compile(r"^\s*[*_#>\s]*(DONE|BLOCKED|FAILED|QUESTION)\b")
QUOTA_RE = re.compile(r"quota|RESOURCE_EXHAUSTED|exhausted|usage limit|limit (?:reached|exceeded)|"
                      r"weekly limit|5-hour limit|five hour limit|out of credits", re.I)
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
STORY_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")  # an issue number or a tracker key; it names folders
DEFAULT_BASE = "origin/main"
DEFAULT_PROTECTED = ("main", "prod")  # the same default as hooks/pre-push; the config key `protected_branches` replaces it

LauncherError = ol.LauncherError


class QuotaRefused(LauncherError):
    pass


# ---------------------------------------------------------------- small helpers

def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def local_time(dt: datetime | None = None) -> str:
    return (dt or datetime.now().astimezone()).astimezone().strftime("%Y-%m-%d %H:%M")


def parse_time(value) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def run_hidden(args, **kw) -> subprocess.CompletedProcess:
    """subprocess.run with no console window, ever."""
    kw.setdefault("creationflags", NO_WINDOW)
    kw.setdefault("stdin", subprocess.DEVNULL)
    return subprocess.run(args, **kw)


def git(args: list[str], cwd: Path, timeout: float = 60) -> subprocess.CompletedProcess:
    return run_hidden(["git", *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                      errors="replace", timeout=timeout)


def read_jsonl(path: Path) -> list[dict]:
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line.startswith("{"):
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
    except OSError:
        pass
    return out


def stdout_reader() -> bool:
    """Only a pipe or a regular file counts as a reader of the report, never a detached console or NUL."""
    import stat
    try:
        fd = sys.stdout.fileno()
        if sys.platform == "win32":
            import ctypes
            import msvcrt
            from ctypes import wintypes
            get_type = ctypes.WinDLL("kernel32", use_last_error=True).GetFileType
            get_type.argtypes = [wintypes.HANDLE]
            get_type.restype = wintypes.DWORD
            return get_type(msvcrt.get_osfhandle(fd)) in (1, 3)  # DISK, PIPE
        mode = os.fstat(fd).st_mode
        return stat.S_ISREG(mode) or stat.S_ISFIFO(mode)
    except (AttributeError, OSError, ValueError):
        return False


def alive(pid) -> bool:
    if not pid:
        return False
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        h = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = wintypes.DWORD()
            return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def kill_tree(pid) -> None:
    if not pid:
        return
    if sys.platform == "win32":
        run_hidden(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, text=True)
    else:
        try:
            os.killpg(os.getpgid(int(pid)), 9)
        except OSError:
            pass


# ---------------------------------------------------------------- repo, worktree and hook guards

def repo_root(arg: str | None) -> Path:
    """The main checkout: `--repo`, else the git repo around the current directory. A linked worktree maps to its
    main checkout, so every lead (and every restart) finds the same run folders."""
    start = Path(arg or os.getcwd()).resolve()
    p = git(["rev-parse", "--path-format=absolute", "--git-common-dir"], start)
    if p.returncode or not p.stdout.strip():
        raise LauncherError(f"{start} is not in a git repo: pass --repo <checkout>")
    common = Path(p.stdout.strip()).resolve()
    if common.name == ".git":
        return common.parent
    top = git(["rev-parse", "--show-toplevel"], start)
    if top.returncode or not top.stdout.strip():
        raise LauncherError(f"cannot find the checkout for {start}")
    return Path(top.stdout.strip()).resolve()


def load_cfg(root: Path, explicit: str | None = None) -> dict:
    """The optional launcher config: `--config-file`, else `<repo>/.orchestra/launchers.json` (see README.md)."""
    cfg = ol.load_config(Path(root), explicit)
    if not isinstance(cfg, dict):
        raise LauncherError("the launcher config is not a JSON object")
    return cfg


def _cfg_dir(root: Path, cfg: dict | None, key: str, default: str) -> Path:
    value = (load_cfg(root) if cfg is None else cfg).get(key)
    p = Path(value) if value else Path(root) / ".orchestra" / default
    return p if p.is_absolute() else Path(root) / p


def runs_dir(root: Path, cfg: dict | None = None) -> Path:
    return _cfg_dir(root, cfg, "runs_dir", "runs")


def worktrees_dir(root: Path, cfg: dict | None = None) -> Path:
    return _cfg_dir(root, cfg, "worktrees_dir", "worktrees")


def worktree_path(root: Path, story, cfg: dict | None = None) -> Path:
    return worktrees_dir(root, cfg) / f"agy-{story}"


def protected_branches(cfg: dict | None) -> list[str]:
    """The branches no worker pushes to: the config's `protected_branches`, else main and prod. Never empty."""
    return [str(b) for b in (cfg or {}).get("protected_branches") or DEFAULT_PROTECTED]


def validate_worktree(root: Path, wt, cfg: dict | None = None) -> Path:
    """Refuse any session cwd that is not `<worktrees folder>/agy-<story>`, with paths resolved (junctions and
    symlinks included), so a link inside the worktrees folder cannot point the agent somewhere else. The default
    worktrees folder, `<repo>/.orchestra/worktrees`, must itself resolve inside the repo."""
    root = Path(root).resolve()
    cfg = load_cfg(root) if cfg is None else cfg
    shown = worktrees_dir(root, cfg)
    base = shown.resolve()
    real = Path(wt).resolve()
    placed = bool(cfg.get("worktrees_dir")) or base.is_relative_to(root)
    if (not placed or real in (base, root) or real.parent != base
            or not re.fullmatch("agy-" + STORY_RE.pattern, real.name)):
        raise LauncherError(f"refusing an agy cwd outside {shown / 'agy-<story>'}: {wt} -> {real}")
    return real


def check_hook() -> Path:
    """The pre-push guard that ships beside the launchers (hooks/pre-push: no force-pushes, no pushes to protected
    branches) must be there: every run's git is pointed at a copy of it (orchestra_launch.guard_env)."""
    hook = ol.HERE / "hooks" / "pre-push"
    if not hook.is_file():
        raise LauncherError(f"refusing to start: no pre-push hook at {hook}. It ships with the launchers and is the "
                            "guard against force-pushes and pushes to protected branches; restore it first.")
    return hook


def ignore_run_folders(root: Path, cfg: dict) -> None:
    """Keep the run and worktree folders out of `git status` (.git/info/exclude), as the other launchers do."""
    common = ol.repo_paths(Path(root))[1]
    for d in (runs_dir(root, cfg), worktrees_dir(root, cfg)):
        try:
            ol.ignore_locally(common, "/" + d.resolve().relative_to(Path(root).resolve()).as_posix() + "/")
        except ValueError:  # outside the repo: nothing to ignore
            pass


def fetch_origin(root: Path, base: str = DEFAULT_BASE) -> dict:
    warning = None
    try:
        p = git(["fetch", "origin", "--quiet"], root, timeout=300)
        if p.returncode:
            warning = f"git fetch origin failed (exit {p.returncode}); using cached refs"
    except (OSError, subprocess.TimeoutExpired) as e:
        warning = f"git fetch origin failed ({type(e).__name__}); using cached refs"
    sha = None
    try:
        p = git(["rev-parse", "--verify", "--quiet", base], root)
        sha = p.stdout.strip() or None if p.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        pass
    if warning:
        print(f"warning: {warning}", flush=True)
    return {"fetched_ref": base, "fetched_sha": sha, "fetched_at": now_iso(), "fetch_warning": warning}


def make_worktree(root: Path, story, branch: str, base: str, cfg: dict | None = None) -> Path:
    cfg = load_cfg(root) if cfg is None else cfg
    wt = worktree_path(root, story, cfg)
    if wt.exists():
        wt = validate_worktree(root, wt, cfg)
        cur = git(["branch", "--show-current"], wt).stdout.strip()
        if cur != branch:
            raise LauncherError(f"{wt} exists on branch {cur!r}, not {branch!r}: remove it with `git worktree remove`")
        return wt
    wt.parent.mkdir(parents=True, exist_ok=True)
    validate_worktree(root, wt, cfg)
    remote = git(["ls-remote", "--heads", "origin", branch], root, timeout=120).stdout.strip()
    if remote:  # continuing a pushed branch
        cmd = ["worktree", "add", "-B", branch, str(wt), f"origin/{branch}"]
    else:
        cmd = ["worktree", "add", "--no-track", "-b", branch, str(wt), base]
    p = git(cmd, root, timeout=600)
    if p.returncode:
        raise LauncherError(f"git worktree add failed: {p.stderr.strip()}")
    return validate_worktree(root, wt, cfg)


# ---------------------------------------------------------------- agy: exe, command line, models, quota

def find_agy(env=os.environ) -> Path:
    """`AGY_EXE` if set, else `%LOCALAPPDATA%\\agy\\bin\\agy.exe`, else agy on PATH."""
    override = (env.get("AGY_EXE") or "").strip()
    if override:
        p = Path(override)
        if not p.is_file():
            raise LauncherError(f"AGY_EXE={override} is not a file")
        return p
    local = Path(env.get("LOCALAPPDATA") or "") / "agy" / "bin" / "agy.exe"
    if env.get("LOCALAPPDATA") and local.is_file():
        return local
    found = shutil.which("agy")
    if found:
        return Path(found)
    raise LauncherError("agy not found: install the Antigravity CLI or set AGY_EXE")


def agy_cmd(agy: Path | str) -> list[str]:
    """The argv prefix for agy. A `.py` stand-in (the tests' fake agy) runs under this Python."""
    agy = str(agy)
    return [sys.executable, agy] if agy.lower().endswith(".py") else [agy]


def acp_command(agy: Path | str) -> list[str]:
    args = agy_cmd(agy) + ["acp"]
    bad = [a for a in args[1:] if a in FORBIDDEN or a.startswith("--dangerously")]
    if bad:
        raise LauncherError(f"refusing forbidden agy options: {bad}")
    ol.check_args(args[1:])  # the bypass flags every launcher refuses
    return args


def model_table(cfg: dict | None = None) -> dict:
    """MODELS, with the config's `agy_models` (difficulty -> agy model id) laid over it."""
    table = dict(MODELS)
    extra = (cfg or {}).get("agy_models") or {}
    if not isinstance(extra, dict):
        raise LauncherError("config key agy_models must be an object, e.g. {\"routine\": \"<model id>\"}")
    table.update({str(k).strip().lower(): str(v) for k, v in extra.items() if v})
    return table


def pick_model(difficulty: str | None, cfg: dict | None = None, override: str | None = None) -> str:
    """--model if given; else the table's model for the difficulty (routine or hard); anything else -> routine's."""
    if override and override.strip():
        return override.strip()
    table = model_table(cfg)
    return table.get((difficulty or "").strip().lower(), table[DEFAULT_DIFFICULTY])


def agy_version(agy: Path) -> str:
    p = run_hidden(agy_cmd(agy) + ["--version"], capture_output=True, text=True, timeout=60)
    return (p.stdout or p.stderr).strip().splitlines()[0] if (p.stdout or p.stderr).strip() else "?"


def parse_usage(text: str) -> dict:
    """`agy usage --json` -> the Gemini group's two buckets: {"weekly": {...}, "five_hour": {...}}, each with
    fraction (0..1), pct (floored whole percent) and reset (ISO)."""
    data = json.loads(text)
    groups = ((data.get("command") or {}).get("data") or {}).get("groups") or []
    gem = next((g for g in groups if str(g.get("name", "")).lower().startswith("gemini")), None)
    if not gem:
        raise ValueError("no Gemini group in agy usage")
    out = {"as_of": now_iso(), "weekly": None, "five_hour": None}
    for b in gem.get("buckets") or []:
        window = str(b.get("window") or b.get("id") or "").lower()
        key = "weekly" if "week" in window else "five_hour" if "5h" in window or "five" in window else None
        if key and b.get("remaining_fraction") is not None:
            frac = float(b["remaining_fraction"])
            out[key] = {"fraction": round(frac, 6), "pct": math.floor(frac * 100 + 1e-9), "reset": b.get("reset_time")}
    if not out["weekly"] and not out["five_hour"]:
        raise ValueError("no Gemini buckets in agy usage")
    return out


def read_usage(agy: Path) -> dict:
    try:
        p = run_hidden(agy_cmd(agy) + ["usage", "--json"], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise LauncherError(f"agy usage --json failed: {e}") from e
    try:
        return parse_usage(p.stdout)
    except (ValueError, TypeError, AttributeError) as e:
        first = (p.stdout or p.stderr or "no output").strip().splitlines()[:1]
        raise LauncherError(f"cannot read agy usage --json (exit {p.returncode}): {e}; {first}") from e


WINDOW_NAMES = (("5h", "five_hour"), ("weekly", "weekly"))


def reset_text(iso) -> str:
    dt = parse_time(iso)
    if not dt or dt.year < 2000:
        return "unknown"
    return local_time(dt)


def lowest_window(q: dict) -> tuple[str, dict] | None:
    wins = [(name, q.get(key)) for name, key in WINDOW_NAMES if q and q.get(key)]
    return min(wins, key=lambda w: w[1]["fraction"]) if wins else None


def quota_line(tag: str, window: str, bucket: dict, story) -> str:
    return (f"{tag} {window} {bucket['pct']}% left at {local_time()}, resets {reset_text(bucket.get('reset'))}; "
            f"story #{story} goes to another worker")


def quota_gate(q: dict, story) -> str | None:
    """None when both Gemini windows have at least 20% left, else the AGY_QUOTA_LOW line for the lowest window."""
    low = [(name, q[key]) for name, key in WINDOW_NAMES if q.get(key) and q[key]["fraction"] < QUOTA_GATE]
    if not low:
        return None
    name, bucket = min(low, key=lambda w: w[1]["fraction"])
    return quota_line("AGY_QUOTA_LOW", name, bucket, story)


def quota_out_line(error_text: str, after: dict | None, story) -> str | None:
    """AGY_QUOTA_OUT when a failed turn's error names a quota, or a window is (nearly) empty after it."""
    empty = [(n, after[k]) for n, k in WINDOW_NAMES if after and after.get(k) and after[k]["fraction"] <= 0.01]
    if not (QUOTA_RE.search(error_text or "") or empty):
        return None
    if empty:
        name, bucket = min(empty, key=lambda w: w[1]["fraction"])
    elif after and lowest_window(after):
        name, bucket = lowest_window(after)
    else:
        name = "weekly" if re.search(r"week", error_text or "", re.I) else "5h"
        bucket = {"pct": 0, "reset": None}
    return quota_line("AGY_QUOTA_OUT", name, bucket, story)


def quota_summary(q: dict | None) -> str:
    if not q:
        return "unknown"
    bits = []
    for name, key in WINDOW_NAMES:
        b = q.get(key)
        if b:
            bits.append(f"{name} {b['fraction'] * 100:.1f}%")
    return ", ".join(bits) or "unknown"


# ---------------------------------------------------------------- the brief

def wrap_brief(task: str, *, story, branch: str, worktree: Path, model: str, fetch: dict, protected=None,
               backlog_cmd: str | None = None, notes=()) -> str:
    guarded = ", ".join(protected or DEFAULT_PROTECTED)
    backlog = f"- Backlog command: `{backlog_cmd}`. Use it, not hand-rolled tracker calls.\n" if backlog_cmd else ""
    extra = "".join(f"- {n}\n" for n in notes or ())
    return f"""You are an Antigravity (agy) worker for an orchestra lead, run headless by agy_task.py for story #{story}, on model {model}. Nobody watches this session and nobody answers mid-run: the lead reads your final message.

- First read the repo's AGENTS.md (and any file it says to read before work) in this worktree, if the repo has one. agy may already load AGENTS.md as a workspace rule; read it anyway, it is the repo's contract.
- Work only in this worktree, {worktree}, on branch `{branch}`. Never edit the main checkout, other worktrees or other branches. Never write the orchestra inboxes, queue or state files.
- The launcher fetched origin at launch ({fetch.get('fetched_ref') or DEFAULT_BASE} = {fetch.get('fetched_sha') or 'unavailable'}, at {fetch.get('fetched_at') or 'unknown'}).
- Commit with the repo's hooks on (never --no-verify). Push WIP after each working step and at least every 15 minutes: `git push -u origin HEAD:refs/heads/{branch}`. Never force-push, and never push to a protected branch ({guarded}) or to the base branch; a pre-push hook refuses both. Never work around it.
- When the work is done, run the project's checks, push the story branch, and open the PR yourself with `gh pr create --body-file <file>` (body written UTF-8, no BOM), or the tracker's equivalent, as the repo's AGENTS.md and the TASK describe; it names the story it finishes. Post your own story comments with `gh issue comment {story} --body-file <file>`. Workers do not merge; the lead merges through the project's merge process.
- Attribution: commit trailer `Co-Authored-By: Antigravity (agy) {model}`, and end the PR body with `Generated with Antigravity (agy), model {model}`.
{backlog}{extra}- You run in auto mode. When agy asks permission for a shell command, the launcher answers from the Claude Code permission rules a Claude worker in this worktree gets: a deny rule refuses, an allow rule approves that one command once, and anything else is refused and ends this run BLOCKED. Nobody approves on anyone's behalf. Keep such commands plain: one command per call, arguments in plain or single quotes, long text in a body file. Compound commands are checked part by part, and `$variables`, `$(...)`, backticks, script blocks, here-strings and redirection outside this worktree are refused. Don't attempt irreversible or destructive actions (force-push, deleting branches, recursive deletes outside this worktree); report BLOCKED {story} with the exact command and why it is needed instead.
- Take a sensible default for open questions and list it under Assumptions, or end with QUESTION {story} and the options; the lead answers in a follow-up message.
- Your final message is your report. First line: `DONE {story}: <one line>`, `BLOCKED {story}: ...`, `FAILED {story}: ...` or `QUESTION {story}: ...`. Then cover the files changed, the branch and commits and whether they are pushed, the PR, how you verified (commands and results), assumptions, the next step, anything the lead should check, and end with these two lines:
  Done-when: met | closer | no closer. <one line why, against the TASK's Done when>
  Next: <the next try> | stuck: <why>

The lead's TASK:

{task.strip()}
"""


# ---------------------------------------------------------------- permission requests: Claude Code's own rules

RULE_RE = re.compile(r"^(PowerShell|Bash)(?:\((.*)\))?$", re.S)
PROJECT_SETTINGS = (".claude/settings.json", ".claude/settings.local.json")
STREAM_PREFIXES = {"1", "2", "3", "4", "5", "6", "*"}
NULL_TARGETS = {"$null", "nul", "/dev/null"}
SMART_QUOTES = "‘’‚‛“”„‟"
CHDIR_COMMANDS = {"cd", "chdir", "set-location", "sl", "pushd", "push-location", "popd", "pop-location"}
GIT_GLOBAL_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"}
GIT_GLOBAL_FLAGS = {"--no-pager", "-P", "-p", "--paginate", "--bare", "--no-replace-objects", "--literal-pathspecs",
                    "--glob-pathspecs", "--noglob-pathspecs", "--icase-pathspecs", "--no-optional-locks"}
CWD_KEYS = ("Cwd", "cwd", "WorkingDirectory", "workingDirectory", "working_directory", "Directory", "directory")


class Unparseable(ValueError):
    """A command line that cannot be read with confidence: it is refused."""


def default_shell() -> str:
    """How agy's shell reads a command line: PowerShell on Windows, a POSIX shell elsewhere."""
    return "powershell" if sys.platform == "win32" else "bash"


def claude_user_settings() -> Path:
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(base) if base else Path.home() / ".claude") / "settings.json"


def file_sha(path) -> str | None:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def pin_project_settings(wt) -> dict:
    """sha256 of the worktree's Claude settings files before agy works in it (None: absent). A project file's allow
    rules count only while it still matches its pin, so agy cannot approve itself by writing one; its deny rules
    always count."""
    return {rel: file_sha(Path(wt) / rel) for rel in PROJECT_SETTINGS}


def parse_rule(text, source: str = "") -> dict | None:
    """`PowerShell(git push *)` -> {"tool", "spec", "text", "source"}; a bare `Bash`, `Bash()` or `Bash(*)` has spec
    None (the whole tool). Rules for other tools are not shell rules: None."""
    m = RULE_RE.match(text.strip()) if isinstance(text, str) else None
    if not m:
        return None
    spec = m.group(2)
    whole = spec is None or spec.strip() in ("", "*")
    return {"tool": m.group(1), "spec": None if whole else spec.strip(), "text": text.strip(), "source": source}


def load_rules(wt=None, user_settings=None, pins: dict | None = None) -> dict:
    """The shell rules a Claude worker in worktree `wt` gets, read now: permissions.allow and permissions.deny from the
    user's settings.json and the worktree's .claude/settings.json and .claude/settings.local.json. With `pins` (from
    pin_project_settings), a project file that changed since it was pinned contributes its deny rules only. A file
    that exists but cannot be read is an error, and every request is then refused (its deny rules are unknown)."""
    files = [(Path(user_settings) if user_settings else claude_user_settings(), None)]
    if wt is not None:
        files += [(Path(wt) / rel, rel) for rel in PROJECT_SETTINGS]
    rules = {"allow": [], "deny": [], "sources": [], "errors": [], "untrusted": []}
    for path, rel in files:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            perms = data.get("permissions") or {}
            if not isinstance(perms, dict):
                raise ValueError("permissions is not an object")
            lists = {k: perms.get(k) or [] for k in ("allow", "deny")}
            if not all(isinstance(v, list) for v in lists.values()):
                raise ValueError("permissions.allow or permissions.deny is not a list")
        except (OSError, ValueError, AttributeError) as e:
            rules["errors"].append(f"{path}: {e}")
            continue
        rules["sources"].append(str(path))
        trusted = rel is None or pins is None or pins.get(rel) == file_sha(path)
        if not trusted:
            rules["untrusted"].append(str(path))
        for kind in ("deny", "allow"):
            if kind == "allow" and not trusted:
                continue
            for text in lists[kind]:
                r = parse_rule(text, str(path))
                if r:
                    rules[kind].append(r)
    return rules


@functools.lru_cache(maxsize=2048)
def rule_regex(spec: str, generous: bool = False) -> re.Pattern:
    """A rule's pattern as Claude Code reads it: `*` matches anything, and a trailing ` *` or `:*` also matches the
    bare prefix (`gh issue list *` matches `gh issue list`). Allow rules match strictly. Deny rules match generously,
    so they refuse more, never less: case-insensitive, and a ` * ` in the middle may also match a single space
    (`gh pr merge * --admin*` refuses `gh pr merge --admin 1`)."""
    s, tail = spec.strip(), ""
    for end in (":*", " *"):
        if s.endswith(end):
            s, tail = s[:-len(end)].rstrip(), r"(?:\s.*)?"
            break
    chunks = s.split("*")
    rx, cur = "", chunks[0]
    for lit in chunks[1:]:
        if generous and cur.endswith(" ") and lit.startswith(" "):
            rx += re.escape(cur[:-1]) + "(?: .*)?"
        else:
            rx += re.escape(cur) + ".*"
        cur = lit
    return re.compile(rx + re.escape(cur) + tail, re.S | (re.I if generous else 0))


def match_rule(rules: list[dict], forms, generous: bool) -> dict | None:
    for r in rules:
        if r["spec"] is None:
            continue
        rx = rule_regex(r["spec"], generous)
        if any(f and rx.fullmatch(f) for f in forms):
            return r
    return None


def rule_label(r: dict | None) -> str | None:
    return f"{r['text']} ({r['source']})" if r else None


def _read_quoted(s: str, i: int, bash: bool) -> tuple[str, int]:
    """A quoted string starting at s[i]; returns its text and the index after the closing quote."""
    q, n, buf = s[i], len(s), []
    i += 1
    while i < n:
        c = s[i]
        if c in SMART_QUOTES:
            raise Unparseable("a typographic quote")
        if c == q:
            if not bash and i + 1 < n and s[i + 1] == q:  # PowerShell: '' and "" are an escaped quote
                buf.append(q)
                i += 2
                continue
            return "".join(buf), i + 1
        if q == '"':
            if c == "`":
                raise Unparseable("a backtick")
            if c == "$":
                raise Unparseable("a $(...) subexpression" if s[i + 1:i + 2] == "(" else "a $variable")
            if bash and c == "\\" and i + 1 < n and s[i + 1] in '"\\$`':
                buf.append(s[i + 1])
                i += 2
                continue
            if bash and c == "\\" and i + 1 < n and s[i + 1] == "\n":
                raise Unparseable("a line continuation")
        buf.append(c)
        i += 1
    raise Unparseable("an unterminated quote")


def _read_word(s: str, i: int, bash: bool) -> tuple[str, bool, int]:
    """One word from s[i]: its text with the quotes removed, whether any of it was quoted, and the index after it."""
    n, buf, quoted = len(s), [], False
    if s[i] == "#":
        raise Unparseable("a comment")
    if s[i] == "@":
        raise Unparseable("a here-string, splat, array or hash literal (@)")
    while i < n:
        c = s[i]
        if c in " \t\r\n;|&<>":
            break
        if c in "'\"":
            text, i = _read_quoted(s, i, bash)
            buf.append(text)
            quoted = True
            continue
        if c in SMART_QUOTES:
            raise Unparseable("a typographic quote")
        if c == "`":
            raise Unparseable("a backtick")
        if c == "$":
            raise Unparseable("a $(...) subexpression" if s[i + 1:i + 2] == "(" else "a $variable")
        if c in "(){}":
            raise Unparseable("a subshell, script block or grouping")
        if ord(c) > 126 or ord(c) < 32:
            raise Unparseable(f"an unquoted non-ASCII or control character U+{ord(c):04X}")
        if bash:
            if c == "\\":
                if i + 1 >= n or s[i + 1] in "\r\n":
                    raise Unparseable("a line continuation")
                buf.append(s[i + 1])
                i += 2
                continue
            if c in "*?[!":
                raise Unparseable(f"an unquoted {c} (glob or history expansion)")
        elif c == ",":
            raise Unparseable("an unquoted comma (a PowerShell array)")
        buf.append(c)
        i += 1
    return "".join(buf), quoted, i


def _redirect_target_ok(target: str, wt) -> bool:
    if target.lower() in NULL_TARGETS:
        return True
    if wt is None or not target:
        return False
    base = Path(wt).resolve()
    p = Path(target)
    try:
        real = (p if p.is_absolute() else base / p).resolve()
    except (OSError, ValueError, RuntimeError):
        return False
    return real != base and real.is_relative_to(base)


def split_command(command: str, shell: str | None = None, wt=None) -> list[dict]:
    """Split a command line into its sub-commands on `;`, `&&`, `||`, `|` and newlines. Each part is
    {"raw": its text, "tokens": its words with quotes removed, "command": the words joined by single spaces,
    "redirects": [(operator, target)]}. Raises Unparseable for anything not read with confidence."""
    bash = (shell or default_shell()) == "bash"
    s, n = command, len(command)
    if "\x00" in s:
        raise Unparseable("a NUL character")
    parts: list[dict] = []
    cur = {"tokens": [], "quoted": [], "redirects": [], "start": 0}
    i, last_end = 0, -1

    def finish(end: int, sep: str | None) -> None:
        nonlocal cur
        raw = s[cur["start"]:end].strip()
        if cur["tokens"]:
            if cur["quoted"][0]:
                raise Unparseable("a quoted command name (PowerShell reads it as an expression)")
            if cur["tokens"] == ["&"]:
                raise Unparseable("a call operator with no command")
            if "--%" in cur["tokens"]:
                raise Unparseable("the --% stop-parsing token")
            parts.append({"raw": raw, "tokens": cur["tokens"], "command": " ".join(cur["tokens"]),
                          "redirects": cur["redirects"]})
        elif cur["redirects"]:
            raise Unparseable("a redirection with no command")
        elif sep in ("|", "&&", "||"):
            raise Unparseable(f"an empty command before {sep}")
        cur = {"tokens": [], "quoted": [], "redirects": [], "start": end + len(sep or "")}

    while i < n:
        c = s[i]
        if c in " \t":
            i += 1
        elif c in "\r\n":
            finish(i, c)
            i += 1
        elif c == ";":
            finish(i, ";")
            i += 1
        elif s.startswith("&&", i) or s.startswith("||", i):
            sep = s[i:i + 2]
            finish(i, sep)
            i += 2
        elif c == "|":
            finish(i, "|")
            i += 1
        elif c == "&" and s[i + 1:i + 2] != ">":
            if bash or cur["tokens"] or s[i + 1:i + 2] not in (" ", "\t", "'", '"'):
                raise Unparseable("a lone & (background job)" if bash or cur["tokens"] else "a & not followed by a space")
            cur["tokens"].append("&")  # PowerShell's call operator
            cur["quoted"].append(False)
            i += 1
        elif c in "<>" or c == "&":
            if c == "<":
                raise Unparseable("input redirection or process substitution (<)")
            prefix = ""
            if c == "&":  # bash &> and &>>
                prefix, i = "&", i + 1
            elif (last_end == i and cur["tokens"] and not cur["quoted"][-1]
                  and cur["tokens"][-1] in STREAM_PREFIXES):
                prefix = cur["tokens"].pop()
                cur["quoted"].pop()
            op = ">>" if s.startswith(">>", i) else ">"
            i += len(op)
            if s[i:i + 1] == "&":
                m = re.match(r"&([1-6])(?=$|[\s;|&])", s[i:])
                if not m:
                    raise Unparseable("a stream merge other than &1..&6")
                cur["redirects"].append((prefix + op, "&" + m.group(1)))
                i += m.end()
                continue
            while i < n and s[i] in " \t":
                i += 1
            m = re.match(r"\$null(?=$|[\s;|&])", s[i:], re.I)
            if m and not bash:
                target, i = "$null", i + m.end()
            else:
                if i >= n or s[i] in "\r\n;|&<>":
                    raise Unparseable("a redirection with no target")
                target, _, i = _read_word(s, i, bash)
            if not _redirect_target_ok(target, wt):
                raise Unparseable(f"redirection to {target!r}, outside the worktree")
            cur["redirects"].append((prefix + op, target))
        else:
            word, quoted, i = _read_word(s, i, bash)
            cur["tokens"].append(word)
            cur["quoted"].append(quoted)
            last_end = i
            continue
        last_end = -1
    finish(n, None)
    if not parts:
        raise Unparseable("no command")
    to_files = any(not t.startswith("&") and t.lower() not in NULL_TARGETS for p in parts for _, t in p["redirects"])
    moves = any(program(p) in CHDIR_COMMANDS for p in parts)
    if to_files and moves:
        raise Unparseable("a redirection to a file next to a change of directory")
    return parts


def program(part: dict) -> str:
    """The part's program name, lower case, without a call operator, folder or .exe."""
    toks = part["tokens"][1:] if part["tokens"][:1] == ["&"] else part["tokens"]
    if not toks:
        return ""
    return re.sub(r"\.(exe|cmd|bat|com)$", "", re.split(r"[\\/]", toks[0])[-1], flags=re.I).lower()


def git_args(part: dict) -> list[str] | None:
    """A git part's arguments after git's global options (`git -C x -c k=v push y` -> ["push", "y"]); None if the
    part is not git."""
    if program(part) != "git":
        return None
    toks = part["tokens"][1:] if part["tokens"][:1] == ["&"] else part["tokens"]
    rest, k = toks[1:], 0
    while k < len(rest):
        t = rest[k]
        if t in GIT_GLOBAL_WITH_VALUE:
            k += 2
        elif t in GIT_GLOBAL_FLAGS or any(t.startswith(o + "=") for o in GIT_GLOBAL_WITH_VALUE if o.startswith("--")):
            k += 1
        elif t.startswith("-C") or (t.startswith("-c") and len(t) > 2):
            k += 1
        else:
            break
    return list(rest[k:])


def deny_forms(part: dict) -> list[str]:
    """The texts a deny rule is tried against: the raw part, its normalized words, and the same with a call operator,
    the program's folder and extension, and git's global options taken away (`git -C x push` reads `git push`)."""
    forms = [part["raw"], part["command"]]
    toks = part["tokens"][1:] if part["tokens"][:1] == ["&"] else list(part["tokens"])
    if not toks:
        return forms
    forms.append(" ".join([program(part), *toks[1:]]))
    args = git_args(part)
    if args is not None:
        forms.append(" ".join(["git", *args]))
    return forms


# The built-in floor: refused before any rule is read, whatever the rules say. A worker never force-pushes, never
# pushes to a protected branch, and never merges.
FLOOR_RULE = "builtin-floor"
PUSH_FORCE_LONG = {"--force", "--force-with-lease", "--force-if-includes", "--mirror", "--delete", "--prune"}
PUSH_ALL_BRANCHES = {"--all", "--branches"}
PUSH_WITH_VALUE = {"-o", "--push-option", "--receive-pack", "--exec", "--repo"}


def floor_reason(part: dict, protected=None) -> str | None:
    """Why the built-in floor refuses this part, or None. Covers every force or delete form of `git push`
    (--force, -f, --force-with-lease, --force-if-includes, --mirror, --delete/-d, --prune, a `+` refspec, a `:ref`
    delete), any push whose destination is a protected branch (`protected`, default main and prod) or all branches,
    refspec wildcards, and `gh pr merge`."""
    guarded = {str(b).lower() for b in (protected or DEFAULT_PROTECTED)}
    prog = program(part)
    toks = part["tokens"][1:] if part["tokens"][:1] == ["&"] else part["tokens"]
    low = [t.lower() for t in toks[1:]]
    if prog == "gh" and low[:2] == ["pr", "merge"]:
        return "`gh pr merge`: workers do not merge; the lead merges through the project's merge process"
    args = git_args(part)
    if args is None or not args or args[0].lower() != "push":
        return None
    positional, k, opts_done = [], 1, False
    while k < len(args):
        t, tl = args[k], args[k].lower()
        k += 1
        if not opts_done and tl == "--":
            opts_done = True
        elif not opts_done and tl.startswith("--"):
            name = tl.split("=", 1)[0]
            if name in PUSH_FORCE_LONG:
                return f"a force or delete push ({t})"
            if name in PUSH_ALL_BRANCHES:
                return f"a push of every branch, the protected ones included ({t})"
            if name in PUSH_WITH_VALUE and "=" not in tl:
                k += 1
        elif not opts_done and tl.startswith("-") and len(tl) > 1:
            if "f" in tl[1:] or "d" in tl[1:]:
                return f"a force or delete push ({t})"
            if tl in PUSH_WITH_VALUE:
                k += 1
        else:
            positional.append(t)
    for ref in positional:
        if ref.startswith("+"):
            return f"a force push (`+` refspec {ref})"
        if ref.startswith(":"):
            return f"a delete push (`:ref` refspec {ref})"
        if "*" in ref:
            return f"a refspec wildcard ({ref})"
        dst = ref.rsplit(":", 1)[-1].lower()
        for prefix in ("refs/heads/", "heads/"):
            if dst.startswith(prefix):
                dst = dst[len(prefix):]
        if dst in guarded:
            return f"a push to {dst} ({ref})"
    return None


def decide_command(command, rules: dict, wt=None, shell: str | None = None, protected=None) -> dict:
    """approve or refuse one shell command line: the built-in floor (floor_reason) refuses first, whatever the rules
    say; then, from the rules (load_rules), a deny rule matching any part refuses;
    else every part must match an allow rule of a tool not denied as a whole (a bare `Bash` deny turns off the Bash
    allow rules, as it turns off Claude's Bash tool); else refuse. Unparseable lines are refused."""
    out = {"decision": "refuse", "rule": None, "reason": "", "parts": []}
    if rules.get("errors"):
        out["reason"] = "cannot read the Claude Code settings: " + "; ".join(rules["errors"])
        return out
    if not isinstance(command, str) or not command.strip():
        out["reason"] = "no shell command in the request"
        return out
    whole_line = match_rule(rules["deny"], [command.strip()], generous=True)
    try:
        parts = split_command(command, shell, wt)
    except Unparseable as e:
        parts, why = None, f"cannot parse the command with confidence: {e}"
    for p in parts or []:  # the built-in floor comes first, whatever the rules say
        why_floor = floor_reason(p, protected)
        if why_floor:
            out["parts"] = [{"command": p["command"], "decision": "floor", "rule": FLOOR_RULE}]
            out.update(rule=FLOOR_RULE, reason=f"built-in floor: {why_floor} in `{p['command']}`")
            return out
    if whole_line:
        out["parts"] = [{"command": command.strip(), "decision": "deny", "rule": rule_label(whole_line)}]
        out.update(rule=rule_label(whole_line), reason=f"deny rule {whole_line['text']} matches the command")
        return out
    if parts is None:
        out["reason"] = why
        return out
    for p in parts:
        hit = match_rule(rules["deny"], deny_forms(p), generous=True)
        if hit:
            out["parts"] = [{"command": p["command"], "decision": "deny", "rule": rule_label(hit)}]
            out.update(rule=rule_label(hit), reason=f"deny rule {hit['text']} matches `{p['command']}`")
            return out
    whole = {r["tool"] for r in rules["deny"] if r["spec"] is None}
    allows = [r for r in rules["allow"] if r["tool"] not in whole]
    used = []
    for p in parts:
        hit = match_rule(allows, [p["command"], p["raw"]], generous=False)
        out["parts"].append({"command": p["command"], "decision": "allow" if hit else "unmatched",
                             "rule": rule_label(hit)})
        if not hit:
            what = "the command" if len(parts) == 1 else "part of the command"
            out["reason"] = f"no allow rule matches {what}: `{p['command']}`"
            return out
        used.append(rule_label(hit))
    out.update(decision="approve", rule="; ".join(dict.fromkeys(used)),
               reason="every part matches an allow rule and no deny rule")
    return out


def decide_permission(summary: dict, wt, pins: dict | None, shell: str | None = None, protected=None) -> dict:
    """The answer to one session/request_permission (summary from permission_summary)."""
    if not summary.get("shell"):
        return {"decision": "refuse", "rule": None, "parts": [],
                "reason": f"not a shell command (kind {summary.get('kind') or '?'}); only shell commands are decided "
                          "from the rules"}
    cwd = summary.get("cwd")
    if cwd is not None and not _inside(cwd, wt):
        return {"decision": "refuse", "rule": None, "parts": [],
                "reason": f"the command would run in {cwd}, outside the worktree"}
    if not summary.get("allow_once_option"):
        return {"decision": "refuse", "rule": None, "parts": [],
                "reason": "agy offered no allow_once option (never answered with allow_always)"}
    rules = load_rules(wt, pins=pins)
    d = decide_command(summary.get("command"), rules, wt, shell, protected)
    d["sources"] = rules["sources"]
    if rules["untrusted"]:
        d["untrusted"] = rules["untrusted"]
    return d


def _inside(path, wt) -> bool:
    if wt is None:
        return False
    try:
        base = Path(wt).resolve()
        p = Path(str(path))
        real = (p if p.is_absolute() else base / p).resolve()
    except (OSError, ValueError, RuntimeError):
        return False
    return real == base or real.is_relative_to(base)


# ---------------------------------------------------------------- status files

REPLACE_TRIES, REPLACE_WAIT_S = 20, 0.15


def save_status(run: Path, st: dict) -> None:
    tmp = run / "status.json.tmp"
    tmp.write_text(json.dumps(st, indent=1), encoding="utf-8")
    for attempt in range(REPLACE_TRIES):  # a concurrent reader can make the rename fail for a moment on Windows
        try:
            os.replace(tmp, run / "status.json")
            return
        except PermissionError:
            if attempt == REPLACE_TRIES - 1:
                raise
            time.sleep(REPLACE_WAIT_S * (1 + attempt % 4))


def load_status(run: Path) -> dict:
    try:
        st = json.loads((run / "status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    try:
        st["last_event"] = datetime.fromtimestamp((run / "acp.jsonl").stat().st_mtime, timezone.utc).isoformat()
    except OSError:
        pass
    return st


def story_runs(root: Path, story=None, cfg: dict | None = None) -> list[Path]:
    """This launcher's run folders (`agy-<story>-<utc stamp>`), oldest first; the folder is shared with the other
    launchers' runs."""
    base = runs_dir(root, cfg)
    if not base.is_dir():
        return []
    name = re.compile("agy-" + (re.escape(str(story)) if story is not None else STORY_RE.pattern) + r"-\d{8}T\d{6}Z")
    return sorted((p for p in base.iterdir() if p.is_dir() and name.fullmatch(p.name)), key=lambda p: p.name)


def latest_run(root: Path, story, cfg: dict | None = None) -> Path:
    runs = story_runs(root, story, cfg)
    if not runs:
        raise LauncherError(f"no agy run for story {story} under {runs_dir(root, cfg)}")
    return runs[-1]


def result_of(message: str) -> str | None:
    for line in (message or "").splitlines():
        if line.strip():
            m = RESULT_RE.match(line)
            return m.group(1) if m else None
    return None


def describe(st: dict, is_alive=alive) -> str:
    state = st.get("state", "?")
    if state == "running" and not is_alive(st.get("pid")) and not is_alive(st.get("launcher_pid")):
        state = "gone (runner died without recording completion)"
    bits = [f"#{st.get('story')}", state]
    if st.get("exit_code") is not None:
        bits.append(f"exit {st['exit_code']}")
    if st.get("result"):
        bits.append(st["result"])
    bits.append(f"turn {len(st.get('turns') or [])}")
    if st.get("last_event"):
        bits.append(f"last event {st['last_event']}")
    bits.append(str(st.get("model")))
    if st.get("session_id"):
        bits.append(f"session {st['session_id']}")
    bits.append(str(st.get("run_dir", "")))
    return "  ".join(str(b) for b in bits)


# ---------------------------------------------------------------- the ACP client

class Acp:
    """A minimal ACP client over agy's stdio. Every message in and out is appended to acp.jsonl."""

    def __init__(self, agy: Path | str, cwd: Path, raw_log: Path, stderr_log: Path, decide=None,
                 perm_log: Path | None = None, env: dict | None = None):
        self.decide = decide  # summary -> decision dict (decide_permission); None refuses every request
        self.perm_log = perm_log
        self.refused: list[dict] = []
        self.raw = open(raw_log, "a", encoding="utf-8", buffering=1)
        self.err = open(stderr_log, "ab")
        kw = {"creationflags": NO_WINDOW} if sys.platform == "win32" else {"start_new_session": True}
        self.p = subprocess.Popen(acp_command(agy), cwd=str(cwd), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=self.err, text=True, encoding="utf-8", errors="replace", bufsize=1, env=env,
                                  **kw)
        self.lock = threading.Condition()
        self.replies: dict[int, dict] = {}
        self.next_id = 0
        self.collecting = False
        self.segments: list[str] = []
        self.new_segment = True
        self.tool_calls: dict[str, dict] = {}
        self.permissions: list[dict] = []
        self.updates = 0
        self.mode = None
        self.model = None
        self.on_session_id = None
        threading.Thread(target=self._read, daemon=True).start()

    def _log(self, direction: str, msg) -> None:
        try:
            with self.lock:
                self.raw.write(json.dumps({"t": now_iso(), "dir": direction, "msg": msg}) + "\n")
        except (ValueError, OSError):
            pass

    def send(self, obj: dict) -> None:
        self._log("out", obj)
        try:
            self.p.stdin.write(json.dumps(obj) + "\n")
            self.p.stdin.flush()
        except (OSError, ValueError):
            pass

    def _read(self) -> None:
        for line in self.p.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                m = json.loads(line)
            except ValueError:
                self._log("in-raw", line[:2000])
                continue
            self._log("in", m)
            if "method" in m and "id" in m:
                self._agent_request(m)
            elif "method" in m:
                self._notification(m)
            elif "id" in m:
                with self.lock:
                    self.replies[m["id"]] = m
                    self.lock.notify_all()
        with self.lock:
            self.lock.notify_all()

    def _agent_request(self, m: dict) -> None:
        if m["method"] == "session/request_permission":
            params = m.get("params") or {}
            summary = permission_summary(params)
            try:
                d = self.decide(summary) if self.decide else {
                    "decision": "refuse", "rule": None, "reason": "this client decides no permission requests"}
            except Exception as e:  # a decision that fails is a refusal
                d = {"decision": "refuse", "rule": None, "reason": f"agy_task.py could not decide: {e!r}"}
            summary.update({"at": now_iso(), **d})
            option = summary.get("allow_once_option")
            approve = d.get("decision") == "approve" and option
            summary["decision"] = "approve" if approve else "refuse"
            summary["answer"] = f"selected {option} (allow_once)" if approve else "cancelled"
            self.permissions.append(summary)
            if self.perm_log:
                try:
                    with open(self.perm_log, "a", encoding="utf-8") as f:
                        f.write(json.dumps(summary) + "\n")
                except OSError:
                    pass
            if approve:  # one request, once: never an allow_always option
                self.send({"jsonrpc": "2.0", "id": m["id"],
                           "result": {"outcome": {"outcome": "selected", "optionId": option}}})
            else:
                # Nobody approves on the user's behalf: refuse, and the runner ends the turn BLOCKED.
                self.refused.append(summary)
                self.send({"jsonrpc": "2.0", "id": m["id"], "result": {"outcome": {"outcome": "cancelled"}}})
        else:  # this client advertises no fs or terminal capabilities
            self.send({"jsonrpc": "2.0", "id": m["id"],
                       "error": {"code": -32601, "message": f"{m['method']} is not supported by agy_task.py"}})

    def _notification(self, m: dict) -> None:
        u = (m.get("params") or {}).get("update") or {}
        kind = u.get("sessionUpdate")
        self.updates += 1
        if kind == "current_mode_update":
            self.mode = u.get("currentModeId")
        elif kind == "config_option_update":
            for opt in u.get("configOptions") or []:
                if opt.get("id") == "model":
                    self.model = opt.get("currentValue")
                elif opt.get("id") == "mode":
                    self.mode = opt.get("currentValue")
        if not self.collecting:
            return  # history replayed by session/load is not this turn's text
        if kind == "agent_message_chunk":
            text = (u.get("content") or {}).get("text") or ""
            if self.new_segment or not self.segments:
                self.segments.append("")
                self.new_segment = False
            self.segments[-1] += text
        elif kind in ("tool_call", "tool_call_update"):
            self.new_segment = True
            tc = self.tool_calls.setdefault(u.get("toolCallId") or str(len(self.tool_calls)), {})
            for k in ("title", "kind", "status"):
                if u.get(k):
                    tc[k] = u[k]

    def call(self, method: str, params: dict, timeout: float = 120, abort=None) -> tuple[dict | None, dict | None, str | None]:
        """Send a request and wait for its reply: (result, error, why-not). `abort()` returning a reason stops the wait."""
        with self.lock:
            self.next_id += 1
            i = self.next_id
        self.send({"jsonrpc": "2.0", "id": i, "method": method, "params": params})
        end = time.monotonic() + timeout
        while True:
            with self.lock:
                if i in self.replies:
                    r = self.replies.pop(i)
                    return r.get("result"), r.get("error"), None
                self.lock.wait(0.5)
            if i in self.replies:
                continue
            if self.p.poll() is not None:
                time.sleep(0.3)  # let the reader drain the last lines
                with self.lock:
                    if i in self.replies:
                        continue
                return None, None, f"agy acp exited with code {self.p.returncode}"
            why = abort() if abort else None
            if why:
                return None, None, why
            if time.monotonic() > end:
                return None, None, f"no reply to {method} within {timeout:g}s"

    def notify(self, method: str, params: dict) -> None:
        self.send({"jsonrpc": "2.0", "method": method, "params": params})

    def close(self) -> None:
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            self.p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            kill_tree(self.p.pid)
            try:
                self.p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
        if self.p.poll() is None:
            kill_tree(self.p.pid)
        for f in (self.raw, self.err):
            try:
                f.close()
            except OSError:
                pass


def permission_summary(params: dict) -> dict:
    """What agy asked to do: the tool call's title, kind and command, and the options it offered."""
    tc = params.get("toolCall") or {}
    raw = tc.get("rawInput")
    command, found, cwd = None, None, None
    if isinstance(raw, dict):
        for k in ("command", "commandLine", "CommandLine", "cmd", "Command"):
            if raw.get(k):
                command, found = raw[k], "rawInput"
                break
        cwd = next((raw[k] for k in CWD_KEYS if raw.get(k)), None)
    if command is None:
        texts = []
        for c in tc.get("content") or []:
            inner = c.get("content") if isinstance(c, dict) else None
            if isinstance(inner, dict) and inner.get("text"):
                texts.append(inner["text"])
        if texts:
            command, found = " ".join(texts), "content"
        else:
            command = json.dumps(raw)[:400] if raw is not None else None
    if isinstance(command, list):  # an argv list cannot be read as one shell line with confidence
        command, found = " ".join(str(x) for x in command), None
    options = [o for o in params.get("options") or [] if isinstance(o, dict)]
    allow_once = next((o.get("optionId") for o in options if o.get("kind") == "allow_once" and o.get("optionId")), None)
    shell = bool(found) and isinstance(command, str) and (tc.get("kind") == "execute" or tc.get("name") == "run_command")
    return {"title": tc.get("title"), "kind": tc.get("kind"), "command": command, "shell": shell, "cwd": cwd,
            "options": [o.get("optionId") or o.get("name") or o.get("kind") for o in options],
            "allow_once_option": allow_once}


def quote_permission(p: dict) -> str:
    bits = [f"\"{p.get('title') or '?'}\""]
    if p.get("command"):
        bits.append(f"command: `{' '.join(str(p['command']).split())[:600]}`")
    if p.get("kind"):
        bits.append(f"kind: {p['kind']}")
    if p.get("options"):
        bits.append(f"options offered: {', '.join(str(o) for o in p['options'])}")
    if p.get("decision") == "approve":
        bits.append(f"approved once by {p.get('rule')}")
    elif p.get("decision"):
        bits.append(f"refused: {p.get('reason') or 'no reason recorded'}" + (f" [{p['rule']}]" if p.get("rule") else ""))
    return "; ".join(bits)


def pick_report(segments: list[str]) -> str:
    """The agent's report: the last text segment whose first line is DONE/BLOCKED/FAILED/QUESTION, else the last."""
    segs = [s.strip() for s in segments if s and s.strip()]
    for s in reversed(segs):
        if result_of(s):
            return s
    return segs[-1] if segs else ""


# ---------------------------------------------------------------- one turn (the runner)

def run_turn(run: Path, st: dict, kind: str, timeout_min: float) -> int:
    """Drive one ACP turn to the end and record it. Returns 0 (turn ended normally), 1 (blocked or failed),
    124 (timeout) or 130 (stopped)."""
    root = Path(st["repo"])
    cfg = load_cfg(root, st.get("config_file"))
    wt = validate_worktree(root, st["worktree"], cfg)
    protected = [str(b) for b in st.get("protected") or protected_branches(cfg)]
    n = len(st.setdefault("turns", [])) + 1
    message_file = run / ("brief.md" if kind == "start" else f"message-{n}.md")
    prompt = message_file.read_text(encoding="utf-8")
    turn = {"n": n, "kind": kind, "started": now_iso(), "timeout_min": timeout_min, "model": st["model"],
            "quota_before": st.get("quota"),
            **{k: st.get(k) for k in ("fetched_ref", "fetched_sha", "fetched_at", "fetch_warning")}}
    st["turns"].append(turn)
    stop_file = run / "stop-request"
    if st.get("claude_settings_pins") is None:  # a run record without pins: pin now, before this turn's agy runs
        st["claude_settings_pins"] = pin_project_settings(wt)
    pins = st["claude_settings_pins"]
    check_hook()
    # git in the agent's shell runs the pre-push guard from this run's own hooks folder (env only, no repo config)
    env = ol.guard_env(run, wt, protected, False, cfg.get("hooks_path"))
    acp = Acp(st["agy_exe"], wt, run / "acp.jsonl", run / "stderr.log",
              decide=lambda summary: decide_permission(summary, wt, pins, protected=protected),
              perm_log=run / "permissions.jsonl", env=env)
    st.update(state="running", pid=acp.p.pid, launcher_pid=os.getpid(), exit_code=None, result=None, ended=None,
              reported_at=None)
    save_status(run, st)
    deadline = time.monotonic() + timeout_min * 60
    how, error_text, stop_reason, usage, setup_failed = None, "", None, None, None

    def abort():
        if acp.refused:
            return "permission"
        if stop_file.exists():
            return "stopped"
        if time.monotonic() > deadline:
            return "timeout"
        return None

    try:
        res, err, why = acp.call("initialize", {"protocolVersion": 1, "clientCapabilities": {
            "fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}}, timeout=120)
        if err or why:
            raise TurnSetupError(f"initialize failed: {err or why}")
        caps = (res or {}).get("agentCapabilities") or {}
        session_id, modes = None, None
        if kind == "resume" and st.get("session_id") and caps.get("loadSession"):
            res, err, why = acp.call("session/load", {"sessionId": st["session_id"], "cwd": str(wt), "mcpServers": []},
                                     timeout=300)
            if err or why:
                turn["load_error"] = str(err or why)
            else:
                session_id = st["session_id"]
                modes = (res or {}).get("modes")
                turn["session"] = "loaded"
        if not session_id:
            res, err, why = acp.call("session/new", {"cwd": str(wt), "mcpServers": []}, timeout=300)
            if err or why or not (res or {}).get("sessionId"):
                raise TurnSetupError(f"session/new failed: {err or why or res}")
            session_id, modes = res["sessionId"], res.get("modes")
            if kind == "resume":  # a fresh session carries the last report and the lead's message
                turn["session"] = "new (no session/load)"
                prompt = resume_fallback_prompt(run, st, prompt)
            else:
                turn["session"] = "new"
        st["session_id"] = session_id
        save_status(run, st)
        offered = [m.get("id") for m in (modes or {}).get("availableModes") or []] if isinstance(modes, dict) else []
        turn["modes_offered"] = offered
        if modes is not None and MODE not in offered:
            raise TurnSetupError(f"agy did not offer the `{MODE}` mode (offered: {offered or 'none'}); no prompt sent")
        res, err, why = acp.call("session/set_model", {"sessionId": session_id, "modelId": st["model"]}, timeout=60)
        if err or why:
            raise TurnSetupError(f"session/set_model {st['model']} failed: {err or why}; no prompt sent")
        res, err, why = acp.call("session/set_mode", {"sessionId": session_id, "modeId": MODE}, timeout=60)
        if err or why:
            raise TurnSetupError(f"session/set_mode {MODE} failed: {err or why}; no prompt sent")
        turn["mode_set"] = MODE
        acp.collecting = True
        res, err, why = acp.call("session/prompt", {"sessionId": session_id, "prompt": [{"type": "text", "text": prompt}]},
                                 timeout=timeout_min * 60 + 60, abort=abort)
        if why in ("permission", "stopped", "timeout"):
            how = why
            acp.notify("session/cancel", {"sessionId": session_id})
            late = wait_for_last_reply(acp, 30)  # the prompt's own reply, stopReason `cancelled`
            if late:
                res, err = late.get("result"), late.get("error")
        elif why:
            error_text = why
        if err:
            error_text = json.dumps(err)
        if res:
            stop_reason = res.get("stopReason")
            usage = res.get("usage")
        try:
            acp.call("session/close", {"sessionId": session_id}, timeout=15)
        except Exception:
            pass
    except TurnSetupError as e:
        setup_failed = str(e)
    finally:
        acp.close()
    turn["model_reported"] = acp.model
    turn["mode_reported"] = acp.mode
    after = None
    try:
        after = read_usage(Path(st["agy_exe"]))
    except LauncherError as e:
        turn["quota_after_error"] = str(e)
    agent_text = pick_report(acp.segments)
    story = st["story"]
    quota_out = None
    if setup_failed:
        state, code = "exited", 1
        report = f"FAILED {story}: {setup_failed}"
        quota_out = quota_out_line(setup_failed, after, story) if QUOTA_RE.search(setup_failed) else None
    elif how == "permission":
        state, code = "exited", 1
        asks = "\n".join(f"- {quote_permission(p)}" for p in acp.refused)
        report = (f"BLOCKED {story}: agy asked for permission, and agy_task.py answered `cancelled`: no Claude Code "
                  f"allow rule approves it, a deny rule matches, or it could not be read with confidence "
                  f"(nobody approves on the user's behalf; the lead resolves it like any BLOCKED).\n"
                  f"What agy asked:\n{asks}")
    elif how == "timeout":
        state, code = "timeout", 124
        report = f"FAILED {story}: the turn timed out after {timeout_min:g} min and was cancelled"
    elif how == "stopped":
        state, code = "stopped", 130
        report = f"FAILED {story}: stopped by `agy_task.py stop`"
    elif error_text or stop_reason not in ("end_turn", None) or (stop_reason is None and not agent_text):
        state, code = "exited", 1
        quota_out = quota_out_line(error_text, after, story)
        why = error_text or f"the turn ended with stopReason {stop_reason!r}"
        report = agent_text if (result_of(agent_text) and not quota_out) else f"FAILED {story}: agy turn failed: {why[:800]}"
    else:
        state, code = "exited", 0
        report = agent_text
    if quota_out:
        report = f"FAILED {story}: agy ran out of Gemini quota\n{quota_out}"
        turn["quota_line"] = quota_out
    if agent_text and report != agent_text:
        report += f"\n\n--- the agent's last message ---\n{agent_text}"
    (run / "last-message.md").write_text(report.rstrip() + "\n", encoding="utf-8")
    tokens = usage if isinstance(usage, dict) else None
    turn.update({"ended": now_iso(), "state": how or state, "exit_code": code, "result": result_of(report),
                 "stop_reason": stop_reason, "error": error_text or setup_failed, "tokens": tokens,
                 "tokens_source": "acp session/prompt usage" if tokens else None, "quota_after": after,
                 "permission_requests": acp.permissions, "tool_calls": len(acp.tool_calls)})
    for phase, q in (("before", turn.get("quota_before")), ("after", after)):
        with open(run / "quota.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": now_iso(), "story": story, "turn": n, "phase": phase, "model": st["model"],
                                "weekly": (q or {}).get("weekly"), "five_hour": (q or {}).get("five_hour"),
                                "tokens": tokens if phase == "after" else None}) + "\n")
    st.update({"state": state, "exit_code": code, "ended": turn["ended"], "result": turn["result"],
               "quota": after or st.get("quota")})
    save_status(run, st)
    return code


class TurnSetupError(Exception):
    pass


def wait_for_last_reply(acp: Acp, timeout: float) -> dict | None:
    """After a session/cancel, the outstanding session/prompt reply (stopReason `cancelled`), if it comes."""
    end = time.monotonic() + timeout
    target = acp.next_id
    while time.monotonic() < end:
        with acp.lock:
            if target in acp.replies:
                return acp.replies.pop(target)
            acp.lock.wait(0.5)
        if acp.p.poll() is not None:
            break
    return None


def resume_fallback_prompt(run: Path, st: dict, message: str) -> str:
    last = ""
    for name in sorted(run.glob("last-message*.md"), key=lambda p: p.stat().st_mtime, reverse=True):
        last = name.read_text(encoding="utf-8", errors="replace")
        break
    brief = (run / "brief.md").read_text(encoding="utf-8", errors="replace")
    return (f"{brief}\n\n--- The earlier session for this story could not be reopened. Your last report was: ---\n"
            f"{last.strip() or '(none)'}\n\n--- The lead's follow-up message: ---\n{message}")


# ---------------------------------------------------------------- launching: WMI runner, in-process fallback, waiting

def runner_args(run: Path, kind: str, timeout_min: float, agy: Path) -> list[str]:
    pythonw = Path(getattr(sys, "_base_executable", sys.executable)).with_name("pythonw.exe")
    if not pythonw.is_file():
        raise LauncherError(f"no windowless Python at {pythonw}")
    args = [str(pythonw), str(Path(__file__).resolve()), "_run", "--run", str(run), "--kind", kind,
            "--timeout-min", str(timeout_min)]
    dirs = [str(Path(sys.executable).parent), str(Path(agy).resolve().parent)]
    for tool in ("git", "gh"):
        found = shutil.which(tool)
        if found:
            dirs.append(str(Path(found).resolve().parent))
    for d in dict.fromkeys(dirs):
        args += ["--tool-dir", d]
    return args


def launch_wmi(run: Path, root: Path, kind: str, timeout_min: float, agy: Path) -> int:
    """Win32_Process.Create makes pythonw a child of WmiPrvSE, outside the lead app's process tree and job.
    Only paths cross the boundary; never the caller's environment or any credential."""
    if sys.platform != "win32":
        raise LauncherError("WMI requires Windows")
    command = subprocess.list2cmdline(runner_args(run, kind, timeout_min, agy))
    quote = lambda value: "'" + str(value).replace("'", "''") + "'"
    script = ("$ErrorActionPreference='Stop'; "
              "$startup=New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}; "
              "$result=Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{"
              f"CommandLine={quote(command)}; CurrentDirectory={quote(root)}; ProcessStartupInformation=$startup" + "}; "
              "$result | Select-Object ReturnValue,ProcessId | ConvertTo-Json -Compress")
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    p = run_hidden(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                   capture_output=True, text=True, timeout=60)
    if p.returncode:
        raise LauncherError(f"WMI helper exit {p.returncode}: {p.stderr.strip()}")
    try:
        reply = json.loads(p.stdout)
        if reply["ReturnValue"] != 0 or not reply.get("ProcessId"):
            raise ValueError(f"Win32_Process.Create returned {reply}")
        return int(reply["ProcessId"])
    except (ValueError, TypeError, KeyError) as e:
        raise LauncherError(f"invalid WMI launch result: {p.stdout.strip()}") from e


def launch_and_wait(run: Path, st: dict, kind: str, timeout_min: float) -> int:
    (run / "stop-request").unlink(missing_ok=True)
    st.update(state="running", pid=None, launcher_pid=None, ended=None, exit_code=None, result=None, reported_at=None,
              launch_mode="wmi", launch_warning=None, runner_error=None)
    save_status(run, st)
    runner_pid = None
    if os.environ.get("AGY_TASK_INPROCESS") == "1":  # the tests' path: no WMI
        st["launch_mode"] = "in-process"
        save_status(run, st)
        safe_run_turn(run, st, kind, timeout_min)
    else:
        try:
            runner_pid = launch_wmi(run, Path(st["repo"]), kind, timeout_min, Path(st["agy_exe"]))
            print(f"WMI runner pid {runner_pid}; waiting for {run.name}", flush=True)
        except (LauncherError, OSError, subprocess.TimeoutExpired) as e:
            warning = f"WMI launch failed; running in-process (will not survive an app restart): {e}"
            print(f"warning: {warning}", flush=True)
            st.update(launch_mode="in-process", launch_warning=warning)
            save_status(run, st)
            safe_run_turn(run, st, kind, timeout_min)
    return wait_run(run, runner_pid=runner_pid)


def safe_run_turn(run: Path, st: dict, kind: str, timeout_min: float) -> int:
    with open(run / "runner.log", "a", encoding="utf-8", buffering=1) as log:
        try:
            return run_turn(run, st, kind, timeout_min)
        except Exception as e:
            import traceback
            traceback.print_exc(file=log)
            if st.get("pid") and alive(st["pid"]):
                kill_tree(st["pid"])
            st.update(state="exited", exit_code=1, ended=now_iso(), result="FAILED", runner_error=str(e))
            (run / "last-message.md").write_text(f"FAILED {st.get('story')}: agy_task.py runner error: {e}\n",
                                                 encoding="utf-8")
            save_status(run, st)
            return 1


def cmd_run(a) -> int:
    """The hidden runner: owns one turn (the agy process, stop file, timeout and final status)."""
    run = Path(a.run).resolve()
    os.environ["PATH"] = os.pathsep.join(a.tool_dir + [os.environ.get("PATH", "")])
    st = load_status(run)
    st.pop("last_event", None)
    os.chdir(st["repo"])
    st["launcher_pid"] = os.getpid()
    save_status(run, st)
    return safe_run_turn(run, st, a.kind, a.timeout_min)


def wait_run(run: Path, timeout_min: float | None = None, runner_pid: int | None = None) -> int:
    deadline = None if timeout_min is None else time.monotonic() + timeout_min * 60
    grace = time.monotonic() + 60  # the WMI runner needs a moment to record its pid
    while True:
        st = load_status(run)
        pids = (st.get("pid"), st.get("launcher_pid"), runner_pid)
        if st.get("state") != "running" or (not any(alive(p) for p in pids) and time.monotonic() > grace):
            print_report(run)
            return 0 if (st.get("state") == "exited" and st.get("exit_code") == 0 and st.get("result") == "DONE") else 1
        remaining = None if deadline is None else deadline - time.monotonic()
        if remaining is not None and remaining <= 0:
            print(f"wait timed out for #{st.get('story')} ({describe(st)})")
            return 1
        time.sleep(5 if remaining is None else max(0.5, min(5, remaining)))


def print_report(run: Path) -> int:
    st = load_status(run)
    last = run / "last-message.md"
    if last.exists():
        print(last.read_text(encoding="utf-8", errors="replace").rstrip())
    else:
        print(f"no final message ({describe(st)})")
    for key in ("launch_warning", "runner_error"):
        if st.get(key):
            print(f"agy_task.py: {st[key]}")
    turns = st.get("turns") or []
    if turns:
        print("\n--- agy_task.py: usage per turn ---")
        for t in turns:
            tok = t.get("tokens") or {}
            tok_text = (f"{tok.get('totalTokens')} tokens (in {tok.get('inputTokens')}, out {tok.get('outputTokens')}, "
                        f"thought {tok.get('thoughtTokens')}, cached {tok.get('cachedReadTokens')})") if tok else "tokens unknown"
            print(f"turn {t.get('n')} ({t.get('kind')}, {t.get('model')}, {t.get('state')}): {tok_text}; "
                  f"Gemini before {quota_summary(t.get('quota_before'))}, after {quota_summary(t.get('quota_after'))}")
            for p in t.get("permission_requests") or []:
                verdict = "approved once" if p.get("decision") == "approve" else "refused"
                print(f"permission asked and {verdict}: {quote_permission(p)}")
            if t.get("error"):
                print(f"error: {str(t['error'])[:600]}")
            if t.get("quota_line"):
                print(t["quota_line"])
    sys.stdout.flush()
    if last.exists() and st.get("state") != "running" and stdout_reader():
        st.pop("last_event", None)
        st["reported_at"] = now_iso()
        save_status(run, st)
    return 0 if last.exists() else 1


# ---------------------------------------------------------------- commands

def gate_or_refuse(agy: Path, story) -> dict:
    q = read_usage(agy)
    line = quota_gate(q, story)
    if line:
        print(line, flush=True)
        raise QuotaRefused(line)
    print(f"agy quota ok: Gemini {quota_summary(q)}", flush=True)
    return q


def cmd_start(a, root: Path, cfg: dict) -> int:
    agy = find_agy()
    model = pick_model(a.difficulty, cfg, a.model)
    quota = gate_or_refuse(agy, a.story)
    version = agy_version(agy)
    check_hook()
    base = a.base or cfg.get("base") or DEFAULT_BASE
    protected = protected_branches(cfg)
    fetch = fetch_origin(root, base)
    ignore_run_folders(root, cfg)
    wt = make_worktree(root, a.story, a.branch, base, cfg)
    ol.require_worktree(wt, root)
    run = runs_dir(root, cfg) / f"agy-{a.story}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    run.mkdir(parents=True)
    task = Path(a.brief).read_text(encoding="utf-8-sig")
    (run / "brief.md").write_text(wrap_brief(task, story=a.story, branch=a.branch, worktree=wt, model=model,
                                             fetch=fetch, protected=protected, backlog_cmd=cfg.get("backlog_cmd"),
                                             notes=list(cfg.get("worker_notes") or [])), encoding="utf-8")
    st = {"harness": "agy", "story": a.story, "branch": a.branch, "base": base, "repo": str(root),
          "worktree": str(wt), "run_dir": str(run), "config_file": a.config_file, "difficulty": a.difficulty,
          "model": model, "mode": MODE, "agy_exe": str(agy), "agy_version": version, "started": now_iso(),
          "session_id": None, "quota": quota, "protected": protected, "turns": [],
          "claude_settings_pins": pin_project_settings(wt), **fetch}
    save_status(run, st)
    print(f"agy run {run.name}: {model}, mode {MODE}, in {wt}", flush=True)
    return launch_and_wait(run, st, "start", a.timeout_min)


def cmd_resume(a, root: Path, cfg: dict) -> int:
    run = latest_run(root, a.story, cfg)
    st = load_status(run)
    st.pop("last_event", None)
    wt = validate_worktree(root, st["worktree"], cfg)
    ol.require_worktree(wt, root)
    if st.get("state") == "running" and any(alive(st.get(k)) for k in ("pid", "launcher_pid")):
        raise LauncherError(f"run {run.name} is still running (pid {st.get('pid')}); wait for it or `stop` it")
    agy = find_agy()
    st["quota"] = gate_or_refuse(agy, a.story)
    st["agy_exe"] = str(agy)
    st["config_file"] = a.config_file
    st.update(fetch_origin(root, st.get("base") or cfg.get("base") or DEFAULT_BASE))
    check_hook()
    n = len(st.get("turns") or []) + 1
    (run / f"message-{n}.md").write_text(Path(a.message).read_text(encoding="utf-8-sig"), encoding="utf-8")
    last = run / "last-message.md"
    if last.exists():  # kept, so a turn that dies leaves no stale report
        os.replace(last, run / f"last-message-{n - 1}.md")
    print(f"agy run {run.name}: turn {n} into session {st.get('session_id')}", flush=True)
    return launch_and_wait(run, st, "resume", a.timeout_min)


def cmd_status(a, root: Path, cfg: dict) -> int:
    runs = story_runs(root, a.story, cfg)
    if a.json:
        print(json.dumps([load_status(r) for r in runs], indent=1))
        return 0
    if not runs:
        print("no agy runs")
    for r in runs:
        print(describe(load_status(r)))
    return 0


def cmd_report(a, root: Path, cfg: dict) -> int:
    return print_report(latest_run(root, a.story, cfg))


def cmd_wait(a, root: Path, cfg: dict) -> int:
    return wait_run(latest_run(root, a.story, cfg), timeout_min=a.timeout_min)


def cmd_usage(a, root: Path, cfg: dict) -> int:
    q = read_usage(find_agy())
    if a.json:
        print(json.dumps(q, indent=1))
    else:
        for name, key in WINDOW_NAMES:
            b = q.get(key)
            if b:
                print(f"Gemini {name}: {b['fraction'] * 100:.1f}% left, resets {reset_text(b.get('reset'))}")
        line = quota_gate(q, 0)
        print("gate: " + ("below 20%, `start` refuses" if line else "open (20% or more on both windows)"))
    return 0


def cmd_stop(a, root: Path, cfg: dict) -> int:
    run = latest_run(root, a.story, cfg)
    st = load_status(run)
    if st.get("state") != "running":
        print(describe(st))
        return 0
    (run / "stop-request").write_text(now_iso(), encoding="utf-8")
    if alive(st.get("launcher_pid")):
        for _ in range(90):  # the runner cancels the turn, kills agy and records the stop
            time.sleep(1)
            if load_status(run).get("state") != "running":
                break
    st = load_status(run)
    if st.get("state") == "running":  # no runner left to do it
        kill_tree(st.get("pid"))
        st.pop("last_event", None)
        st.update(state="stopped", exit_code=130, ended=now_iso())
        save_status(run, st)
    print(describe(load_status(run)))
    return 0


def story_id(value: str) -> str:
    if not STORY_RE.fullmatch(value):
        raise argparse.ArgumentTypeError("a story id is an issue number or a key of letters, digits, `.`, `_` and `-`")
    return value


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--repo", help="any path in the repo (default: the current directory)")
    ap.add_argument("--config-file", help=f"launcher config JSON (default: <repo>/.orchestra/{ol.CONFIG_NAME} if present)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    internal = sub.add_parser("_run")  # the hidden runner's own entry point, not for the lead
    internal.add_argument("--run", required=True)
    internal.add_argument("--kind", choices=("start", "resume"), required=True)
    internal.add_argument("--timeout-min", type=float, required=True)
    internal.add_argument("--tool-dir", action="append", default=[])
    s = sub.add_parser("start", help="check the quota, create the worktree and run the brief; waits for the report")
    s.add_argument("--story", type=story_id, required=True, help="story id (issue number or key)")
    s.add_argument("--brief", required=True, help="file holding the TASK brief")
    s.add_argument("--branch", required=True)
    s.add_argument("--base", default=None, help=f"branch to cut from (default: config base, else {DEFAULT_BASE})")
    s.add_argument("--difficulty", choices=("routine", "hard"), default=None, help="picks the model")
    s.add_argument("--model", default=None, help="an agy model id, instead of the difficulty's")
    s.add_argument("--timeout-min", type=float, default=DEFAULT_TIMEOUT_MIN)
    r = sub.add_parser("resume", help="send a follow-up message into the same session")
    r.add_argument("--story", type=story_id, required=True)
    r.add_argument("--message", required=True, help="file holding the follow-up")
    r.add_argument("--timeout-min", type=float, default=DEFAULT_TIMEOUT_MIN)
    stp = sub.add_parser("status")
    stp.add_argument("--story", type=story_id)
    stp.add_argument("--json", action="store_true")
    sub.add_parser("report", help="print the final message").add_argument("--story", type=story_id, required=True)
    w = sub.add_parser("wait", help="wait for a running turn and print its report")
    w.add_argument("--story", type=story_id, required=True)
    w.add_argument("--timeout-min", type=float, default=None)
    sub.add_parser("usage", help="agy's Gemini quota and whether `start` would refuse").add_argument("--json", action="store_true")
    sub.add_parser("stop").add_argument("--story", type=story_id, required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "_run":
            return cmd_run(a)
        root = repo_root(a.repo)
        if a.config_file:
            a.config_file = str(Path(a.config_file).resolve())
        cfg = load_cfg(root, a.config_file)
        fn = {"start": cmd_start, "resume": cmd_resume, "status": cmd_status, "report": cmd_report,
              "wait": cmd_wait, "usage": cmd_usage, "stop": cmd_stop}[a.cmd]
        return fn(a, root, cfg)
    except QuotaRefused:
        return EXIT_QUOTA
    except LauncherError as e:
        print(f"agy_task: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
