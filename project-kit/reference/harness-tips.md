# Harness tips

Small things that cost the orchestra hours before they were written down. Copy the ones that apply into your AGENTS.md "Practical notes" (both harnesses) or CLAUDE.md (Claude Code only).

## Windows PowerShell 5.1

**Commit messages and PR bodies go through files.** PowerShell 5.1 mangles quotes, `$`, backticks and newlines in arguments to native programs, so an inline `git commit -m "..."` or `gh pr create --body "..."` quietly loses text. Write the text to a UTF-8 file without a BOM, then:

```powershell
git commit -F <message-file>
gh pr create --title "<title>" --body-file <body-file>
gh pr comment <n> --body-file <comment-file>
```

Write that file with the agent's file-writing tool, or `[IO.File]::WriteAllText($path, $text, (New-Object Text.UTF8Encoding($false)))`. `Set-Content` and `Out-File` in 5.1 write a BOM (or the ANSI code page), and the BOM ends up at the start of the commit message or the first line of the PR. The pre-commit hook in `hooks/` strips BOMs from staged files, but not from messages.

**There is no `&&` or `||`.** Chain with `;` and guard with `if ($?) { ... }`. A here-string's closing `'@` must sit at column 0.

**Don't redirect a native program's stderr** (`2>&1`) in 5.1: each line becomes an error record and `$?` turns false even on exit code 0.

## Appending to notes and state files

**Use the Edit tool, not `Add-Content` or `>>`.** A shell append to a state or directives file is a command the permission system can't classify as a plain edit, so it raises a permission prompt every time, and the owner gets interrupted for a one-line note. The Edit tool's writes to the orchestra folder are already allowed. Append by editing the file's last line.

The inbox and queue helpers are the exception: run them as their skills say, because they lock the file.

## No visible windows

**Start every process hidden.** A console window that flashes up steals focus from whatever the owner is doing, and a run of them (one per test, one per poll) makes the machine unusable. On Windows:

- Scripts and servers you start: `pythonw` instead of `python`, or `Start-Process -WindowStyle Hidden`.
- Scheduled tasks run `pythonw`, never `python.exe`.
- Code that starts children: pass `creationflags=subprocess.CREATE_NO_WINDOW` (Python), or `windowsHide: true` (Node), through one wrapper module, and enforce it with a test (see `test_repo_hygiene.py`).
- A visible window is a bug: file it like one.

## Delegate out of the orchestrator

**The orchestrator doesn't run repros, browser checks or long investigations itself.** Each one fills its context with logs and screenshots it can't drop, and the owner waits while it works. Hand the item to a background subagent or a child session with a short brief, and keep the conclusion. A web UI is browser-tested by the worker that built it, not by the orchestrator afterwards.

## Push and open PRs without asking

**Workers push their feature branches and open PRs without asking first.** A pushed branch and an open PR are reversible, visible and cheap; a question to the owner costs a turn of his attention and blocks the slot. Protected branches, force-pushes and merges follow the project's "Merge and deploy" rules, which may still need a human.

## Smaller ones

- **Check live state before reporting it.** A notice about a session or run can be stale by the time you read it. Look it up (the session's status, the PR's state, the clock) before telling the owner.
- **Absolute paths in subagent briefs.** A subagent's working directory may reset between commands.
- **One full test suite at a time on a shared laptop.** Two in parallel slow both and cause timeouts that look like flakes.
