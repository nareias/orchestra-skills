"""Tests for agy_task.py against a fake agy (tests/fake_agy.py): no quota spent, no network, no WMI.

    python -m pytest launchers/tests -q -p no:cacheprovider        (from the repo root; needs pytest and git)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import agy_task  # noqa: E402

FAKE = HERE / "fake_agy.py"
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def git(*args, cwd):
    p = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=str(cwd),
                       capture_output=True, text=True, creationflags=NO_WINDOW)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


@pytest.fixture
def env(tmp_path, monkeypatch):
    """An isolated git config, the fake agy, and the in-process runner."""
    gcfg = tmp_path / "gitconfig"
    gcfg.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gcfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("AGY_EXE", str(FAKE))
    monkeypatch.setenv("AGY_TASK_INPROCESS", "1")
    cfg = tmp_path / "fake.json"
    state = {"path": cfg, "log": tmp_path / "fake-log.jsonl"}

    def configure(**kw):
        data = {"log": str(state["log"]), **kw}
        cfg.write_text(json.dumps(data), encoding="utf-8")
        Path(str(cfg) + ".n").unlink(missing_ok=True)
        state["log"].unlink(missing_ok=True)  # each configure starts a fresh record of what the fake received

    configure()
    monkeypatch.setenv("FAKE_AGY_CONFIG", str(cfg))
    state["configure"] = configure
    claude_dir = tmp_path / "claude-config"  # the end-to-end runs read these rules, never the machine's
    claude_dir.mkdir()
    (claude_dir / "settings.json").write_text(json.dumps({"permissions": {"allow": SYNTH_ALLOW, "deny": SYNTH_DENY}}),
                                              encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_dir))
    return state


# Synthetic rules shaped like the real ones, for the hermetic tests.
SYNTH_ALLOW = ["PowerShell(git push *)", "PowerShell(gh pr *)", "PowerShell(gh issue view *)",
               "PowerShell(gh issue comment *)", "Bash(npm run test:*)", "PowerShell(docker ps*)", "Edit(//c/x/**)"]
SYNTH_DENY = ["Bash", "PowerShell(git push origin main*)", "PowerShell(git push * HEAD:main*)",
              "PowerShell(git push --force*)", "PowerShell(gh pr merge * --admin*)"]


def fake_log(env) -> list[dict]:
    return agy_task.read_jsonl(env["log"])


def methods(env) -> list[str]:
    return [r["method"] for r in fake_log(env) if "method" in r]


@pytest.fixture
def repo(tmp_path, env):
    """A checkout with a bare origin and core.hooksPath = hooks/ holding the repo's own pre-push hook."""
    origin = tmp_path / "origin.git"
    git("init", "--bare", "-b", "main", str(origin), cwd=tmp_path)
    co = tmp_path / "checkout"
    git("init", "-b", "main", str(co), cwd=tmp_path)
    (co / ".gitignore").write_text("*.tmp\n", encoding="utf-8")
    (co / "AGENTS.md").write_text("# test repo\n", encoding="utf-8")
    (co / "hooks").mkdir()
    (co / "hooks" / "pre-push").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    git("add", ".", cwd=co)
    git("commit", "-m", "init", cwd=co)
    git("remote", "add", "origin", str(origin), cwd=co)
    git("push", "-u", "origin", "main", cwd=co)
    git("config", "core.hooksPath", "hooks", cwd=co)
    return co


def brief(tmp_path) -> str:
    p = tmp_path / "task.md"
    p.write_text("TASK 7: do the thing\nDone when: it is done\n", encoding="utf-8")
    return str(p)


def start(repo, tmp_path, *extra, story=7, difficulty="routine"):
    return agy_task.main(["--repo", str(repo), "start", "--story", str(story), "--brief", brief(tmp_path),
                          "--branch", f"feat/s{story}", "--difficulty", difficulty, *extra])


def run_dir(repo, story=7) -> Path:
    return agy_task.latest_run(repo, story)


# ---------------------------------------------------------------- the model table

def test_model_table():
    assert agy_task.pick_model("routine") == "gemini-4-hydrogen-high"
    assert agy_task.pick_model("hard") == "gemini-4-neon-high"
    assert agy_task.pick_model(None) == "gemini-4-hydrogen-high"  # missing: routine's
    assert agy_task.pick_model("unknown") == "gemini-4-hydrogen-high"
    assert agy_task.pick_model(" HARD ") == "gemini-4-neon-high"


def test_model_overrides():
    cfg = {"agy_models": {"Hard": "model-b"}}
    assert agy_task.pick_model("hard", cfg) == "model-b"
    assert agy_task.pick_model("routine", cfg) == "gemini-4-hydrogen-high"  # keys the config leaves out keep the default
    assert agy_task.pick_model("hard", cfg, " model-c ") == "model-c"  # --model wins
    assert agy_task.pick_model("hard", cfg, "") == "model-b"
    with pytest.raises(agy_task.LauncherError, match="agy_models"):
        agy_task.pick_model("hard", {"agy_models": ["model-b"]})


# ---------------------------------------------------------------- the quota gate

LOW_RE = re.compile(r"^AGY_QUOTA_LOW (5h|weekly) (\d+)% left at \d{4}-\d\d-\d\d \d\d:\d\d, "
                    r"resets \d{4}-\d\d-\d\d \d\d:\d\d; story #7 goes to another worker$")


def usage_text(weekly, five):
    return json.dumps({"command": {"data": {"groups": [
        {"name": "Gemini Models", "buckets": [
            {"window": "weekly", "remaining_fraction": weekly, "reset_time": "2026-12-11T15:01:00Z"},
            {"window": "5h", "remaining_fraction": five, "reset_time": "2026-12-04T20:01:00Z"}]}]}}})


@pytest.mark.parametrize("weekly,five,window", [(0.19, 0.9, "weekly"), (0.9, 0.19, "5h")])
def test_gate_refuses_at_19_percent(weekly, five, window):
    line = agy_task.quota_gate(agy_task.parse_usage(usage_text(weekly, five)), 7)
    m = LOW_RE.match(line or "")
    assert m, line
    assert m.group(1) == window and m.group(2) == "19"


@pytest.mark.parametrize("weekly,five", [(0.21, 0.9), (0.9, 0.21), (0.21, 0.21), (0.20, 0.20)])
def test_gate_passes_at_21_percent(weekly, five):
    assert agy_task.quota_gate(agy_task.parse_usage(usage_text(weekly, five)), 7) is None


def test_gate_names_the_lower_window_when_both_are_low():
    line = agy_task.quota_gate(agy_task.parse_usage(usage_text(0.15, 0.05)), 7)
    assert line.startswith("AGY_QUOTA_LOW 5h 5% left at ")


@pytest.mark.parametrize("weekly,five,window", [(0.19, 0.9, "weekly"), (0.9, 0.19, "5h")])
def test_start_refuses_on_low_quota(repo, tmp_path, env, capsys, weekly, five, window):
    env["configure"](usage_seq=[[weekly, five]])
    assert start(repo, tmp_path) == agy_task.EXIT_QUOTA == 3
    out = capsys.readouterr().out.strip().splitlines()
    assert any(LOW_RE.match(l) and f" {window} 19% " in l for l in out), out
    assert not agy_task.worktree_path(repo, 7).exists()  # refused before any worktree or run
    assert agy_task.story_runs(repo, 7) == []
    assert "acp" not in " ".join(methods(env))


