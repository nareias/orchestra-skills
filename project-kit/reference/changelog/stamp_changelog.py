"""Stamp the changelog.d/ fragments pending on the main branch into the version file and CHANGELOG.md.

ONLY IF YOUR PIPELINE LACKS ONE. If your team already versions releases (release-please, semantic-release, a release
job, a person), use that and delete this folder.

    python3 stamp_changelog.py --version-file src/app/__init__.py            # stamp this checkout and commit, no push
    python3 stamp_changelog.py --version-file src/app/__init__.py --push     # what the Action runs: reset, stamp, push, retry

Standard library only, so a CI runner can run it with its own python3 on a fresh checkout. Each PR that merged
fragments gets its own version, oldest merge first: the biggest bump among its fragments on top of the current version.
Its entry goes into CHANGELOG.md under that version and the merge date, with `(#<pr>)` added when the text doesn't cite
the PR. The version file gets the last version, the fragments are deleted, and one commit by github-actions[bot],
"Stamp <version> (#<pr>)", records it. No fragments pending: no commit.

The version file is any text file whose version matches --version-re: a regex with exactly three groups, major, minor
and patch, joined by dots. The default matches a Python `__version__ = "x.y.z"` line; for package.json use
--version-re '"version":\\s*"(\\d+)\\.(\\d+)\\.(\\d+)"'.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

CHANGELOG = "CHANGELOG.md"
FRAGMENT_DIR = "changelog.d"
BUMPS = ("patch", "minor")  # in order of size; major stays the owner's call, made by hand
DEFAULT_VERSION_RE = r'^__version__\s*=\s*"(\d+)\.(\d+)\.(\d+)"'
PR_RES = (re.compile(r"\(#(\d+)\)\s*$"), re.compile(r"^Merge pull request #(\d+)\b"))
BOT = ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com")


class FragmentError(ValueError):
    """A fragment that can't be stamped. The message says why."""


# ---- fragments ----

def is_fragment(path):
    return path.startswith(FRAGMENT_DIR + "/") and path.endswith(".md") and path != f"{FRAGMENT_DIR}/README.md"


def parse_fragment(text):
    """(bump, entry text) of a fragment: the first line is `minor` or `patch`, the rest is the entry. Raises FragmentError."""
    first, _, rest = text.replace("\r\n", "\n").lstrip("﻿").partition("\n")
    bump = first.strip().lower()
    if bump not in BUMPS:
        raise FragmentError(f"the first line must be `minor` or `patch` (major is made by hand), not {first.strip()!r}")
    entry = "\n".join(x.rstrip() for x in rest.strip("\n").splitlines()).strip()
    if not entry:
        raise FragmentError("the fragment has no entry text after its bump line")
    return bump, entry


def read_version(text, version_re):
    m = version_re.search(text)
    return tuple(int(x) for x in m.groups()[:3]) if m else None


def write_version(text, version_re, version):
    """`text` with the matched version (groups 1-3) replaced and everything around it kept."""
    m = version_re.search(text)
    return text[:m.start(1)] + vtext(version) + text[m.end(3):]


def next_version(current, bump):
    return (current[0], current[1] + 1, 0) if bump == "minor" else (current[0], current[1], current[2] + 1)


def vtext(version):
    return ".".join(map(str, version))


def add_section(changelog, version, date, entry):
    """`changelog` with a new `## x.y.z - date` section holding `entry` on top of its entries."""
    m = re.search(r"^## \d", changelog, re.M)
    at = m.start() if m else len(changelog)
    head = changelog[:at].rstrip("\n") + "\n\n" if changelog[:at].strip() else ""
    return head + f"## {vtext(version)} - {date}\n\n{entry}\n\n" + changelog[at:].lstrip("\n")


def cite(entry, pr):
    """The entry with `(#pr)` appended when it doesn't mention the PR already."""
    if pr is None or re.search(rf"#{pr}\b", entry):
        return entry
    return entry + f" (#{pr})"


# ---- git ----

