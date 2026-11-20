"""Offline tests for the launchers: argument building, bypass refusal, report parsing, the pre-push guard."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_task  # noqa: E402
import codex_task  # noqa: E402
import orchestra_launch as ol  # noqa: E402

HOOK = Path(__file__).resolve().parent / "hooks" / "pre-push"
Z = "0" * 40


class Args(unittest.TestCase):
    def test_codex_args_are_sandboxed_and_global_before_exec(self):
        a = codex_task.Codex().build_args("codex", wt=Path("w"), last_message=Path("l.md"), model=None, effort="low",
                                          roots=["r1"], extra=[], session=None)
        self.assertIn("--approve-for-me", a)
        self.assertEqual(a[a.index("-s") + 1], "workspace-write")
        self.assertIn("sandbox_workspace_write.network_access=true", a)
        self.assertLess(a.index("--approve-for-me"), a.index("exec"))
        ol.check_args(a)

    def test_codex_resume_uses_session(self):
        a = codex_task.Codex().build_args("codex", wt=Path("w"), last_message=Path("l.md"), model="m", effort=None,
                                          roots=[], extra=[], session="abc")
        self.assertEqual(a[a.index("exec") + 1], "resume")
        self.assertEqual(a[-2:], ["abc", "-"])

    def test_claude_args_and_resume(self):
        c = claude_task.Claude()
        a = c.build_args("claude", wt=Path("w"), last_message=Path("l"), model="sonnet", effort="medium", roots=["r"], extra=[], session="sid")
        self.assertEqual(a[a.index("--permission-mode") + 1], "auto")
        self.assertEqual(a[a.index("--resume") + 1], "sid")
        ol.check_args(a)

    def test_bypass_refused(self):
        for bad in ("--dangerously-bypass-approvals-and-sandbox", "--dangerously-skip-permissions", "bypassPermissions"):
            with self.assertRaises(ol.LauncherError):
                ol.check_args(["x", bad])


class Parsing(unittest.TestCase):
    def test_result_of(self):
        self.assertEqual(ol.result_of("DONE 4: ok"), "DONE")
        self.assertEqual(ol.result_of("\n**BLOCKED 4:** no"), "BLOCKED")
        self.assertIsNone(ol.result_of("hello"))

    def test_claude_session_and_result(self):
        c = claude_task.Claude()
        ev = [{"type": "system", "session_id": "s1"}, {"type": "result", "result": "DONE 1: x", "session_id": "s1"}]
        self.assertEqual(c.session_id(ev), "s1")
        self.assertEqual(c.final_message(ev, Path("none")), "DONE 1: x")


class Hook(unittest.TestCase):
    def run_hook(self, line, allow=""):
        sh = shutil.which("sh") or r"C:\Program Files\Git\bin\sh.exe"
        env = dict(os.environ, ORCHESTRA_ALLOW_PROTECTED_PUSH=allow)
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["git", "init", "-q", d], check=True)
            for n in range(2):
                subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", str(n)], check=True)
            head = subprocess.run(["git", "-C", d, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
            parent = subprocess.run(["git", "-C", d, "rev-parse", "HEAD~1"], capture_output=True, text=True).stdout.strip()
            text = line.format(head=head, parent=parent, z=Z) + "\n"
            return subprocess.run([sh, str(HOOK), "origin", "u"], cwd=d, input=text.encode(), env=env, capture_output=True).returncode

    def test_cases(self):
        self.assertEqual(self.run_hook("refs/heads/x {head} refs/heads/feat/a {parent}"), 0)
        self.assertEqual(self.run_hook("refs/heads/x {head} refs/heads/feat/a {z}"), 0)
        self.assertNotEqual(self.run_hook("refs/heads/x {parent} refs/heads/feat/a {head}"), 0)
        self.assertNotEqual(self.run_hook("refs/heads/x {head} refs/heads/main {parent}"), 0)
        self.assertEqual(self.run_hook("refs/heads/x {head} refs/heads/main {parent}", allow="1"), 0)
        self.assertNotEqual(self.run_hook("(delete) {z} refs/heads/prod {head}", allow="1"), 0)


if __name__ == "__main__":
    unittest.main()