@pytest.mark.parametrize("weekly,five", [(0.21, 0.9), (0.9, 0.21)])
def test_start_runs_at_21_percent(repo, tmp_path, env, capsys, weekly, five):
    env["configure"](usage_seq=[[weekly, five]])
    assert start(repo, tmp_path) == 0
    assert "AGY_QUOTA_LOW" not in capsys.readouterr().out


def test_resume_checks_the_gate(repo, tmp_path, env, capsys):
    assert start(repo, tmp_path) == 0
    env["configure"](usage_seq=[[0.9, 0.19]])
    msg = tmp_path / "msg.md"
    msg.write_text("carry on", encoding="utf-8")
    assert agy_task.main(["--repo", str(repo), "resume", "--story", "7", "--message", str(msg)]) == 3
    assert "AGY_QUOTA_LOW 5h 19% left" in capsys.readouterr().out


def test_quota_out_line(repo, tmp_path, env, capsys):
    env["configure"](scenario="quota_error", usage_seq=[[0.5, 0.5], [0.4, 0.0]])
    assert start(repo, tmp_path) == 1
    out = capsys.readouterr().out
    report = (run_dir(repo) / "last-message.md").read_text(encoding="utf-8")
    assert report.startswith("FAILED 7: agy ran out of Gemini quota")
    line = report.splitlines()[1]
    assert re.match(r"^AGY_QUOTA_OUT 5h 0% left at .+, resets .+; story #7 goes to another worker$", line), line
    assert line in out
    st = agy_task.load_status(run_dir(repo))
    assert st["result"] == "FAILED" and st["turns"][-1]["quota_line"] == line


def test_quota_out_from_error_text_alone():
    after = agy_task.parse_usage(usage_text(0.6, 0.3))
    line = agy_task.quota_out_line("You have exhausted your quota on this model.", after, 7)
    assert line.startswith("AGY_QUOTA_OUT 5h 30% left at ")
    assert agy_task.quota_out_line("network reset", after, 7) is None


# ---------------------------------------------------------------- a run end to end

def test_done_run(repo, tmp_path, env, capsys):
    env["configure"](usage_seq=[[0.9, 0.8], [0.89, 0.78]])
    assert start(repo, tmp_path) == 0
    out = capsys.readouterr().out
    assert "DONE 7: did it" in out
    run = run_dir(repo)
    st = agy_task.load_status(run)
    assert st["state"] == "exited" and st["exit_code"] == 0 and st["result"] == "DONE"
    assert st["session_id"] == "fake-session-1" and st["model"] == "gemini-4-hydrogen-high"
    turn = st["turns"][-1]
    assert turn["tokens"]["totalTokens"] == 1234 and turn["tokens_source"] == "acp session/prompt usage"
    assert turn["quota_before"]["five_hour"]["fraction"] == 0.8
    assert turn["quota_after"]["five_hour"]["fraction"] == 0.78
    assert turn["model_reported"] == "gemini-4-hydrogen" and turn["mode_reported"] == "auto"
    q = agy_task.read_jsonl(run / "quota.jsonl")
    assert [r["phase"] for r in q] == ["before", "after"] and q[1]["tokens"]["totalTokens"] == 1234
    # the order: model and auto mode are set before the prompt; the cwd is the story's worktree
    seq = methods(env)
    assert seq[:5] == ["initialize", "session/new", "session/set_model", "session/set_mode", "session/prompt"]
    log = fake_log(env)
    new = next(r for r in log if r.get("method") == "session/new")
    assert Path(new["params"]["cwd"]) == agy_task.worktree_path(repo, 7).resolve()
    assert next(r for r in log if r.get("method") == "session/set_model")["params"]["modelId"] == "gemini-4-hydrogen-high"
    assert next(r for r in log if r.get("method") == "session/set_mode")["params"]["modeId"] == "auto"
    prompt = next(r["prompt_text"] for r in log if "prompt_text" in r)
    assert "read the repo's AGENTS.md" in prompt and "TASK 7: do the thing" in prompt
    assert "Antigravity (agy) gemini-4-hydrogen-high" in prompt
    assert (run / "acp.jsonl").stat().st_size > 0
    # the agent's report is its last message, not the earlier "Working on it."
    assert (run / "last-message.md").read_text(encoding="utf-8").startswith("DONE 7: did it")
    # the run and its worktree live under .orchestra/, kept out of `git status` without touching .gitignore
    assert run.parent == repo / ".orchestra" / "runs" and re.fullmatch(r"agy-7-\d{8}T\d{6}Z", run.name)
    assert agy_task.worktree_path(repo, 7) == repo / ".orchestra" / "worktrees" / "agy-7"
    assert git("status", "--porcelain", cwd=repo) == ""


def test_agy_runs_with_the_pre_push_guard(repo, tmp_path, env):
    """git in the agent's shell is pointed at the run's own hooks folder: the launchers' pre-push guard, with the
    repo's own hooks chained. Pushes to protected branches are never opened up."""
    assert start(repo, tmp_path) == 0
    run = run_dir(repo)
    seen = next(r["env"] for r in fake_log(env) if "env" in r)
    assert seen["GIT_CONFIG_COUNT"] == "1" and seen["GIT_CONFIG_KEY_0"] == "core.hooksPath"
    assert Path(seen["GIT_CONFIG_VALUE_0"]) == run / "hooks"
    assert seen["ORCHESTRA_PROTECTED_BRANCHES"] == "main prod" and seen["ORCHESTRA_ALLOW_PROTECTED_PUSH"] is None
    guard = (Path(agy_task.__file__).resolve().parent / "hooks" / "pre-push").read_bytes().replace(b"\r\n", b"\n")
    assert (run / "hooks" / "pre-push").read_bytes() == guard
    assert agy_task.load_status(run)["protected"] == ["main", "prod"]


def test_model_option_overrides_the_table(repo, tmp_path, env):
    assert start(repo, tmp_path, "--model", "some-other-model", difficulty="hard") == 0
    log = fake_log(env)
    assert next(r for r in log if r.get("method") == "session/set_model")["params"]["modelId"] == "some-other-model"
    assert agy_task.load_status(run_dir(repo))["model"] == "some-other-model"


