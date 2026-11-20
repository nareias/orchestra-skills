"""Shared code for codex_task.py and claude_task.py: run one story on the OTHER harness as a worker subagent.

A lead in one harness (Claude Code or Codex) starts a headless run of the other harness for one story. The run lives in
its own git worktree, ends with a final message that is its report (first line DONE, BLOCKED, FAILED or QUESTION, the
same format as the orchestra-worker report), and is continued with `resume`. No cross-session messaging: the lead reads
the report and sends follow-ups as new turns of the same session.

Nothing here knows a project. The repo, base branch, worktree and run folders, hooks and backlog command come from
arguments or an optional `.orchestra/launchers.json` in the repo (see launchers/README.md).

Guards, kept light on purpose: the harness runs in its auto-approve mode (never a bypass of its sandbox or permissions),
only inside a linked git worktree (the launcher refuses the main checkout), and with a pre-push hook that refuses
force-pushes and pushes to protected branches unless the lead passes --allow-protected-push.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
CREATE_NO_WINDOW = 0x08000000
RESULT_RE = re.compile(r"^\s*[*`_#>\s]*(DONE|BLOCKED|FAILED|QUESTION)\b")
FORBIDDEN = ("--dangerously-bypass-approvals-and-sandbox", "--dangerously-skip-permissions",
             "--allow-dangerously-skip-permissions", "danger-full-access", "bypassPermissions")
DEFAULT_TIMEOUT_MIN = 240
CONFIG_NAME = "launchers.json"


class LauncherError(RuntimeError):
    pass


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- processes (always windowless)

def _flags() -> int:
    return CREATE_NO_WINDOW if sys.platform == "win32" else 0


def run(cmd, cwd=None, timeout=120, env=None):
    return subprocess.run([str(c) for c in cmd], cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout,
                          creationflags=_flags(), encoding="utf-8", errors="replace")


def git(cwd, *args, timeout=300):
    return run(["git", "-C", str(cwd), *args], timeout=timeout)


def alive(pid) -> bool:
    if not pid:
        return False
    if sys.platform == "win32":
        out = run(["tasklist", "/FI", f"PID eq {int(pid)}", "/FO", "CSV", "/NH"]).stdout
        return f'"{int(pid)}"' in out
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def kill_tree(pid: int) -> None:
    if sys.platform == "win32":
        run(["taskkill", "/T", "/F", "/PID", str(pid)])
    else:
        try:
            os.killpg(os.getpgid(pid), 9)
        except OSError:
            pass


# ---------------------------------------------------------------- repo, config, worktree

def repo_paths(start: Path) -> tuple[Path, Path]:
    """(main checkout, git common dir) for any directory in the repo or one of its worktrees."""
    p = git(start, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if p.returncode != 0 or not p.stdout.strip():
        raise LauncherError(f"{start} is not inside a git repo: {p.stderr.strip()}")
    common = Path(p.stdout.strip())
    return common.parent, common


def load_config(root: Path, explicit: str | None) -> dict:
    path = Path(explicit) if explicit else root / ".orchestra" / CONFIG_NAME
    if not path.is_file():
        if explicit:
            raise LauncherError(f"config file {path} not found")
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as e:
        raise LauncherError(f"{path} is not valid JSON: {e}")


def is_linked_worktree(wt: Path, root: Path) -> bool:
    gd = git(wt, "rev-parse", "--path-format=absolute", "--git-dir").stdout.strip()
    cd = git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    return bool(gd) and bool(cd) and Path(gd).resolve() != Path(cd).resolve() and wt.resolve() != root.resolve()


def require_worktree(wt: Path, root: Path) -> None:
    if not is_linked_worktree(wt, root):
        raise LauncherError(f"refusing to run: {wt} is not a linked git worktree (the main checkout is never a worker's home)")


def make_worktree(root: Path, wt_dir: Path, name: str, branch: str, base: str) -> Path:
    wt = wt_dir / name
    if wt.exists():
        cur = git(wt, "branch", "--show-current").stdout.strip()
        if cur != branch:
            raise LauncherError(f"{wt} exists on branch {cur!r}, not {branch!r}: remove it with `git worktree remove` first")
        return wt
    git(root, "fetch", "origin", "--quiet")
    remote = git(root, "ls-remote", "--heads", "origin", branch).stdout.strip()
    if remote:  # continuing a pushed branch
        cmd = ["worktree", "add", "-B", branch, str(wt), f"origin/{branch}"]
    else:
        cmd = ["worktree", "add", "--no-track", "-b", branch, str(wt), base]
    wt_dir.mkdir(parents=True, exist_ok=True)
    p = git(root, *cmd, timeout=600)
    if p.returncode != 0:
        raise LauncherError(f"git worktree add failed: {p.stderr.strip()}")
    return wt


def ignore_locally(common: Path, pattern: str) -> None:
    """Keep run and worktree folders out of `git status` without touching a tracked .gitignore."""
    ex = common / "info" / "exclude"
    ex.parent.mkdir(parents=True, exist_ok=True)
    cur = ex.read_text(encoding="utf-8") if ex.exists() else ""
    if pattern not in cur.splitlines():
        ex.write_text(cur + ("" if cur.endswith("\n") or not cur else "\n") + pattern + "\n", encoding="utf-8")


def guard_env(run_dir: Path, wt: Path, protected: list[str], allow_protected: bool, hooks_override: str | None) -> dict:
    """Environment that points git at a per-run hooks folder: the guard as pre-push, plus a shim for every other hook
    of the repo's own hooks folder so its pre-commit and the like keep running. Env-only, so the shared repo config
    (and the main checkout) are untouched."""
    hooks = run_dir / "hooks"
    hooks.mkdir(exist_ok=True)
    configured = hooks_override or git(wt, "config", "--get", "core.hooksPath").stdout.strip()
    repo_hooks = Path(configured) if configured else Path(git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()) / "hooks"
    if not repo_hooks.is_absolute():
        repo_hooks = wt / repo_hooks
    for f in repo_hooks.glob("*") if repo_hooks.is_dir() else []:
        if f.is_file() and f.name != "pre-push" and not f.name.endswith(".sample"):
            shim = hooks / f.name
            shim.write_bytes(f'#!/bin/sh\nexec "{f.as_posix()}" "$@"\n'.encode())
    guard = (HERE / "hooks" / "pre-push").read_bytes().replace(b"\r\n", b"\n")
    (hooks / "pre-push").write_bytes(guard)
    env = dict(os.environ)
    env.update({"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": hooks.as_posix(),
                "ORCHESTRA_PROTECTED_BRANCHES": " ".join(protected),
                "ORCHESTRA_CHAIN_HOOKS": repo_hooks.as_posix()})
    if allow_protected:
        env["ORCHESTRA_ALLOW_PROTECTED_PUSH"] = "1"
    else:
        env.pop("ORCHESTRA_ALLOW_PROTECTED_PUSH", None)
    return env


# ---------------------------------------------------------------- run folders and status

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


def result_of(message: str) -> str | None:
    for line in (message or "").splitlines():
        if line.strip():
            m = RESULT_RE.match(line)
            return m.group(1) if m else None
    return None


def save_status(run_dir: Path, st: dict) -> None:
    tmp = run_dir / "status.json.tmp"
    tmp.write_text(json.dumps(st, indent=1), encoding="utf-8")
    os.replace(tmp, run_dir / "status.json")


def load_status(run_dir: Path) -> dict:
    try:
        st = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    try:
        st["last_event"] = datetime.fromtimestamp((run_dir / "events.jsonl").stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except OSError:
        pass
    return st


def story_runs(runs: Path, harness: str, story: str | None = None) -> list[Path]:
    if not runs.is_dir():
        return []
    prefix = f"{harness}-" + (f"{story}-" if story else "")
    return sorted((p for p in runs.iterdir() if p.is_dir() and p.name.startswith(prefix)), key=lambda p: p.name)


def latest_run(runs: Path, harness: str, story: str) -> Path:
    found = story_runs(runs, harness, story)
    if not found:
        raise LauncherError(f"no {harness} run for story {story} under {runs}")
    return found[-1]


def describe(st: dict) -> str:
    state = st.get("state", "?")
    if state == "running" and not alive(st.get("pid")):
        state = "gone (the harness exited without the launcher recording it)" if not alive(st.get("launcher_pid")) else "finishing"
    bits = [f"#{st.get('story')}", state]
    if st.get("exit_code") is not None:
        bits.append(f"exit {st['exit_code']}")
    if st.get("result"):
        bits.append(st["result"])
    bits.append(f"turn {len(st.get('turns') or [])}")
    if st.get("last_event"):
        bits.append(f"last event {st['last_event']}")
    bits += [str(st.get("model") or "default model"), str(st.get("run_dir", ""))]
    return "  ".join(bits)


# ---------------------------------------------------------------- the worker brief

def wrap_brief(task: str, *, harness_name: str, skill_hint: str, story: str, branch: str, wt: Path, backlog_cmd: str | None,
               notes: list[str], allow_protected: bool) -> str:
    push = ("Pushes to the protected branches are allowed for this run only because the lead opted in."
            if allow_protected else
            "A pre-push hook refuses force-pushes and any push to a protected branch (main, prod). Never work around it.")
    backlog = f"- Backlog command: `{backlog_cmd}`. Use it, not hand-rolled tracker calls.\n" if backlog_cmd else ""
    extra = "".join(f"- {n}\n" for n in notes)
    return f"""{skill_hint} You are a {harness_name} worker subagent for an orchestra lead, run headless for story {story}. Nobody watches this session: the lead reads your final message as your report.

