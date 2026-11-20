# Changelog fragments with a bot stamp

**Only if your pipeline lacks one.** If your team already versions releases (a release job, release-please, semantic-release, a release manager), keep that and delete this folder. The kit never replaces an existing pipeline.

## Why

When every PR edits the version line and the top of CHANGELOG.md, any two PRs in flight conflict, and the loser rebases and reruns its suite for a one-line change. Fragments move that edit to after the merge: each PR adds its own file, which never conflicts, and a bot turns the merged fragments into versions.

## How it works

1. A PR that changes behaviour adds `changelog.d/<branch-name>.md`. The first line is `minor` or `patch`; the rest is the entry, in the words a reader of the changelog needs.
2. The PR never edits the version file or CHANGELOG.md. A merge tool or test can refuse a hand edit.
3. After the squash-merge, `changelog.yml` runs `stamp_changelog.py --push` on main. Each merged PR gets its own version (the biggest bump among its fragments), its entry goes under that version and the merge date, the fragments are deleted, and one `Stamp <version> (#<pr>)` commit by `github-actions[bot]` lands on main.
4. If main moved while it worked, the push is rejected and it starts over, up to `--tries` times.
5. Major versions are made by hand by the owner.

## Install

- Copy `stamp_changelog.py` to `scripts/` and `changelog.yml` to `.github/workflows/`. Set `--version-file` (and `--version-re` if the version isn't a Python `__version__` line) in the workflow.
- Add `changelog.d/README.md` explaining the format; the script skips it.
- If main is protected, let `github-actions[bot]` push the stamp commit, or run the stamp as a PR your merge rule accepts.
- In AGENTS.md "Merge and deploy", say: PRs add a fragment and never edit the version or CHANGELOG.md; the bot's Stamp commits are the one exception to "never push to main".
- Optional test: every `changelog.d/*.md` has a valid bump line and entry, and CHANGELOG.md's headings are unique, descending, and led by the current version.

Not on GitHub: the script is CI-agnostic. Run `stamp_changelog.py --push` from any post-merge job with a token that may push to main.
