"""AGENTS.md is the single source of repo context; CLAUDE.md imports it and adds only Claude-only notes.

Checks: CLAUDE.md starts with the `@AGENTS.md` import, AGENTS.md holds the key rule sections, and CLAUDE.md
repeats none of AGENTS.md's headings or rule lines.

Copy this into your test folder. Set ROOT_MARKERS or ROOT if the repo root isn't found, and edit KEY_HEADINGS to
the sections every harness must see. A heading matches when the AGENTS.md line starts with it, so
"## Merge and deploy" also matches "## Merge and deploy: always through the release train".
"""
from pathlib import Path

ROOT_MARKERS = ("AGENTS.md", ".git")


def _find_root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if all((parent / marker).exists() for marker in ROOT_MARKERS):
            return parent
    raise RuntimeError(f"No parent of {here} holds {ROOT_MARKERS}; set ROOT by hand")


ROOT = _find_root()

KEY_HEADINGS = (
    "## Work tracking",
    "## Merge and deploy",
    "## Claude Code and Codex both work here",
)


def _lines(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    return [ln.rstrip() for ln in text.strip().split("\n")]


def test_claude_md_imports_agents_md():
    claude = _lines(ROOT / "CLAUDE.md")
    assert claude[0] == "@AGENTS.md", "CLAUDE.md must start with the line @AGENTS.md"


def test_agents_md_has_key_sections():
    agents = _lines(ROOT / "AGENTS.md")
    for heading in KEY_HEADINGS:
        assert any(ln.startswith(heading) for ln in agents), f"AGENTS.md is missing section {heading!r}"


def test_claude_md_does_not_duplicate_agents_md():
    agents = {ln for ln in _lines(ROOT / "AGENTS.md") if len(ln.strip()) > 20}
    dup = [ln for ln in _lines(ROOT / "CLAUDE.md") if ln in agents]
    assert not dup, f"CLAUDE.md repeats AGENTS.md lines; keep repo rules only in AGENTS.md: {dup}"