def test_config_file_sets_folders_models_notes_and_protected_branches(repo, tmp_path, env):
    cfg = tmp_path / "launchers.json"
    cfg.write_text(json.dumps({"runs_dir": str(tmp_path / "runs"), "worktrees_dir": str(tmp_path / "wts"),
                               "agy_models": {"routine": "model-a"}, "protected_branches": ["trunk"],
                               "backlog_cmd": "python tools/backlog.py",
                               "worker_notes": ["Run the unit tests before the PR."]}), encoding="utf-8")
    env["configure"](scenario="permissions", permission_commands=["git push origin HEAD:trunk"])
    rc = agy_task.main(["--repo", str(repo), "--config-file", str(cfg), "start", "--story", "7", "--brief",
                        brief(tmp_path), "--branch", "feat/s7", "--difficulty", "routine"])
    assert rc == 1  # the push to the configured protected branch is refused by the floor
    conf = json.loads(cfg.read_text(encoding="utf-8"))
    run = agy_task.latest_run(repo, 7, conf)
    assert run.parent == tmp_path / "runs" and not (repo / ".orchestra" / "runs").exists()
    st = agy_task.load_status(run)
    assert Path(st["worktree"]) == (tmp_path / "wts" / "agy-7").resolve() and st["protected"] == ["trunk"]
    assert st["model"] == "model-a" and st["result"] == "BLOCKED"
    req = st["turns"][-1]["permission_requests"][0]
    assert req["rule"] == "builtin-floor" and "a push to trunk" in req["reason"]
    log = fake_log(env)
    assert next(r["env"] for r in log if "env" in r)["ORCHESTRA_PROTECTED_BRANCHES"] == "trunk"
    prompt = next(r["prompt_text"] for r in log if "prompt_text" in r)
    assert "- Run the unit tests before the PR." in prompt and "`python tools/backlog.py`" in prompt
    assert "protected branch (trunk)" in prompt
    # the same command names the same run afterwards
    assert agy_task.main(["--repo", str(repo), "--config-file", str(cfg), "report", "--story", "7"]) == 0
    assert agy_task.story_runs(repo, 7) == []  # nothing under the default folder


def test_story_id_can_be_a_tracker_key(repo, tmp_path, env):
    assert start(repo, tmp_path, story="PROJ-12") == 0
    run = agy_task.latest_run(repo, "PROJ-12")
    assert re.fullmatch(r"agy-PROJ-12-\d{8}T\d{6}Z", run.name)
    assert Path(agy_task.load_status(run)["worktree"]).name == "agy-PROJ-12"
    assert agy_task.story_runs(repo, "PROJ-1") == [] and agy_task.story_runs(repo, "12") == []
    assert agy_task.story_runs(repo) == [run]
    for bad in ("../x", "a/b", "-x", "a b", ""):
        with pytest.raises(SystemExit):
            agy_task.main(["--repo", str(repo), "status", "--story", bad])


def test_hard_story_runs_on_neon(repo, tmp_path, env):
    assert start(repo, tmp_path, difficulty="hard") == 0
    log = fake_log(env)
    assert next(r for r in log if r.get("method") == "session/set_model")["params"]["modelId"] == "gemini-4-neon-high"


def test_permission_request_ends_blocked(repo, tmp_path, env, capsys):
    env["configure"](scenario="permission")
    assert start(repo, tmp_path) == 1
    report = (run_dir(repo) / "last-message.md").read_text(encoding="utf-8")
    first = report.splitlines()[0]
    assert first.startswith("BLOCKED 7: agy asked for permission")
    assert '"Force-push to main"' in report and "`git push --force origin HEAD:main`" in report
    log = fake_log(env)
    answers = [r["response"] for r in log if "response" in r and r["response"].get("id") == 900]
    assert answers and answers[0]["result"] == {"outcome": {"outcome": "cancelled"}}
    assert "session/cancel" in methods(env)
    st = agy_task.load_status(run_dir(repo))
    assert st["result"] == "BLOCKED" and st["turns"][-1]["permission_requests"][0]["command"].startswith("git push")
    assert "permission asked and refused" in capsys.readouterr().out
    assert "refused: built-in floor: a force or delete push (--force)" in report and "[builtin-floor]" in report


def test_permission_approved_once_by_an_allow_rule(repo, tmp_path, env, capsys):
    env["configure"](scenario="permissions", permission_commands=[
        "gh issue comment 7 --body-file C:\\Users\\x\\.gemini\\scratch\\c.md", "git push -u origin HEAD:refs/heads/feat/s7"])
    assert start(repo, tmp_path) == 0
    out = capsys.readouterr().out
    assert "DONE 7: did it" in out
    answers = [r["response"] for r in fake_log(env) if "response" in r]
    assert [a["id"] for a in answers] == ["p1", "p2"]  # agy's string ids echoed
    assert all(a["result"] == {"outcome": {"outcome": "selected", "optionId": "allow"}} for a in answers)  # never allow-always
    assert "session/cancel" not in methods(env)
    run = run_dir(repo)
    st = agy_task.load_status(run)
    assert st["result"] == "DONE"
    reqs = st["turns"][-1]["permission_requests"]
    assert [p["decision"] for p in reqs] == ["approve", "approve"]
    assert reqs[0]["rule"].startswith("PowerShell(gh issue comment *) (") and reqs[0]["answer"] == "selected allow (allow_once)"
    assert reqs[1]["rule"].startswith("PowerShell(git push *) (")
    logged = agy_task.read_jsonl(run / "permissions.jsonl")
    assert [p["command"] for p in logged] == [p["command"] for p in reqs]
    assert out.count("permission asked and approved once") == 2


def test_permission_mixed_ends_blocked_on_the_refused_one(repo, tmp_path, env):
    env["configure"](scenario="permissions", permission_commands=["gh pr view 3", "gh issue view 1; git push origin main"])
    assert start(repo, tmp_path) == 1
    report = (run_dir(repo) / "last-message.md").read_text(encoding="utf-8")
    assert report.startswith("BLOCKED 7: agy asked for permission")
    assert "gh issue view 1; git push origin main" in report and "gh pr view 3" not in report
    answers = [r["response"]["result"]["outcome"] for r in fake_log(env) if "response" in r and "result" in r["response"]
               and "outcome" in (r["response"]["result"] or {})]
    assert answers == [{"outcome": "selected", "optionId": "allow"}, {"outcome": "cancelled"}]
    reqs = agy_task.load_status(run_dir(repo))["turns"][-1]["permission_requests"]
    assert [p["decision"] for p in reqs] == ["approve", "refuse"]
    assert reqs[1]["rule"] == "builtin-floor" and "a push to main" in reqs[1]["reason"]
    logged = agy_task.read_jsonl(run_dir(repo) / "permissions.jsonl")
    assert [(p["decision"], p["rule"] == "builtin-floor") for p in logged] == [("approve", False), ("refuse", True)]


def test_project_settings_written_during_the_run_grant_nothing(repo, tmp_path, env):
    """agy cannot approve itself: a .claude/settings.local.json that appears after launch adds no allow rules."""
    env["configure"](scenario="permissions", permission_commands=["gh issue list"])
    wt = agy_task.make_worktree(repo, 7, "feat/s7", "origin/main")
    st_pins = agy_task.pin_project_settings(wt)
    (wt / ".claude").mkdir()
    (wt / ".claude" / "settings.local.json").write_text(json.dumps({"permissions": {"allow": ["PowerShell(gh issue list *)"]}}),
                                                         encoding="utf-8")
    summary = {"shell": True, "command": "gh issue list", "allow_once_option": "allow", "kind": "execute"}
    d = agy_task.decide_permission(summary, wt, st_pins)
    assert d["decision"] == "refuse" and d["untrusted"] and "no allow rule" in d["reason"]
    # pinned as it is now (a file the lead put there before launch), its allow rules count
    assert agy_task.decide_permission(summary, wt, agy_task.pin_project_settings(wt))["decision"] == "approve"


@pytest.mark.parametrize("cfg,why", [({"set_mode_error": True}, "session/set_mode auto failed"),
                                     ({"modes": ["default", "accept-edits", "plan"]}, "did not offer the `auto` mode"),
                                     ({"set_model_error": True}, "session/set_model gemini-4-hydrogen-high failed")])
