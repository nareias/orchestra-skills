"""Run one story on a headless Codex worker subagent, for a Claude Code lead (or any lead).

    python launchers/codex_task.py start --story <id> --brief <file> --branch <name> [--base origin/main]
                                         [--difficulty routine|hard] [--model M] [--effort E] [--timeout-min N]
                                         [--add-dir DIR]... [--extra CLI-ARG]... [--allow-protected-push]
    python launchers/codex_task.py status [--story <id>] [--json]
    python launchers/codex_task.py report --story <id>
    python launchers/codex_task.py resume --story <id> --message <file> [same options]
    python launchers/codex_task.py usage
    python launchers/codex_task.py stop --story <id>

`start` and `resume` stay in the foreground until the worker ends; run them as a background command and read the report
when it finishes. Runs `codex --approve-for-me -s workspace-write -c sandbox_workspace_write.network_access=true ... exec`,
hidden, in its own worktree, brief on stdin: the workspace-write sandbox with network on, the worktree and the repo's git
dir writable, and out-of-sandbox requests sent to Codex's automatic review. Never
`--dangerously-bypass-approvals-and-sandbox` or `danger-full-access`: the launcher refuses both. The final message is the
report; the thread id is kept for `resume`. Codex's own login stays where Codex put it: this script only calls the CLI.
Shared code and options: orchestra_launch.py, README.md.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import orchestra_launch as ol  # noqa: E402

EFFORT = {"routine": "low", "hard": "high"}
DEFAULT_EFFORT = "medium"


def toml_str(s: str) -> str:
    s = str(s)
    return f"'{s}'" if "'" not in s and "\n" not in s else json.dumps(s)


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def find_rollout(thread: str) -> Path | None:
    base = codex_home() / "sessions"
    hits = sorted(base.rglob(f"rollout-*-{thread}.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True) if thread and base.is_dir() else []
    return hits[0] if hits else None


def rate_limits(rollout: list[dict]) -> dict | None:
    """Newest rate-limit snapshot in a rollout, sorted into the 5-hour and weekly windows by window_minutes."""
    def win(w):
        if not isinstance(w, dict) or w.get("used_percent") is None:
            return None
        r = w.get("resets_at")
        return {"used_percent": float(w["used_percent"]), "window_minutes": w.get("window_minutes"),
                "resets_at": datetime.fromtimestamp(int(r), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if r else None}
    for r in reversed(rollout):
        p = r.get("payload") or {}
        rl = p.get("rate_limits") if p.get("type") == "token_count" else None
        if isinstance(rl, dict):
            ws = [w for w in (win(rl.get("primary")), win(rl.get("secondary"))) if w]
            return {"as_of": r.get("timestamp"), "plan_type": rl.get("plan_type"),
                    "five_hour": next((w for w in ws if w["window_minutes"] and int(w["window_minutes"]) <= 360), None),
                    "weekly": next((w for w in ws if w["window_minutes"] and int(w["window_minutes"]) >= 1440), None),
                    "limit_reached": rl.get("rate_limit_reached_type")}
    return None


class Codex(ol.Harness):
    name = "codex"
    display = "Codex"
    skill_hint = "Use $orchestra-worker."

    def find_exe(self) -> Path:
        override = (os.environ.get("CODEX_EXE") or "").strip()
        if override:
            if not Path(override).is_file():
                raise ol.LauncherError(f"CODEX_EXE={override} is not a file")
            return Path(override)
        on_path = shutil.which("codex")
        if on_path:
            return Path(on_path)
        base = Path(os.environ.get("LOCALAPPDATA") or "") / "OpenAI" / "Codex" / "bin"  # the desktop app's bundled CLI
        found = sorted(base.glob("*/codex.exe"), key=lambda p: p.stat().st_mtime, reverse=True) if base.is_dir() else []
        if not found:
            raise ol.LauncherError("codex CLI not found: install Codex or set CODEX_EXE")
        return found[0]

    def preflight(self, exe: Path) -> str:
        p = ol.run([exe, "login", "status"], timeout=60)
        text = (p.stdout + p.stderr).strip()
        if p.returncode != 0 or "logged in" not in text.lower() or "not logged in" in text.lower():
            raise ol.LauncherError(f"Codex is not logged in ({text.splitlines()[0] if text else 'no output'}): sign in once in the Codex app or CLI")
        return ol.run([exe, "--version"], timeout=60).stdout.strip()

    def pick_model(self, a):
        return a.model, a.effort or EFFORT.get((a.difficulty or "").strip().lower(), DEFAULT_EFFORT)

    def build_args(self, exe, *, wt, last_message, model, effort, roots, extra, session):
        # Global options go before `exec` so `exec resume` (which lacks -C and -s) runs in the same mode as the first turn.
        args = [str(exe), "--approve-for-me", "-s", "workspace-write", "-C", str(wt),
                "-c", "sandbox_workspace_write.network_access=true",
                "-c", "sandbox_workspace_write.writable_roots=[" + ", ".join(toml_str(r) for r in roots) + "]"]
        if model:
            args += ["-m", model]
        if effort:
            args += ["-c", f'model_reasoning_effort="{effort}"']
        if sys.platform == "win32":  # without these the exec CLI picks no Windows sandbox backend and runs read-only
            args += ["-c", "features.prefer_mxc=true", "-c", "features.windows_sandbox_service=true"]
        for e in extra:
            args += ["-c", e]
        args += ["exec"] + (["resume"] if session else []) + ["--json", "-o", str(last_message)]
        return args + ([session, "-"] if session else ["-"])

    def session_id(self, events):
        return next((e["thread_id"] for e in events if e.get("type") == "thread.started" and e.get("thread_id")), None)

    def final_message(self, events, last_message):
        return last_message.read_text(encoding="utf-8", errors="replace") if last_message.exists() else ""

    def errors(self, events):
        out = []
        for e in events:
            if e.get("type") == "error":
                out.append(str(e.get("message") or e))
            elif e.get("type") == "turn.failed":
                err = e.get("error")
                out.append(str(err.get("message") if isinstance(err, dict) else err or e))
        return out

    def usage(self, runs):
        for run_dir in reversed(runs):
            sid = ol.load_status(run_dir).get("session_id") or ""
            path = find_rollout(sid)
            snap = rate_limits(ol.read_jsonl(path)) if path else None
            if snap:
                return {"source": str(path), **snap}
        base = codex_home() / "sessions"
        recent = sorted(base.rglob("rollout-*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:20] if base.is_dir() else []
        for path in recent:
            snap = rate_limits(ol.read_jsonl(path))
            if snap:
                return {"source": str(path), **snap}
        return {"error": "no Codex rate-limit snapshot found"}


if __name__ == "__main__":
    sys.exit(ol.main(Codex()))
