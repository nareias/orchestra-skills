"""Repo hygiene guardrails that a written rule alone didn't hold.

1. No tracked text file starts with a UTF-8 BOM. PowerShell 5.1's Set-Content / Out-File write one. The pre-commit
   hook in hooks/ strips them; this test catches a clone where the hook isn't enabled.
2. No bare subprocess calls in source code. A child started without CREATE_NO_WINDOW opens a console window when its
   parent is windowless (pythonw, a scheduled task, a GUI). Source code starts processes through one wrapper module.

Copy this into your test folder and edit the constants. Delete test 2 if your project never runs on Windows or has no
Python source; write the same check for your language if it isn't Python.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

BOM = b"\xef\xbb\xbf"
SUFFIXES = (".py", ".md", ".json", ".toml", ".yml", ".yaml")

# Test 2: where source code lives, and the one module allowed to call subprocess directly.
SOURCE_PREFIXES = ("src/", "scripts/")
PROCESS_WRAPPER = "src/<package>/proc.py"  # TODO: your wrapper's path, relative to the repo root
BARE_SUBPROCESS = re.compile(r"\bsubprocess\.(run|Popen|check_output|check_call|call)\(")


def repo_root() -> Path:
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not available")
    here = Path(__file__).resolve().parent
    top = subprocess.run([git, "rev-parse", "--show-toplevel"], cwd=here, capture_output=True, text=True)
    if top.returncode != 0:
        pytest.skip("not inside a git checkout")
    return Path(top.stdout.strip())


def tracked_files() -> list[Path]:
    root = repo_root()
    names = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, text=True, check=True).stdout
    return [root / n for n in names.split("\0") if n.endswith(SUFFIXES)]


def test_no_tracked_text_file_starts_with_a_utf8_bom():
    files = tracked_files()
    assert files, f"git ls-files found no {SUFFIXES} files"
    bad = [f.as_posix() for f in files if f.is_file() and f.read_bytes()[:3] == BOM]  # deleted files are skipped
    assert not bad, "UTF-8 BOM at the start of: " + ", ".join(sorted(bad))


def test_no_bare_subprocess_calls_outside_the_wrapper():
    """A line that passes CREATE_NO_WINDOW itself, or carries a `proc-ok` comment, is allowed."""
    root = repo_root()
    bad = []
    for f in tracked_files():
        rel = f.relative_to(root).as_posix()
        name = rel.rsplit("/", 1)[-1]
        if f.suffix != ".py" or not f.is_file() or not rel.startswith(SOURCE_PREFIXES):
            continue
        if rel == PROCESS_WRAPPER or name.startswith("test_"):
            continue
        for n, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if BARE_SUBPROCESS.search(line) and "CREATE_NO_WINDOW" not in line and "proc-ok" not in line:
                bad.append(f"{rel}:{n}")
    assert not bad, f"start processes through {PROCESS_WRAPPER}, not bare subprocess calls: " + ", ".join(bad)