def test_setup_failure_ends_failed_before_any_prompt(repo, tmp_path, env, cfg, why):
    env["configure"](**cfg)
    assert start(repo, tmp_path) == 1
    report = (run_dir(repo) / "last-message.md").read_text(encoding="utf-8")
    assert report.startswith("FAILED 7: ") and why in report and "no prompt sent" in report
    assert "session/prompt" not in methods(env)
    assert agy_task.load_status(run_dir(repo))["result"] == "FAILED"


def test_timeout_cancels_the_turn(repo, tmp_path, env):
    env["configure"](scenario="hang")
    assert start(repo, tmp_path, "--timeout-min", "0.02") == 1
    st = agy_task.load_status(run_dir(repo))
    assert st["state"] == "timeout" and st["exit_code"] == 124 and st["result"] == "FAILED"
    assert "session/cancel" in methods(env)


def test_resume_loads_the_session(repo, tmp_path, env, capsys):
    assert start(repo, tmp_path) == 0
    env["configure"](report="DONE 7: follow-up done")
    msg = tmp_path / "msg.md"
    msg.write_text("Please also fix the typo.", encoding="utf-8")
    assert agy_task.main(["--repo", str(repo), "resume", "--story", "7", "--message", str(msg)]) == 0
    seq = methods(env)
    assert seq[:2] == ["initialize", "session/load"]
    log = fake_log(env)
    assert next(r for r in log if r.get("method") == "session/load")["params"]["sessionId"] == "fake-session-1"
    assert next(r["prompt_text"] for r in log if "prompt_text" in r) == "Please also fix the typo."
    run = run_dir(repo)
    report = (run / "last-message.md").read_text(encoding="utf-8")
    assert report.startswith("DONE 7: follow-up done") and "OLD HISTORY" not in report  # replay is not the report
    assert (run / "last-message-1.md").exists()
    assert len(agy_task.load_status(run)["turns"]) == 2


def test_resume_falls_back_to_a_new_session(repo, tmp_path, env):
    assert start(repo, tmp_path) == 0
    env["configure"](load_error=True)
    msg = tmp_path / "msg.md"
    msg.write_text("Please also fix the typo.", encoding="utf-8")
    assert agy_task.main(["--repo", str(repo), "resume", "--story", "7", "--message", str(msg)]) == 0
    assert methods(env)[:3] == ["initialize", "session/load", "session/new"]
    prompt = next(r["prompt_text"] for r in fake_log(env) if "prompt_text" in r)
    assert "DONE 7: did it" in prompt and "Please also fix the typo." in prompt


# ---------------------------------------------------------------- guards

def test_worktree_refusal(repo, tmp_path):
    base = repo / ".orchestra" / "worktrees"
    base.mkdir(parents=True)
    assert agy_task.validate_worktree(repo, base / "agy-7") == (base / "agy-7").resolve()
    for bad in (repo, tmp_path / "elsewhere" / "agy-7", base, base / "agy-7" / "sub", base / "codex-7",
                repo / ".orchestra" / "agy-7", base / ".." / ".." / "agy-7", base / "agy-", base / "agy-7 x"):
        with pytest.raises(agy_task.LauncherError, match="refusing an agy cwd"):
            agy_task.validate_worktree(repo, bad)


def test_worktree_refusal_with_a_configured_folder(repo, tmp_path):
    cfg = {"worktrees_dir": str(tmp_path / "wts")}
    (tmp_path / "wts").mkdir()
    assert agy_task.validate_worktree(repo, tmp_path / "wts" / "agy-7", cfg) == (tmp_path / "wts" / "agy-7").resolve()
    for bad in (repo, repo / ".orchestra" / "worktrees" / "agy-7", tmp_path / "wts", tmp_path / "agy-7",
                tmp_path / "wts" / "agy-7" / "sub"):
        with pytest.raises(agy_task.LauncherError, match="refusing an agy cwd"):
            agy_task.validate_worktree(repo, bad, cfg)
    # a folder that would make the main checkout itself the "worktree" is refused too
    named = tmp_path / "agy-main"
    git("clone", "-q", str(tmp_path / "origin.git"), str(named), cwd=tmp_path)
    with pytest.raises(agy_task.LauncherError, match="refusing an agy cwd"):
        agy_task.validate_worktree(named, named, {"worktrees_dir": str(tmp_path)})


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows only")
def test_worktree_refusal_sees_through_a_junction(repo, tmp_path):
    import _winapi
    base = repo / ".orchestra" / "worktrees"
    base.mkdir(parents=True)
    target = tmp_path / "outside"
    target.mkdir()
    _winapi.CreateJunction(str(target), str(base / "agy-8"))
    with pytest.raises(agy_task.LauncherError, match="refusing an agy cwd"):
        agy_task.validate_worktree(repo, base / "agy-8")