- Work only in this worktree, {wt}, on branch `{branch}`. Never edit the main checkout or other branches.
- Push WIP after each working step and at least every 15 minutes: `git push -u origin HEAD:refs/heads/{branch}`. {push}
- Open the PR with `Closes #{story}` (or the tracker's equivalent) when the TASK says to.
- Never write the orchestra inboxes, queue or state files.
{backlog}{extra}- If a step you need is refused by the sandbox or permission mode, stop and report BLOCKED {story} with the exact command, the refusal text, and what would unblock it. The lead resolves it (widens the run, changes the approach) and resumes this session. Do not ask the user.
- Nobody answers questions mid-run. Take a sensible default and list it under Assumptions, or end with QUESTION {story} and the options; the lead answers with a follow-up turn in this session.
- Your final message is your report. First line: `DONE {story}: <one line>`, `BLOCKED {story}: ...`, `FAILED {story}: ...` or `QUESTION {story}: ...`. Then cover the files changed, the branch and commits and whether they are pushed, how you verified, assumptions, the next step, anything the lead should check, and end with these two lines:
  Done-when: met | closer | no closer. <one line why, against the TASK's Done when>
  Next: <the next try> | stuck: <why>

The lead's TASK:

{task.strip()}
"""


# ---------------------------------------------------------------- one turn

class Harness:
    """What differs per harness. Subclasses live in codex_task.py and claude_task.py."""
    name = "?"
    display = "?"
    skill_hint = ""

    def find_exe(self) -> Path: raise NotImplementedError
    def preflight(self, exe: Path) -> str: raise NotImplementedError
    def build_args(self, exe, *, wt, last_message, model, effort, roots, extra, session) -> list[str]: raise NotImplementedError
    def session_id(self, events: list[dict]) -> str | None: raise NotImplementedError
    def final_message(self, events: list[dict], last_message: Path) -> str: raise NotImplementedError
    def errors(self, events: list[dict]) -> list[str]: raise NotImplementedError
    def pick_model(self, a) -> tuple[str | None, str | None]: raise NotImplementedError
    def usage(self, runs: list[Path]) -> dict: raise NotImplementedError


def check_args(args: list[str]) -> None:
    bad = [a for a in args if any(f in a for f in FORBIDDEN)]
    if bad:
        raise LauncherError(f"refusing to run without the harness's sandbox or permission checks: {bad}")


def run_turn(h: Harness, run_dir: Path, st: dict, args: list[str], stdin_file: Path, timeout_min: float, kind: str, env: dict) -> int:
    check_args(args)
    turn = {"n": len(st.setdefault("turns", [])) + 1, "kind": kind, "started": now_iso(), "argv": [str(a) for a in args[1:]]}
    st["turns"].append(turn)
    events_path, stderr_path, stop_file = run_dir / "events.jsonl", run_dir / "stderr.log", run_dir / "stop-request"
    stop_file.unlink(missing_ok=True)
    before = len(read_jsonl(events_path))
    stderr_offset = stderr_path.stat().st_size if stderr_path.exists() else 0
    with open(stdin_file, "rb") as fin, open(events_path, "ab") as fout, open(stderr_path, "ab") as ferr:
        kw = {"creationflags": CREATE_NO_WINDOW} if sys.platform == "win32" else {"start_new_session": True}
        p = subprocess.Popen([str(a) for a in args], stdin=fin, stdout=fout, stderr=ferr, cwd=st["worktree"], env=env, **kw)
        st.update({"state": "running", "pid": p.pid, "launcher_pid": os.getpid(), "exit_code": None, "result": None, "ended": None})
        save_status(run_dir, st)
        deadline, how = time.monotonic() + timeout_min * 60, None
        while p.poll() is None:
            if time.monotonic() > deadline:
                how = "timeout"
            elif stop_file.exists():
                how = "stopped"
            if how:
                kill_tree(p.pid)
                try:
                    p.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    pass
                break
            if not st.get("session_id"):
                sid = h.session_id(read_jsonl(events_path))
                if sid:
                    st["session_id"] = sid
                    save_status(run_dir, st)
            time.sleep(1)
        code = p.poll()
    events = read_jsonl(events_path)
    st["session_id"] = st.get("session_id") or h.session_id(events)
    last = run_dir / "last-message.md"
    if how is None:
        msg = h.final_message(events[before:], last)
        if msg and not last.exists():
            last.write_text(msg, encoding="utf-8")
    message = last.read_text(encoding="utf-8", errors="replace") if last.exists() else ""
    exit_code = {"timeout": 124, "stopped": 130}.get(how, code)
    stderr_tail = stderr_path.read_bytes()[stderr_offset:].decode("utf-8", errors="replace").strip().splitlines()[-5:] if stderr_path.exists() else []
    turn.update({"ended": now_iso(), "exit_code": exit_code, "state": how or "exited", "result": result_of(message),
                 "errors": h.errors(events[before:])[-5:], "stderr_tail": stderr_tail if exit_code else []})
    st.update({"state": how or "exited", "exit_code": exit_code, "ended": turn["ended"], "result": turn["result"]})
    save_status(run_dir, st)
    return exit_code


# ---------------------------------------------------------------- commands

class Ctx:
    def __init__(self, h: Harness, a):
        self.h, self.a = h, a
        self.root, self.common = repo_paths(Path(a.repo or os.getcwd()))
        self.cfg = load_config(self.root, a.config_file)
        base = self.root / ".orchestra"
        self.runs = Path(self.cfg.get("runs_dir") or base / "runs")
        self.wt_dir = Path(self.cfg.get("worktrees_dir") or base / "worktrees")
        self.protected = list(self.cfg.get("protected_branches") or ["main", "prod"])
        self.backlog_cmd = self.cfg.get("backlog_cmd")
        self.notes = list(self.cfg.get("worker_notes") or [])
        self.extra_roots = [str(Path(p)) for p in self.cfg.get("extra_writable") or []]
        for d in (self.runs, self.wt_dir):
            try:
                ignore_locally(self.common, "/" + d.resolve().relative_to(self.root.resolve()).as_posix() + "/")
            except ValueError:
                pass


def cmd_start(c: Ctx) -> int:
    a, h = c.a, c.h
    exe = h.find_exe()
    version = h.preflight(exe)
    model, effort = h.pick_model(a)
    wt = make_worktree(c.root, c.wt_dir, f"{h.name}-{a.story}", a.branch, a.base or c.cfg.get("base") or "origin/main")
    require_worktree(wt, c.root)
    gitdir = git(wt, "rev-parse", "--absolute-git-dir").stdout.strip()
    roots = list(dict.fromkeys([str(c.common), gitdir] + c.extra_roots + [str(Path(d).resolve()) for d in a.add_dir]))
    run_dir = c.runs / f"{h.name}-{a.story}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    run_dir.mkdir(parents=True)
    task = Path(a.brief).read_text(encoding="utf-8-sig")
    (run_dir / "brief.md").write_text(wrap_brief(task, harness_name=h.display, skill_hint=h.skill_hint, story=a.story, branch=a.branch,
                                                 wt=wt, backlog_cmd=c.backlog_cmd, notes=c.notes, allow_protected=a.allow_protected_push),
                                      encoding="utf-8")
    env = guard_env(run_dir, wt, c.protected, a.allow_protected_push, c.cfg.get("hooks_path"))
    st = {"harness": h.name, "story": a.story, "branch": a.branch, "worktree": str(wt), "run_dir": str(run_dir), "model": model,
          "effort": effort, "exe": str(exe), "version": version, "roots": roots, "extra": list(a.extra), "started": now_iso(),
          "allow_protected_push": a.allow_protected_push, "protected": c.protected, "turns": []}
    save_status(run_dir, st)
    args = h.build_args(exe, wt=wt, last_message=run_dir / "last-message.md", model=model, effort=effort, roots=roots,
                        extra=st["extra"], session=None)
    print(f"{h.name} run {run_dir.name}: {model or 'default model'}/{effort or 'default effort'} in {wt}", flush=True)
    code = run_turn(h, run_dir, st, args, run_dir / "brief.md", a.timeout_min, "start", env)
    print(describe(load_status(run_dir)))
    return 0 if code == 0 else 1


def cmd_resume(c: Ctx) -> int:
    a, h = c.a, c.h
    run_dir = latest_run(c.runs, h.name, a.story)
    st = load_status(run_dir)
    if st.get("state") == "running" and alive(st.get("pid")):
        raise LauncherError(f"run {run_dir.name} is still running (pid {st.get('pid')}); wait for it or `stop` it")
    if not st.get("session_id"):
        raise LauncherError(f"run {run_dir.name} has no session id to resume")
    wt = Path(st["worktree"])
    require_worktree(wt, c.root)
    exe = h.find_exe()
    h.preflight(exe)
    n = len(st.get("turns") or []) + 1
    msg = run_dir / f"message-{n}.md"
    shutil.copyfile(a.message, msg)
    last = run_dir / "last-message.md"
    if last.exists():  # moved, so a turn that times out or is stopped leaves no stale final message
        os.replace(last, run_dir / f"last-message-{n - 1}.md")
    st["roots"] = list(dict.fromkeys(st["roots"] + [str(Path(d).resolve()) for d in a.add_dir]))
    st["extra"] = list(dict.fromkeys(st.get("extra", []) + list(a.extra)))
    allow = bool(st.get("allow_protected_push")) or a.allow_protected_push
    st["allow_protected_push"] = allow
    env = guard_env(run_dir, wt, st.get("protected") or c.protected, allow, c.cfg.get("hooks_path"))
    args = h.build_args(exe, wt=wt, last_message=last, model=st.get("model"), effort=st.get("effort"), roots=st["roots"],
                        extra=st["extra"], session=st["session_id"])
    print(f"{h.name} run {run_dir.name}: turn {n} into session {st['session_id']}", flush=True)
    code = run_turn(h, run_dir, st, args, msg, a.timeout_min, "resume", env)
    print(describe(load_status(run_dir)))
    return 0 if code == 0 else 1


def cmd_status(c: Ctx) -> int:
    runs = story_runs(c.runs, c.h.name, c.a.story)
    if c.a.json:
        print(json.dumps([load_status(r) for r in runs], indent=1))
        return 0
    if not runs:
        print(f"no {c.h.name} runs")
    for r in runs:
        print(describe(load_status(r)))
    return 0


def cmd_report(c: Ctx) -> int:
    run_dir = latest_run(c.runs, c.h.name, c.a.story)
    st = load_status(run_dir)
    last = run_dir / "last-message.md"
    turn = (st.get("turns") or [{}])[-1]
    if not last.exists():
        print(f"no final message ({describe(st)})")
        for x in turn.get("errors") or []:
            print(f"error: {x}")
        for x in turn.get("stderr_tail") or []:
            print(f"stderr: {x}")
        return 1
    print(last.read_text(encoding="utf-8", errors="replace").rstrip())
    if turn.get("errors"):
        print(f"\n--- {c.h.name}_task.py: errors in turn {turn.get('n')} ---")
        for x in turn["errors"]:
            print(f"error: {x}")
    if turn.get("state") in ("timeout", "stopped"):
        print(f"\n--- {c.h.name}_task.py: turn {turn.get('n')} {turn['state']} ---")
    return 0


def cmd_usage(c: Ctx) -> int:
    snap = c.h.usage(story_runs(c.runs, c.h.name))
    print(json.dumps(snap, indent=1))
    return 0 if "error" not in snap else 1


def cmd_stop(c: Ctx) -> int:
    run_dir = latest_run(c.runs, c.h.name, c.a.story)
    st = load_status(run_dir)
    if st.get("state") != "running":
        print(describe(st))
        return 0
    (run_dir / "stop-request").write_text(now_iso(), encoding="utf-8")
    if alive(st.get("launcher_pid")):
        for _ in range(60):
            time.sleep(1)
            if load_status(run_dir).get("state") != "running":
                break
    st = load_status(run_dir)
    if st.get("state") == "running":  # no launcher left to record it
        kill_tree(int(st["pid"]))
        st.update({"state": "stopped", "exit_code": 130, "ended": now_iso()})
        save_status(run_dir, st)
    print(describe(st))
    return 0


def main(h: Harness, argv=None) -> int:
    ap = argparse.ArgumentParser(description=f"Run one story on a headless {h.display} worker subagent for an orchestra lead.")
    ap.add_argument("--repo", help="any path in the repo (default: the current directory)")
    ap.add_argument("--config-file", help=f"launcher config JSON (default: <repo>/.orchestra/{CONFIG_NAME} if present)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start", help="create the worktree and run the brief; stays in the foreground until the worker ends")
    s.add_argument("--story", required=True, help="story id (issue number or key)")
    s.add_argument("--brief", required=True, help="file holding the TASK brief")
    s.add_argument("--branch", required=True)
    s.add_argument("--base", default=None, help="branch to cut from (default: config base, else origin/main)")
    s.add_argument("--difficulty", default=None, help="routine or hard: picks model and effort")
    s.add_argument("--model", default=None)
    s.add_argument("--effort", default=None)
    r = sub.add_parser("resume", help="send a follow-up message into the same session")
    r.add_argument("--story", required=True)
    r.add_argument("--message", required=True, help="file holding the follow-up")
    for p in (s, r):
        p.add_argument("--timeout-min", type=float, default=DEFAULT_TIMEOUT_MIN)
        p.add_argument("--add-dir", action="append", default=[], help="another writable directory (repeatable)")
        p.add_argument("--extra", action="append", default=[], help="an extra harness CLI argument (repeatable)")
        p.add_argument("--allow-protected-push", action="store_true",
                       help="let this run push to the protected branches (automated promotion only; force-pushes stay refused)")
    st = sub.add_parser("status")
    st.add_argument("--story")
    st.add_argument("--json", action="store_true")
    sub.add_parser("report", help="print the final message").add_argument("--story", required=True)
    sub.add_parser("usage")
    sub.add_parser("stop").add_argument("--story", required=True)
    a = ap.parse_args(argv)
    fn = {"start": cmd_start, "resume": cmd_resume, "status": cmd_status, "report": cmd_report, "usage": cmd_usage, "stop": cmd_stop}[a.cmd]
    try:
        return fn(Ctx(h, a))
    except LauncherError as e:
        print(f"{h.name}_task: {e}", file=sys.stderr)
        return 2