def git(repo, *args, ok=(0,), bot=False):
    env = None
    if bot:
        env = {**os.environ, "GIT_AUTHOR_NAME": BOT[0], "GIT_AUTHOR_EMAIL": BOT[1],
               "GIT_COMMITTER_NAME": BOT[0], "GIT_COMMITTER_EMAIL": BOT[1]}
    p = subprocess.run(["git", *args], cwd=repo, env=env, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode not in ok:
        raise RuntimeError(f"git {' '.join(args)}: {(p.stderr or p.stdout).strip()}")
    return p.returncode, p.stdout


def pending(repo):
    out = git(repo, "ls-files", "--", FRAGMENT_DIR + "/")[1]
    return sorted(f for f in out.splitlines() if is_fragment(f.strip()))


def first_parent_order(repo):
    """{commit: position} along HEAD's first-parent line, oldest 0."""
    shas = git(repo, "rev-list", "--first-parent", "--reverse", "HEAD")[1].split()
    return {sha: i for i, sha in enumerate(shas)}


def adding_commit(repo, path):
    """(sha, date, subject) of the main-line commit that added `path`: the squash, or the merge for a merge-method PR."""
    out = git(repo, "log", "--first-parent", "--diff-merges=first-parent", "--diff-filter=A", "--no-patch", "-1",
              "--format=%H%x00%cs%x00%s", "--", path)[1].strip()
    if not out:
        raise FragmentError(f"{path}: no commit on this branch added it")
    sha, date, subject = out.split("\x00", 2)
    return sha, date, subject.splitlines()[0] if subject else ""


def pr_of(subject):
    for rx in PR_RES:
        m = rx.search(subject)
        if m:
            return int(m.group(1))
    return None


def plan(repo, version_file, version_re):
    """The stamp, oldest merge first: [(version, pr or None, date, entry, [fragments])]. Empty when nothing is pending."""
    paths = pending(repo)
    if not paths:
        return []
    root = Path(repo)
    current = read_version((root / version_file).read_text(encoding="utf-8"), version_re)
    if current is None:
        raise FragmentError(f"no version matching {version_re.pattern!r} in {version_file}")
    order = first_parent_order(repo)
    groups = {}
    for path in paths:
        sha, date, subject = adding_commit(repo, path)
        pr = pr_of(subject)
        try:
            bump, entry = parse_fragment((root / path).read_text(encoding="utf-8"))
        except FragmentError as e:
            raise FragmentError(f"{path}: {e}") from e
        pos = order.get(sha, -1)
        g = groups.setdefault(("pr", pr) if pr else ("commit", sha),
                              {"pos": pos, "pr": pr, "date": date, "bumps": [], "entries": [], "paths": []})
        g["pos"] = min(g["pos"], pos)
        g["date"] = max(g["date"], date)
        g["bumps"].append(bump)
        g["entries"].append(entry)
        g["paths"].append(path)
    steps = []
    for g in sorted(groups.values(), key=lambda g: g["pos"]):
        current = next_version(current, max(g["bumps"], key=BUMPS.index))
        steps.append((current, g["pr"], g["date"], cite("\n".join(g["entries"]), g["pr"]), g["paths"]))
    return steps


def stamp(repo, version_file, version_re, log=print):
    """Stamp everything pending in the checkout at `repo` and commit as the bot. Returns the new version text, or None."""
    steps = plan(repo, version_file, version_re)
    if not steps:
        log("no changelog fragments pending")
        return None
    root = Path(repo)
    changelog_path = root / CHANGELOG
    changelog = changelog_path.read_text(encoding="utf-8").replace("\r\n", "\n") if changelog_path.exists() else "# Changelog\n"
    for version, pr, date, entry, _ in steps:
        changelog = add_section(changelog, version, date, entry)
    last = steps[-1][0]
    source = (root / version_file).read_text(encoding="utf-8").replace("\r\n", "\n")
    changelog_path.write_text(changelog, encoding="utf-8", newline="\n")
    (root / version_file).write_text(write_version(source, version_re, last), encoding="utf-8", newline="\n")
    git(repo, "rm", "-q", "--", *[p for step in steps for p in step[4]])
    git(repo, "add", "--", CHANGELOG, version_file)
    subject = f"Stamp {vtext(last)}" + (f" (#{steps[-1][1]})" if steps[-1][1] else "")
    message = [subject]
    if len(steps) > 1:
        message += ["", *[f"- {vtext(v)}" + (f" (#{pr})" if pr else "") for v, pr, *_ in steps]]
    git(repo, "commit", "-q", "-m", "\n".join(message), bot=True)
    for version, pr, *_ in steps:
        log(f"stamped {vtext(version)}" + (f" for #{pr}" if pr else ""))
    return vtext(last)


def stamp_and_push(repo, version_file, version_re, remote="origin", branch="main", tries=5, log=print):
    """The Action's loop: reset to the remote branch, stamp, push. A rejected push (the branch moved) starts over.
    Returns 0 when stamped and pushed or nothing was pending, 1 after `tries` rejected pushes."""
    for attempt in range(1, tries + 1):
        git(repo, "fetch", "-q", remote, branch)
        git(repo, "reset", "-q", "--hard", f"{remote}/{branch}")
        version = stamp(repo, version_file, version_re, log=log)
        if version is None:
            return 0
        rc, _ = git(repo, "push", "-q", remote, f"HEAD:refs/heads/{branch}", ok=(0, 1))
        if rc == 0:
            log(f"pushed Stamp {version} to {remote}/{branch}")
            return 0
        log(f"push rejected (try {attempt} of {tries}): {branch} moved; stamping again on the new {branch}")
    log(f"gave up after {tries} rejected pushes")
    return 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--version-file", required=True, help="path, relative to the repo, of the file holding the version")
    ap.add_argument("--version-re", default=DEFAULT_VERSION_RE,
                    help="regex with three groups (major, minor, patch) that finds the version in the version file")
    ap.add_argument("--push", action="store_true", help="reset to the remote branch, stamp, push, retry a rejected push")
    ap.add_argument("--tries", type=int, default=5)
    ap.add_argument("--remote", default="origin")
    ap.add_argument("--branch", default="main")
    ap.add_argument("--repo", default=".")
    a = ap.parse_args(argv)
    version_re = re.compile(a.version_re, re.M)
    if version_re.groups < 3:
        print("stamp_changelog.py: --version-re needs three groups: major, minor, patch")
        return 2
    try:
        if a.push:
            return stamp_and_push(a.repo, a.version_file, version_re, a.remote, a.branch, a.tries)
        stamp(a.repo, a.version_file, version_re)
        return 0
    except (FragmentError, RuntimeError) as e:
        print(f"stamp_changelog.py: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
