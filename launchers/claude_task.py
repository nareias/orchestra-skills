"""Run one story on a headless Claude Code worker subagent, for a Codex lead (or any lead).

    python launchers/claude_task.py start --story <id> --brief <file> --branch <name> [--base origin/main]
                                          [--difficulty routine|hard] [--model M] [--effort E] [--timeout-min N]
                                          [--add-dir DIR]... [--extra CLI-ARG]... [--allow-protected-push]
    python launchers/claude_task.py status [--story <id>] [--json]
    python launchers/claude_task.py report --story <id>
    python launchers/claude_task.py resume --story <id> --message <file> [same options]
    python launchers/claude_task.py usage
    python launchers/claude_task.py stop --story <id>

`start` and `resume` stay in the foreground until the worker ends; run them as a background command and read the report
when it finishes. Runs `claude -p --output-format stream-json --verbose --permission-mode auto`, hidden, in its own
worktree, brief on stdin. The final `result` message is the report (`report` prints it); the session id is kept for
`resume` (`--resume <id>`). Never a bypass of permissions: the launcher refuses `--dangerously-skip-permissions`
and `bypassPermissions`. Shared code and options: orchestra_launch.py, README.md.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import orchestra_launch as ol  # noqa: E402

# Difficulty -> (model, effort), the Claude column of the usual worker routing table. Override with --model / --effort.
ROUTING = {"routine": ("sonnet", "medium"), "hard": ("opus", "high")}


class Claude(ol.Harness):
    name = "claude"
    display = "Claude Code"
    skill_hint = "Use the orchestra-worker skill."

    def find_exe(self) -> Path:
        override = (os.environ.get("CLAUDE_EXE") or "").strip()
        found = override or shutil.which("claude")
        if not found or not Path(found).is_file():
            raise ol.LauncherError("claude CLI not found: install Claude Code or set CLAUDE_EXE")
        return Path(found)

    def preflight(self, exe: Path) -> str:
        p = ol.run([exe, "--version"], timeout=60)
        if p.returncode != 0:
            raise ol.LauncherError(f"`claude --version` failed: {(p.stderr or p.stdout).strip()}")
        return p.stdout.strip()

    def pick_model(self, a):
        model, effort = ROUTING.get((a.difficulty or "").strip().lower(), (None, None))
        return a.model or model, a.effort or effort

    def build_args(self, exe, *, wt, last_message, model, effort, roots, extra, session):
        args = [str(exe), "-p", "--output-format", "stream-json", "--verbose", "--permission-mode", "auto"]
        if model:
            args += ["--model", model]
        if effort:
            args += ["--effort", effort]
        if roots:
            args += ["--add-dir", *roots]
        if session:
            args += ["--resume", session]
        return args + list(extra)

    def session_id(self, events):
        for e in events:
            if e.get("session_id"):
                return e["session_id"]
        return None

    def _result(self, events):
        res = [e for e in events if e.get("type") == "result"]
        return res[-1] if res else None

    def final_message(self, events, last_message):
        r = self._result(events)
        return (r.get("result") or "") if r else ""

    def errors(self, events):
        out = []
        r = self._result(events)
        if r and (r.get("is_error") or str(r.get("subtype", "")).startswith("error")):
            out.append(str(r.get("result") or r.get("subtype")))
        return out

    def usage(self, runs):
        cost, turns = 0.0, 0
        for run_dir in runs:
            for e in ol.read_jsonl(run_dir / "events.jsonl"):
                if e.get("type") == "result":
                    cost += float(e.get("total_cost_usd") or 0)
                    turns += 1
        return {"note": "Plan windows (5-hour, weekly) are not exposed by the CLI; read them in the Claude app or "
                        "mcp__ccd_session_mgmt__get_usage. This sums the cost the launched runs reported.",
                "runs": len(runs), "result_events": turns, "reported_cost_usd": round(cost, 4)}


if __name__ == "__main__":
    sys.exit(ol.main(Claude()))