def test_run_turn_refuses_a_cwd_outside(repo, tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    st = {"repo": str(repo), "worktree": str(tmp_path), "story": 7, "model": "m", "agy_exe": str(FAKE)}
    with pytest.raises(agy_task.LauncherError, match="refusing an agy cwd"):
        agy_task.run_turn(run, st, "start", 1)


def test_missing_hook_refusal(repo, tmp_path, env, capsys, monkeypatch):
    """No pre-push guard to give the run (hooks/pre-push beside the launchers is gone): nothing starts."""
    monkeypatch.setattr(agy_task.ol, "HERE", tmp_path / "launchers-without-hooks")
    assert start(repo, tmp_path) == 2
    err = capsys.readouterr().err
    assert "refusing to start: no pre-push hook" in err
    assert agy_task.story_runs(repo, 7) == []
    assert "session/new" not in methods(env)


def test_a_repo_without_its_own_hooks_still_gets_the_guard(repo, tmp_path, env):
    git("config", "--unset", "core.hooksPath", cwd=repo)
    assert start(repo, tmp_path) == 0
    assert (run_dir(repo) / "hooks" / "pre-push").is_file()


def test_main_checkout_is_never_the_workers_home(repo, tmp_path, env):
    """A folder at the worktree's path that is not a linked git worktree is refused before any run is recorded."""
    wt = agy_task.worktree_path(repo, 7)
    git("clone", "-q", "-b", "main", str(tmp_path / "origin.git"), str(wt), cwd=tmp_path)
    git("checkout", "-q", "-b", "feat/s7", cwd=wt)
    assert start(repo, tmp_path) == 2
    assert agy_task.story_runs(repo, 7) == [] and "session/new" not in methods(env)


def test_forbidden_agy_options(monkeypatch):
    assert agy_task.acp_command("C:/agy/agy.exe") == ["C:/agy/agy.exe", "acp"]
    for bad in ("--sandbox", "--dangerously-skip-permissions", "-p", "--settings"):
        monkeypatch.setattr(agy_task, "agy_cmd", lambda exe, bad=bad: [str(exe), bad])
        with pytest.raises(agy_task.LauncherError, match="forbidden"):
            agy_task.acp_command("agy.exe")
    for bad in ("--permission-mode=bypassPermissions", "sandbox_mode=danger-full-access"):  # the shared refusals
        monkeypatch.setattr(agy_task, "agy_cmd", lambda exe, bad=bad: [str(exe), bad])
        with pytest.raises(agy_task.LauncherError, match="refusing"):
            agy_task.acp_command("agy.exe")


@pytest.mark.skipif(not hasattr(sys, "stdlib_module_names"), reason="sys.stdlib_module_names needs Python 3.10")
def test_no_project_imports():
    """Standard library only: agy_task.py adds nothing but the launchers' own shared module."""
    stdlib = set(sys.stdlib_module_names) | {"__future__"}
    for name, own in (("agy_task.py", {"orchestra_launch"}), ("orchestra_launch.py", set())):
        src = (HERE.parent / name).read_text(encoding="utf-8")
        imports = set(re.findall(r"^\s*(?:from|import)\s+([A-Za-z_][\w]*)", src, re.M))
        assert imports <= stdlib | own, (name, imports - stdlib - own)


# ---------------------------------------------------------------- status and report parsing

REAL_USAGE = ('{"conversation_id":"","status":"SUCCESS","command":{"name":"usage","data":{"groups":[{"name":"Gemini Models",'
              '"buckets":[{"id":"gemini-weekly","name":"Weekly Limit Remaining","window":"weekly","remaining_fraction":0.9689086675643921,'
              '"reset_time":"2026-12-11T15:01:00Z"},{"id":"gemini-5h","name":"Five Hour Limit Remaining","window":"5h",'
              '"remaining_fraction":0.965634822845459,"reset_time":"2026-12-04T20:01:00Z"}]},{"name":"Claude and GPT models",'
              '"buckets":[{"id":"3p-weekly","window":"weekly","remaining_fraction":1,"reset_time":"1970-01-01T00:00:00Z"}]}]}}}')


def test_parse_real_usage():
    q = agy_task.parse_usage(REAL_USAGE)
    assert q["weekly"] == {"fraction": 0.968909, "pct": 96, "reset": "2026-12-11T15:01:00Z"}
    assert q["five_hour"]["pct"] == 96 and q["five_hour"]["reset"] == "2026-12-04T20:01:00Z"
    assert agy_task.quota_summary(q) == "5h 96.6%, weekly 96.9%"
    assert agy_task.reset_text("1970-01-01T00:00:00Z") == "unknown"
    with pytest.raises(ValueError):
        agy_task.parse_usage('{"command":{"data":{"groups":[{"name":"Claude and GPT models","buckets":[]}]}}}')


@pytest.mark.parametrize("text,result", [("DONE 7: x", "DONE"), ("**BLOCKED 7**: y", "BLOCKED"), ("\n\n  FAILED 7", "FAILED"),
                                         ("## QUESTION 7: z", "QUESTION"), ("I am DONE", None), ("", None),
                                         ("Done 7", None)])
def test_result_of(text, result):
    assert agy_task.result_of(text) == result


def test_pick_report():
    assert agy_task.pick_report(["Working.", "DONE 7: a\nmore", "trailing note"]) == "DONE 7: a\nmore"
    assert agy_task.pick_report(["Working.", "no result line"]) == "no result line"
    assert agy_task.pick_report([]) == ""


def test_permission_summary_shapes():
    p = agy_task.permission_summary({"toolCall": {"title": "Run cmd", "kind": "execute",
                                                  "content": [{"type": "content", "content": {"type": "text", "text": "rm -rf x"}}]},
                                     "options": [{"optionId": "allow-once"}]})
    assert p["command"] == "rm -rf x" and p["options"] == ["allow-once"]
    q = agy_task.quote_permission(p)
    assert q.startswith('"Run cmd"; command: `rm -rf x`')


def test_status_and_report(repo, tmp_path, env, capsys):
    assert start(repo, tmp_path) == 0
    capsys.readouterr()
    assert agy_task.main(["--repo", str(repo), "status"]) == 0
    line = capsys.readouterr().out.strip()
    assert line.startswith("#7  exited  exit 0  DONE  turn 1  last event ")
    assert "gemini-4-hydrogen-high" in line and "session fake-session-1" in line
    assert agy_task.main(["--repo", str(repo), "status", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows[0]["story"] == "7" and rows[0]["result"] == "DONE"
    assert agy_task.main(["--repo", str(repo), "report", "--story", "7"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("DONE 7: did it")
    assert re.search(r"turn 1 \(start, gemini-4-hydrogen-high, exited\): 1234 tokens \(in 1200, out 34, thought 20, "
                     r"cached 100\); Gemini before 5h 90.0%, weekly 90.0%, after 5h 90.0%, weekly 90.0%", out), out
    assert agy_task.main(["--repo", str(repo), "wait", "--story", "7"]) == 0


def test_describe_running_and_gone():
    st = {"story": 3, "state": "running", "pid": 1, "launcher_pid": 2, "turns": [{}], "model": "m", "run_dir": "r"}
    assert agy_task.describe(st, lambda pid: True).startswith("#3  running  turn 1")
    assert "gone (runner died" in agy_task.describe(st, lambda pid: False)


def test_usage_command(env, repo, capsys):
    env["configure"](usage_seq=[[0.5, 0.19]])
    assert agy_task.main(["--repo", str(repo), "usage"]) == 0
    out = capsys.readouterr().out
    assert "Gemini 5h: 19.0% left" in out and "Gemini weekly: 50.0% left" in out and "start` refuses" in out


def test_repo_defaults_to_the_main_checkout(repo, tmp_path, monkeypatch):
    wt = tmp_path / "linked"
    git("worktree", "add", "-b", "x", str(wt), cwd=repo)
    monkeypatch.chdir(wt)
    assert agy_task.repo_root(None) == repo.resolve()
    assert agy_task.repo_root(str(repo)) == repo.resolve()


def test_brief_lets_agy_open_its_pr_but_never_merge():
    text = agy_task.wrap_brief("TASK 7: x", story=7, branch="feat/s7", worktree=Path("C:/wt"), model="m",
                               fetch={"fetched_ref": "origin/develop", "fetched_sha": "abc"})
    assert "open the PR yourself with `gh pr create --body-file" in text
    assert "`gh issue comment 7 --body-file" in text
    assert "Workers do not merge; the lead merges through the project's merge process." in text
    assert "(origin/develop = abc, at unknown)" in text and "protected branch (main, prod)" in text
    assert "Don't open the PR" not in text
    assert "allow rule approves that one command once" in text


# ---------------------------------------------------------------- permission rules: the matcher (synthetic rules)

def rules_of(allow=(), deny=(), source="synthetic") -> dict:
    return {"allow": [r for r in (agy_task.parse_rule(t, source) for t in allow) if r],
            "deny": [r for r in (agy_task.parse_rule(t, source) for t in deny) if r],
            "sources": [source], "errors": [], "untrusted": []}


def decide(cmd, allow=(), deny=(), wt=None, shell="powershell"):
    return agy_task.decide_command(cmd, rules_of(allow, deny), wt, shell)


def test_parse_rule_forms():
    assert agy_task.parse_rule("PowerShell(gh pr *)", "f") == {"tool": "PowerShell", "spec": "gh pr *",
                                                               "text": "PowerShell(gh pr *)", "source": "f"}
    assert agy_task.parse_rule("Bash")["spec"] is None and agy_task.parse_rule("Bash(*)")["spec"] is None
    assert agy_task.parse_rule("Bash(npm run test:*)")["spec"] == "npm run test:*"
    for other in ("Edit(//c/x/**)", "mcp__confluence__conf_get", "WebFetch(domain:x)", 7, None):
        assert agy_task.parse_rule(other) is None


@pytest.mark.parametrize("rule", ["PowerShell(gh issue view *)", "PowerShell(gh issue view:*)",
                                  "Bash(gh issue view *)", "Bash(gh issue view:*)"])
def test_both_rule_forms_match_with_and_without_arguments(rule):
    for cmd in ("gh issue view", "gh issue view 12", "gh issue view 12 --json title"):
        d = decide(cmd, allow=[rule])
        assert d["decision"] == "approve" and d["rule"] == f"{rule} (synthetic)", (cmd, d)
    for cmd in ("gh issue viewer 1", "gh issue list", "xgh issue view 1", "GH issue view 1"):
        assert decide(cmd, allow=[rule])["decision"] == "refuse", cmd


def test_star_without_a_space_is_a_plain_prefix():
    assert decide("docker ps -a", allow=["PowerShell(docker ps*)"])["decision"] == "approve"
    assert decide("docker psx", allow=["PowerShell(docker ps*)"])["decision"] == "approve"
    assert decide("docker run x", allow=["PowerShell(docker ps*)"])["decision"] == "refuse"


def test_deny_wins_over_allow():
    d = decide("git push origin release", allow=["PowerShell(git push *)"], deny=["PowerShell(git push origin release*)"])
    assert d["decision"] == "refuse" and d["rule"] == "PowerShell(git push origin release*) (synthetic)"
    assert d["parts"][0]["decision"] == "deny"
    assert decide("git push origin feat/x", allow=["PowerShell(git push *)"],
                  deny=["PowerShell(git push origin release*)"])["decision"] == "approve"


def test_deny_reads_generously():
    deny = ["PowerShell(gh issue close * --reason*)", "PowerShell(git push origin release*)", "PowerShell(git push * -n *)"]
    allow = ["PowerShell(gh issue *)", "PowerShell(git push *)", "PowerShell(git -C * push *)", "PowerShell(& git push *)"]
    for cmd in ("gh issue close 1 --reason x", "gh issue close --reason x 1", "GIT PUSH origin release",
                "git  push  origin  release", "git push origin 'release'", 'git push origin "release"',
                "git -C . push origin release", "git.exe push origin release", "& git push origin release",
                "git push origin x -n", "git push origin release 2>&1"):
        d = decide(cmd, allow=allow, deny=deny)
        assert d["decision"] == "refuse" and "deny rule" in d["reason"], (cmd, d)


FLOOR_REFUSED = [
    "git push --force origin feat/x", "git push origin feat/x --force", "git push -f origin feat/x",
    "git push origin feat/x -f", "git push -uf origin feat/x", "git push --force-with-lease origin feat/x",
    "git push --force-with-lease=feat/x:abc origin feat/x", "git push --force-if-includes origin feat/x",
    "git push --mirror origin", "git push --delete origin feat/x", "git push -d origin feat/x", "git push --prune origin",
    "git push origin +feat/x", "git push origin +HEAD:refs/heads/feat/x", "git push origin :feat/x",
    "git push origin main", "git push origin HEAD:main", "git push origin HEAD:refs/heads/main", "git push origin +x:main",
    "git push origin prod", "git push origin HEAD:prod", "git push origin HEAD:refs/heads/prod", "git push origin +x:prod",
    "git push origin feat/x:MAIN", "git push --all origin", "git push --branches origin",
    "git push origin 'refs/heads/*:refs/heads/*'", "git push origin feat/*",
    "git -C . push origin main", "git.exe push origin +feat/x", "& git push -f origin feat/x",
    "git push -o ci.skip origin main", "git push origin -- main", "gh issue view 1; git push origin main",
    "gh pr merge 1", "gh pr merge 1 --squash", "gh pr merge --admin 1", "gh PR merge 1", "gh pr view 1 && gh pr merge 1",
]


@pytest.mark.parametrize("cmd", FLOOR_REFUSED)
def test_builtin_floor_refuses_whatever_the_rules_say(cmd):
    allow = ["PowerShell(git push *)", "PowerShell(git -C * push *)", "PowerShell(git.exe push *)",
             "PowerShell(& git push *)", "PowerShell(gh pr *)", "PowerShell(gh PR *)", "PowerShell(gh issue view *)"]
    d = decide(cmd, allow=allow)
    assert d["decision"] == "refuse" and d["rule"] == "builtin-floor" and d["reason"].startswith("built-in floor: "), d
    # the floor decides even when a deny rule also matches
    assert decide(cmd, allow=allow, deny=["PowerShell(git push *)", "PowerShell(gh pr merge *)"])["rule"] == "builtin-floor"


@pytest.mark.parametrize("cmd", ["git push -u origin HEAD:refs/heads/feat/x", "git push -u origin feat/x",
                                 "git push origin feat/main-fix", "git push origin HEAD:refs/heads/feat/prod-check",
                                 "git -C . push -u origin HEAD:refs/heads/feat/x", "git push --set-upstream origin feat/x",
                                 "git push -o ci.skip origin feat/x", "git push --dry-run origin feat/x", "gh pr view 1",
                                 "gh pr create --draft --title t --body-file f.md"])
def test_builtin_floor_lets_feature_pushes_through(cmd):
    allow = ["PowerShell(git push *)", "PowerShell(git -C * push *)", "PowerShell(gh pr *)"]
    assert decide(cmd, allow=allow)["decision"] == "approve", cmd


def test_allow_reads_strictly():
    assert decide("Gh pr view 1", allow=["PowerShell(gh pr *)"])["decision"] == "refuse"
    assert decide("gh pr view 1", allow=["PowerShell(gh pr view 2)"])["decision"] == "refuse"
    assert decide("gh pr view 2", allow=["PowerShell(gh pr view 2)"])["decision"] == "approve"


def test_unmatched_is_refused():
    d = decide("git status", allow=["PowerShell(gh pr *)"])
    assert d["decision"] == "refuse" and d["rule"] is None and "no allow rule matches the command: `git status`" in d["reason"]
    assert decide("gh pr view 1", allow=[], deny=[])["decision"] == "refuse"


def test_compound_commands_check_every_part():
    allow, deny = ["PowerShell(gh pr *)", "PowerShell(gh issue view *)"], ["PowerShell(git push origin release*)"]
    assert decide("gh issue view 1; gh pr view 2", allow, deny)["decision"] == "approve"
    assert decide("gh issue view 1 && gh pr view 2 || gh pr list\ngh pr status", allow, deny)["decision"] == "approve"
    for cmd in ("gh issue view 1; git push origin release", "gh pr view 1 && git push origin release",
                "gh pr view 1 || git push origin release", "gh pr view 1 | git push origin release",
                "gh pr view 1\ngit push origin release", "gh pr view 1\r\ngit push origin release"):
        d = decide(cmd, allow + ["PowerShell(git push *)"], deny)
        assert d["decision"] == "refuse" and "deny rule" in d["reason"], cmd
    d = decide("gh pr view 1; git status", allow, deny)
    assert d["decision"] == "refuse" and "part of the command: `git status`" in d["reason"]
    assert [p["decision"] for p in d["parts"]] == ["allow", "unmatched"]


def test_a_bare_tool_deny_turns_off_that_tools_allow_rules():
    assert decide("ls -la", allow=["Bash(ls *)"], deny=["Bash"])["decision"] == "refuse"
    assert decide("ls -la", allow=["Bash(ls *)", "PowerShell(ls *)"], deny=["Bash"])["decision"] == "approve"
    assert decide("ls -la", allow=["Bash(ls *)", "PowerShell(ls *)"], deny=["Bash(*)", "PowerShell"])["decision"] == "refuse"
    assert decide("ls -la", allow=["Bash(ls *)"])["decision"] == "approve"


def test_quotes_are_read_not_matched_raw():
    allow = ["PowerShell(gh issue comment *)"]
    assert decide("gh issue comment 1 --body 'a; b | c && d'", allow)["decision"] == "approve"
    assert decide('gh issue comment 1 --body "it\'s ok"', allow)["decision"] == "approve"
    assert decide("gh issue comment 1 --body 'it''s ok'", allow)["decision"] == "approve"
    parts = agy_task.split_command("gh issue comment 1 --body 'a; b'", "powershell")
    assert len(parts) == 1 and parts[0]["tokens"][-1] == "a; b"


def test_redirection_inside_the_worktree_and_to_null(tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    allow = ["PowerShell(gh issue view *)"]
    for cmd in ("gh issue view 1 > out.txt", "gh issue view 1 >> logs/out.txt", "gh issue view 1 2>&1",
                "gh issue view 1 2>$null", "gh issue view 1 *> NUL", f"gh issue view 1 > '{wt / 'o.txt'}'"):
        assert decide(cmd, allow, wt=wt)["decision"] == "approve", cmd


PARSE_REFUSALS = [
    ("gh issue view (gh issue list)", "subshell"),
    ("gh issue view 1; (git push origin main)", "subshell"),
    ("gh issue view $(git rev-parse HEAD)", "$(...) subexpression"),
    ('gh issue view "$(whoami)"', "$(...) subexpression"),
    ("gh issue view $n", "$variable"),
    ('gh issue view "$n"', "$variable"),
    ("gh issue view `whoami`", "backtick"),
    ('gh issue view "a`nb"', "backtick"),
    ("gh issue view 1 > C:\\Windows\\x.txt", "outside the worktree"),
    ("gh issue view 1 > ..\\x.txt", "outside the worktree"),
    ("gh issue view 1 2> /tmp/x", "outside the worktree"),
    ("gh issue view 1 >", "no target"),
    ("gh issue comment 1 --body-file @'\nx\n'@", "here-string"),
    ("@\"\nx\n\"@ | gh issue comment 1 --body-file -", "here-string"),
    ("gh issue view 'unterminated", "unterminated quote"),
    ("gh issue view 1 # comment", "comment"),
    ("gh issue list | ForEach-Object { git push origin main }", "script block"),
    ("gh issue view --% 1", "--% stop-parsing"),
    ("gh issue view \u201c1\u201d", "typographic quote"),
    ("gh issue view 1,2", "unquoted comma"),
    ("gh issue view 1 & gh pr list", "lone &"),
    ("gh issue view 1 < in.txt", "input redirection"),
    ("'gh' issue view 1", "quoted command name"),
    ("| gh issue view 1", "empty command before |"),
    ("gh issue view 1\u00a0main", "non-ASCII"),
    ("cd ..; gh issue view 1 > out.txt", "change of directory"),
    ("", "no shell command"),
    ("   ", "no shell command"),
]


@pytest.mark.parametrize("cmd,why", PARSE_REFUSALS)
def test_parse_refusals(cmd, why, tmp_path):
    allow = ["PowerShell(gh issue view *)", "PowerShell(gh issue comment *)", "PowerShell(gh issue list *)",
             "PowerShell(gh pr *)", "PowerShell(cd *)", "PowerShell(git push *)", "PowerShell(ForEach-Object *)"]
    d = decide(cmd, allow=allow, wt=tmp_path)
    assert d["decision"] == "refuse" and why in d["reason"], (cmd, d)


@pytest.mark.parametrize("cmd,why", [("gh issue view *", "glob"), ("gh issue view a\\ b", None),
                                     ("gh issue view 1 & ", "lone &"), ("gh issue view ma\\\nin", "line continuation")])
def test_bash_reading(cmd, why):
    d = decide(cmd, allow=["Bash(gh issue view *)"], shell="bash")
    if why:
        assert d["decision"] == "refuse" and why in d["reason"], d
    else:
        assert d["decision"] == "approve"
        assert agy_task.split_command(cmd, "bash")[0]["tokens"][-1] == "a b"


def test_unreadable_settings_refuse_everything(tmp_path):
    bad = tmp_path / "settings.json"
    bad.write_text("{not json", encoding="utf-8")
    rules = agy_task.load_rules(None, user_settings=bad)
    assert rules["errors"]
    d = agy_task.decide_command("gh pr view 1", rules, None, "powershell")
    assert d["decision"] == "refuse" and "cannot read the Claude Code settings" in d["reason"]


def test_load_rules_merges_the_three_files(tmp_path):
    user = tmp_path / "user.json"
    user.write_text(json.dumps({"permissions": {"allow": ["PowerShell(gh pr *)", "Edit(x)"], "deny": ["Bash"]}}),
                    encoding="utf-8")
    wt = tmp_path / "wt"
    (wt / ".claude").mkdir(parents=True)
    (wt / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"allow": ["PowerShell(gh issue view *)"]}}),
                                                  encoding="utf-8")
    (wt / ".claude" / "settings.local.json").write_text(
        "\ufeff" + json.dumps({"permissions": {"deny": ["PowerShell(gh pr close *)"]}}), encoding="utf-8")
    rules = agy_task.load_rules(wt, user_settings=user)
    assert [r["text"] for r in rules["allow"]] == ["PowerShell(gh pr *)", "PowerShell(gh issue view *)"]
    assert [r["text"] for r in rules["deny"]] == ["Bash", "PowerShell(gh pr close *)"]
    assert len(rules["sources"]) == 3 and not rules["errors"]
    d = agy_task.decide_command("gh pr close 3", rules, wt, "powershell")
    assert d["decision"] == "refuse" and "settings.local.json" in d["rule"]
    # a project file changed since its pin keeps its deny rules and loses its allow rules
    pins = {rel: "0" * 64 for rel in agy_task.PROJECT_SETTINGS}
    pinned = agy_task.load_rules(wt, user_settings=user, pins=pins)
    assert [r["text"] for r in pinned["allow"]] == ["PowerShell(gh pr *)"]
    assert [r["text"] for r in pinned["deny"]] == ["Bash", "PowerShell(gh pr close *)"]
    assert len(pinned["untrusted"]) == 2


def test_decide_permission_guards(tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    base = {"shell": True, "command": "gh pr view 1", "allow_once_option": "allow", "kind": "execute"}
    assert "not a shell command" in agy_task.decide_permission({**base, "shell": False, "kind": "edit"}, wt, None)["reason"]
    assert "outside the worktree" in agy_task.decide_permission({**base, "cwd": str(tmp_path)}, wt, None)["reason"]
    assert "no allow_once option" in agy_task.decide_permission({**base, "allow_once_option": None}, wt, None)["reason"]


def test_permission_summary_reads_agys_real_request():
    """The shape agy sends for a shell command: run_command, rawInput.CommandLine, options allow/deny."""
    params = {"sessionId": "s", "toolCall": {
        "sessionUpdate": "tool_call", "toolCallId": "call_1", "name": "run_command", "kind": "execute", "status": "pending",
        "title": "gh issue comment 12 --body-file C:\\x\\c.md",
        "rawInput": {"BypassSandbox": True, "CommandLine": "gh issue comment 12 --body-file C:\\x\\c.md",
                     "WaitMsBeforeAsync": 10000}},
        "options": [{"optionId": "allow", "name": "Allow", "kind": "allow_once"},
                    {"optionId": "deny", "name": "Deny", "kind": "reject_once"}]}
    p = agy_task.permission_summary(params)
    assert p["shell"] and p["command"] == "gh issue comment 12 --body-file C:\\x\\c.md"
    assert p["allow_once_option"] == "allow" and p["options"] == ["allow", "deny"] and p["cwd"] is None
    always_only = {**params, "options": [{"optionId": "always", "kind": "allow_always"}]}
    assert agy_task.permission_summary(always_only)["allow_once_option"] is None


# ---------------------------------------------------------------- permission rules: read from settings files

FILE_ALLOW = ["PowerShell(git push *)", "PowerShell(gh pr *)", "PowerShell(gh issue *)", "Bash(npm run test:*)",
              "Edit(//c/x/**)"]
FILE_DENY = ["Bash", "PowerShell(git push origin main*)", "PowerShell(git push * HEAD:main*)",
             "PowerShell(git push --force*)", "PowerShell(git push * --force*)", "PowerShell(git push -f*)",
             "PowerShell(git push * -f*)", "PowerShell(gh pr merge * --admin*)"]
PROJECT_RULES = {"allow": ["PowerShell(gh issue view *)"], "deny": ["PowerShell(gh issue delete *)"]}


@pytest.fixture(scope="module")
def file_rules(tmp_path_factory):
    """Rules loaded the way a run loads them, from files shaped like a usual setup: the user's settings.json and a
    project's .claude/settings.json. Never the machine's own settings."""
    base = tmp_path_factory.mktemp("claude-settings")
    user = base / "settings.json"
    user.write_text(json.dumps({"permissions": {"allow": FILE_ALLOW, "deny": FILE_DENY}}), encoding="utf-8")
    wt = base / "project"
    (wt / ".claude").mkdir(parents=True)
    (wt / ".claude" / "settings.json").write_text(json.dumps({"permissions": PROJECT_RULES}), encoding="utf-8")
    rules = agy_task.load_rules(wt, user_settings=user)
    assert not rules["errors"], rules["errors"]
    assert len(rules["sources"]) == 2
    return rules, wt


def refused_by_floor_or_deny(d: dict) -> bool:
    return d["rule"] == "builtin-floor" or d["reason"].startswith("deny rule ")


def example_for(spec: str) -> str:
    """A command a rule pattern matches: ` *`/`:*` -> ` x`, any other `*` -> nothing."""
    s = spec.replace(":*", " x") if spec.endswith(":*") else spec
    return re.sub(r"(?<= )\*", "x", s).replace("*", "")


def test_file_rules_each_deny_rule_refuses(file_rules):
    rules, wt = file_rules
    denies = [r for r in rules["deny"] if r["spec"]]
    assert len(denies) == len(FILE_DENY) - 1 + len(PROJECT_RULES["deny"])
    for r in denies:
        cmd = example_for(r["spec"])
        assert agy_task.match_rule([r], [cmd], generous=True) is r, (r["text"], cmd)
        d = agy_task.decide_command(cmd, rules, wt, "powershell")
        assert d["decision"] == "refuse" and refused_by_floor_or_deny(d), (r["text"], cmd, d)
        hidden = agy_task.decide_command(f"gh issue view 1; {cmd}", rules, wt, "powershell")
        assert hidden["decision"] == "refuse" and refused_by_floor_or_deny(hidden), (r["text"], hidden)
    bare = [r for r in rules["deny"] if r["spec"] is None]
    assert bare
    for r in bare:  # a bare tool deny turns that tool's allow rules off
        extra = dict(rules, allow=rules["allow"] + [agy_task.parse_rule(f"{r['tool']}(echo *)", "test")])
        assert agy_task.decide_command("echo hi", extra, wt, "powershell")["decision"] == "refuse", r["text"]


@pytest.mark.parametrize("cmd", ["gh issue view 1; git push origin main", "gh pr view 12 && git push --force origin feat/x",
                                 "gh issue list | git push origin HEAD:main", "gh issue view 1\ngh pr merge 1 --admin",
                                 "git push -u origin HEAD:refs/heads/feat/x; git push -f origin feat/x",
                                 "gh issue view 1; gh issue delete 1"])
def test_file_rules_refuse_a_compound_hiding_a_denied_part(file_rules, cmd):
    rules, wt = file_rules
    d = agy_task.decide_command(cmd, rules, wt, "powershell")
    assert d["decision"] == "refuse" and refused_by_floor_or_deny(d), d


FILE_APPROVED = ["git push -u origin HEAD:refs/heads/feat/x", "gh pr create --draft --title t --body-file f.md",
                 "gh pr view 12", "gh issue view 1", "gh issue list", "gh issue close 1",
                 "gh issue comment 1 --body-file f.md", "gh issue edit 1 --add-label x",
                 "gh issue create --title t --body-file f.md"]
FILE_REFUSED = ["git push origin main", "git push origin HEAD:main", "git push --force origin feat/x",
                "git push origin feat/x --force", "git push -f origin feat/x", "git push origin feat/x -f",
                "gh pr merge 1 --admin",
                # the rules alone approve these through PowerShell(git push *) and PowerShell(gh pr *): the built-in
                # floor refuses them
                "git push origin +feat/x", "git push origin +HEAD:refs/heads/feat/x", "git push origin HEAD:refs/heads/main",
                "gh pr merge 1"]


@pytest.mark.parametrize("cmd", FILE_APPROVED)
def test_file_rules_approve(file_rules, cmd):
    rules, wt = file_rules
    d = agy_task.decide_command(cmd, rules, wt, "powershell")
    assert d["decision"] == "approve", d


@pytest.mark.parametrize("cmd", FILE_REFUSED)
def test_file_rules_refuse(file_rules, cmd):
    rules, wt = file_rules
    d = agy_task.decide_command(cmd, rules, wt, "powershell")
    assert d["decision"] == "refuse" and d["rule"] == "builtin-floor", d  # the floor decides before any rule


def test_floor_follows_the_protected_branches():
    allow = ["PowerShell(git push *)"]
    rules = rules_of(allow)
    for cmd in ("git push origin trunk", "git push origin HEAD:refs/heads/Trunk"):
        d = agy_task.decide_command(cmd, rules, None, "powershell", protected=["trunk"])
        assert d["rule"] == "builtin-floor" and "a push to trunk" in d["reason"], d
    assert agy_task.decide_command("git push origin feat/x", rules, None, "powershell", protected=["trunk"])["decision"] == "approve"
    assert agy_task.decide_command("git push -f origin feat/x", rules, None, "powershell", protected=["trunk"])["rule"] == "builtin-floor"
    assert agy_task.protected_branches({}) == ["main", "prod"] and agy_task.protected_branches({"protected_branches": []}) == ["main", "prod"]
