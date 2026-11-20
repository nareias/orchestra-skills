---
name: orchestra-adopt
description: Survey an existing repository read-only and work out what it needs to run under the orchestra. Maps the repo's docs, tracker, tests, hooks and its existing merge, CI and deploy process onto the project-kit checklist as present, partial or missing with file:line evidence, describes the merge and deploy process exactly as it is, and writes an adoption report plus draft context files with TODO(owner) markers to an output folder outside the repo. Never changes the target repo. Use when the user asks to adopt, onboard or prepare a repo for the orchestra, or runs /orchestra-adopt.
---

# Orchestra adopt

You prepare an existing repo for the orchestra without changing it. You read the repo, compare it with the project kit's checklist, and write a report and drafts the owner reviews and commits through their own process.

The most important part is **Merge and deploy**. The owner's company already has a merge, CI and release process, and it is fixed. You describe it faithfully, as it is, from evidence. You never redesign it, propose a replacement, or suggest the kit's optional pipeline specs to a repo that already has a process. Where the orchestra skills need something the pipeline doesn't provide, you name the gap and ask the owner how agents should work within the existing process.

## Inputs

From the brief or the user's message. Ask for anything required that's missing before you start.

| Input | Required | Meaning |
|---|---|---|
| Target repo | yes | Absolute path to a local checkout of the repo to survey. |
| Output folder | yes | Absolute path where you write everything. It must be **outside** the target repo and outside any orchestra state folder. Create it if missing. If it already holds an earlier report, write into a new dated subfolder. |
| Orchestra state folder | no | `<ORCHESTRA_DIR>`, if the owner already runs the orchestra. You read `registry.md` and `projects/<slug>/` there to mark orchestra-side slots; you never write there. |
| Project slug | no | Short name for the project. Default: the repo folder name, lower case. |
| Kit folder | no | The `project-kit/` folder of an orchestra-skills checkout, for the templates. Default: `$HOME\.claude\skills\orchestra-adopt\kit` if it exists. Without a kit you can still write the report; say in it that drafts are skeletal. |

## Hard rules

These hold for the whole run. If the user's brief says otherwise, follow the brief only where it explicitly permits more, and say so in the report.

1. **Read-only on the target.** Write only inside the output folder. No edits, no new files, no `git add/commit/checkout/switch/stash/fetch/pull/push/config <set>/worktree add`, no `gh pr create/merge/edit`, no `gh issue create/edit/comment`, no `gh label create`, no `gh api` other than GET, no CI or workflow changes, no hook installs, no package installs, no build or test runs that write into the repo (see rule 4).
2. **Never push, open PRs or change CI** unless the user explicitly says so in chat. Even then, do it only through the repo's own contribution process, as you described it in the report (its branch naming, PR template, reviewers, checks), and say what you did.
3. **Never open secret files.** Skip, without reading, any path matching: `.env`, `.env.*`, `*.env`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.jks`, `*.keystore`, `id_rsa*`, `id_ed25519*`, `*.kdbx`, `.netrc`, `.npmrc`, `.pypirc`, `.git-credentials`, `credentials*`, `*secret*`, `*.tfvars`, `*.tfstate`, `kubeconfig*`, `.aws/`, `.ssh/`, `.docker/config.json`. Note their existence by path only if it matters (e.g. "deploy reads an env file"). If a file you open turns out to hold a credential, stop reading it, don't quote it, and say "contains credentials, not read further".
4. **Never print secrets.** CI configs name secrets (`${{ secrets.X }}`, `$CI_DEPLOY_TOKEN`): you may say a step "uses a deploy credential stored as a CI secret", but don't copy secret names or values into the output unless the owner needs the name to act, and never a value. Redact userinfo in remote URLs (`https://<redacted>@host/...`). Don't run tests or builds by default: read how they run instead. Run a test only if the brief permits it, and then only in a way that writes nowhere in the repo.
5. **Evidence or it's unknown.** Every finding cites `path:line` (or `path:start-end`), a command and its relevant output, or "not found (searched: ...)". Don't infer a rule from habit alone; if commits suggest a convention no doc states, say "observed in history, not documented" with the commits.
6. **Describe, don't redesign.** For Merge and deploy, write what the repo does. No "should", no "consider adopting", no kit pipeline specs. The only proposals allowed there are for the agents' side: which existing commands they run, where they read results, what they may not do.

## Allowed read commands

Run them against the target with `git -C <repo>`, and give every `gh` command `--repo <owner>/<repo>` (or the full `repos/<owner>/<repo>/...` API path): `gh` has no `-C`, and your working directory may be elsewhere or reset between commands. They change nothing. In Windows PowerShell 5.1, `gh ... --json` piped to `ConvertFrom-Json` yields one array object: assign it to a variable and loop over that.

```text
git -C <repo> rev-parse --show-toplevel --abbrev-ref HEAD
git -C <repo> ls-files                         (the file inventory; prefer it over a filesystem walk)
git -C <repo> log --oneline -n 50 [-- <path>]
git -C <repo> log --merges --oneline -n 20      (merge method in practice)
git -C <repo> log --format="%h %an %s" -n 30 origin/<main>   (who lands commits; report roles, not names)
git -C <repo> branch -r
git -C <repo> config --get core.hooksPath
git -C <repo> remote get-url origin            (redact userinfo)
gh repo view --json nameWithOwner,defaultBranchRef,visibility,mergeCommitAllowed,squashMergeAllowed,rebaseMergeAllowed,deleteBranchOnMerge
gh api repos/<owner>/<repo>/branches/<default>/protection          (GET; 403/404 -> "unknown", say why)
gh api repos/<owner>/<repo>/rulesets                               (GET)
gh label list --limit 200
gh issue list --state all --limit 30 --json number,title,labels,state
gh issue view <n> --json title,body,labels      (two or three recent stories, to see the real format)
gh pr list --state merged --limit 20 --json number,title,mergedBy,mergeCommit,headRefName,labels
gh pr view <n> --json title,body,comments,statusCheckRollup,reviews   (two or three recent PRs: evidence, checks, reviews)
gh run list --limit 20                          (if the repo uses Actions)
gh workflow list
```

For GitLab, Jira, Azure DevOps or Jenkins, use their CLI's equivalent read/list commands if installed and authenticated, else read the config files and mark the live settings `unknown`. Never authenticate on the user's behalf.

## Steps

### 1. Set up

1. Check the target is a git checkout and the output folder is outside it. Create `<out>/` with `adoption-report.md` (written last), `drafts/repo/`, `drafts/orchestra/`.
2. Record: repo root, current branch, default branch, remote host (github / gitlab / other), `gh` availability and whether it can see the repo (`gh repo view`). Don't fetch: say how old the local default branch is (`git log -1 --format=%cr origin/<default>`).
3. Take the file inventory with `git ls-files`. Search it for the files below rather than walking the disk.

### 2. Read what the repo already says

Read each that exists, in full if short, else the relevant parts. Note `path:line` for everything you use.

- **Context and rules:** `README*`, `AGENTS.md`, `CLAUDE.md`, `.claude/` (settings only, not secrets), `CONTRIBUTING*`, `CODEOWNERS` (root, `.github/`, `docs/`), `SECURITY*`, `DIRECTIVES.md` or similar, `docs/` indexes, any roadmap or plan doc, ADRs.
- **Work tracking:** `.github/ISSUE_TEMPLATE/*`, `.github/PULL_REQUEST_TEMPLATE*`, `.gitlab/issue_templates/`, any work-policy doc (`WORK.md`, `docs/process*`), any backlog script (`scripts/*work*`, `scripts/*issue*`, `scripts/*jira*`, Makefile targets). Then the live tracker: labels, a few recent stories and PRs. Note the story format actually used, the labels or fields actually used, and how PRs link stories (`Closes #n`, a Jira key in the title, a branch prefix).
- **CI and merge:** `.github/workflows/*`, `.gitlab-ci.yml`, `Jenkinsfile`, `azure-pipelines.yml`, `.buildkite/`, `.circleci/`, `bitbucket-pipelines.yml`, `Makefile`, `justfile`, `Taskfile*`, `package.json` scripts, `tox.ini`/`noxfile.py`, `pyproject.toml` test config, any `scripts/*merge*`, `*release*`, `*deploy*`, `*promote*`, `*nightly*`, `*publish*`, `deploy/`, `infra/`, `CHANGELOG*`, `changelog.d/`, version files, `.releaserc*`, `release-please*`. Then the live settings: branch protection, rulesets, merge methods allowed, recent merged PRs (who merged, how, what checks ran), recent CI runs.
- **Tests and hooks:** test folders and how they're run (the exact commands, with flags and environment), focused-test syntax, how long the suite takes if the docs say, `.pre-commit-config.yaml`, `.husky/`, `lefthook.yml`, a hooks folder and whether `core.hooksPath` points at it, guardrail tests (repo hygiene, doc sync, lint rules that enforce a written rule).
- **Keyword search across the docs.** The process is often described in a design doc or a work-policy section rather than in CI files. Search every tracked Markdown and text file (`git grep -n -i -E` with the pathspec `'*.md' '*.txt' '*.rst'`) for: `merge`, `squash`, `rebase`, `promot`, `release`, `deploy`, `hotfix`, `protected`, `CODEOWNERS`, `review`, `approv`, `required check`, `pipeline`, `nightly`, `flak`, `changelog`, `version`, `cost`, `budget`, `cap`. Read each doc that has a cluster of hits, even if its name doesn't suggest it (a `design/branch-*.md`, a "Merging" section in WORK.md).
- **Orchestra state** (only if given): `registry.md`, the files directly in the folder (a `portable/` subfolder may hold `settings-notes.md`), and `projects/<slug>/`: which of the orchestra files exist. Read file names and headings only, with three exceptions: whether `registry.md` mentions the slug, the "How work lands" line of `state.md`, which you compare with your merge walk-through, and presence checks (a count of matches, not the lines) for a job your walk-through says an orchestra role runs, e.g. `nightly` in `crons.md`. Don't copy any other contents into the report: these files hold the owner's private notes.

### 3. Map onto the checklist

Use these slot ids; they match `project-kit/README.md`. For each, give a status and evidence:

- **present:** the repo has it and it does what the orchestra needs.
- **partial:** something exists but lacks a piece the skills rely on; name the piece.
- **missing:** not found; say what you searched.
- **n/a:** doesn't apply (say why).
- **unknown:** couldn't be checked (permission, no CLI, private settings); say what would settle it.

| Slot | What the orchestra needs |
|---|---|
| R1 AGENTS.md | Single source of repo rules for every harness, with sections for work tracking, merge and deploy, and both harnesses. A section with another title that covers the same ground counts; name it. |
| R2 CLAUDE.md | First line `@AGENTS.md`; only Claude-only notes. |
| R3 Work policy | WORK.md or equivalent: story format, labels/statuses, picking up, handoff, attempt log and stuck rule, flake policy, worker model routing. |
| R4 Directives | A repo doc of the owner's standing rules that overrides older text (DIRECTIVES.md or equivalent). |
| R5 Story difficulty | Where "hard" work classes are recorded (story-difficulty doc or a section). |
| R6 Orchestra guide | Cross-harness guide: roles per harness, shared state, transferring a story. |
| R7 Backlog tool | Implements the BACKLOG-CLI verbs `ready`, `start`, `new`, `set` (and `show` if the tracker isn't GitHub). Check each verb and flag against `BACKLOG-CLI.md`. |
| R8 Story validation | `ready` refuses a story without Goal/Context/Scope/Done when, a Touches line, a Difficulty line, and a Done-when item. Check each separately: a tool that checks Touches but not Difficulty is partial. |
| R9 Tracker labels/fields | type, owner, status (incl. a parking status like `needs-refinement`), priority blocker, size, area. |
| R10 Story template | The tracker's issue template has every story section, including Touches and Difficulty. |
| R11 Hooks | BOM-strip pre-commit (if anyone commits from Windows PowerShell), other hooks; how they're enabled per clone. |
| R12 Guardrail tests | AGENTS.md/CLAUDE.md sync test; BOM test; windowless-process test (if Windows); any others that enforce written rules. |
| R13 Test commands | The exact commands for the full suite, a focused test, and a docs-only change, with any environment they need. |
| R14 Plan docs | A roadmap or plan doc the planner keeps and the health check reads; where a daily log would live (`docs/log/` by default). |
| M1 Protected branches | Which branches nobody pushes to; how it's enforced (protection, rulesets, convention). |
| M2 Who may merge | Humans only, the author, a bot, a merge queue; whether an agent may merge its own PR. |
| M3 Required before merge | Required checks, reviews, CODEOWNERS approvals, signed commits, linear history, a merge tool. |
| M4 CI results for agents | Where results appear (PR checks, a comment, a dashboard, a chat channel) and the exact command an agent uses to read them. |
| M5 Merge method | squash / merge commit / rebase, branch deletion, PR title/body conventions, story linking. |
| M6 After merge | Promotion, release, deploy: triggers, environments, who approves. |
| M7 Hotfix | How an urgent fix reaches production. |
| M8 Versions and changelog | Who bumps versions and writes release notes, and how. |
| M9 Flaky tests | Any retry or quarantine policy. |
| O1 Registry | The project registered in `<ORCHESTRA_DIR>/registry.md`. |
| O2 Directives files | `projects/<slug>/directives.md` and `directives-log.md`. |
| O3 Lead state | `projects/<slug>/state.md` (the lead creates it; check its "How work lands" line if it exists). |
| O4 Crons | `projects/<slug>/crons.md`. |
| O5 Health checks | `projects/<slug>/health-checks.md` with an expiring-credentials table. |
| O6 Usage log | `projects/<slug>/usage-log.jsonl` (created by the lead on first launch; missing is fine before then). |
| O7 Settings notes | `settings-notes.md` in the orchestra folder (or its `portable/` subfolder). |

Without an orchestra folder, mark O1-O7 `missing (no orchestra folder given)` and draft them.

### 4. Describe Merge and deploy

Write the repo's process as a numbered walk-through from "a branch is ready" to "it runs in production", using only evidence. For each step: what happens, who or what does it, the exact command or UI, and the evidence. Then the same for hotfixes. Mark anything you couldn't confirm `TODO(owner): confirm` and say what you saw.

Cover, where the repo has them:
- **Who or what runs each step.** A person, a CI system, a merge script, a scheduled job, or an orchestra role (an orchestrator cron that starts a nightly job, a lead that merges). Steps an orchestra role runs must also appear in its files (e.g. the job in `crons.md`); say whether they do.
- **What a run costs.** If the suite or CI runs on paid infrastructure, record the cost per run the docs give, any cap and where it's enforced, and the free fallback. Use the figures the repo states; don't estimate.
- **Rules for a red mainline.** Whether merging continues, who fixes it, and how a fix is verified.

Check your walk-through against reality: compare the documented process with 3-5 recently merged PRs (`gh pr list --state merged`, `gh pr view` with `comments` and `statusCheckRollup`). If no CI checks appear on PRs, look for the evidence in PR comments. Report any difference plainly ("docs say squash; the last 5 PRs were merge commits"), without judging which is right.

Check the docs against each other too. When two docs describe the same step differently (one says open PRs with one command, another says never use it), report both with their `path:line` and add a question. Don't pick a winner.

### 5. Find what the skills need that the process doesn't give

Check each of these and list the ones that are gaps, each with the evidence and a question for the owner. Don't propose new pipeline pieces to fill them; ask how agents should work within what exists.

- **G1 Where workers read CI results.** Can an agent see check results on its PR from the command line (e.g. `gh pr checks`, a CI CLI)? If results live only in a web UI or a chat channel, workers can't verify their own work.
- **G2 Who merges.** The lead integrates work after review. If only humans may merge, the lead's "integrate" becomes "mark ready for review and hand to a human", and the attempt log's "met" waits on that human. Record which.
- **G3 Running the tests locally.** Can a worker run the full suite and a focused test on the laptop or a dev container? How long does it take? Any services or credentials it needs?
- **G4 Pushing branches.** May agents push feature branches and open PRs (draft or ready)? Branch naming rules?
- **G5 Story linking.** How a PR names its story so the tracker closes it (keyword, key in title, branch name).
- **G6 Backlog access.** Can agents read and write the tracker from the command line? Which verbs of BACKLOG-CLI.md are missing? The troubleshooter and escalation skills call `gh issue view` and `gh pr view` directly: on a non-GitHub tracker, flag that a `show` verb is needed.
- **G7 Parking.** A status or label for parked or too-thin stories (the skills use `needs-refinement`).
- **G8 Evidence.** What a PR must show before merge (CI checks, test output, screenshots), and whether an agent can produce it.
- **G9 Flake handling.** Whether the pipeline's own retries could hide a real failure from the "passing rerun on the same commit" rule.
- **G10 Windows hygiene.** If agents commit from Windows PowerShell 5.1: is there a BOM guard? Do code paths start child processes windowless?
- **G11 Paid runs.** Does running the suite or CI spend money? Is there a cap, and does it bind agents? What do workers do when it refuses?
- **G12 Doc contradictions.** Every pair of docs that disagree on a step agents follow, from step 4.

### 6. Write the drafts

In `<out>/drafts/`, mirroring where each file would go: `drafts/repo/<path in the repo>` and `drafts/orchestra/<path in the orchestra folder>`.

- **Missing file:** a full draft from the kit template, filled with everything you found, with `TODO(owner): <what to decide or confirm>` wherever you lack evidence. Delete the template's guidance comments you've resolved; keep the ones the owner still needs.
- **Existing but partial file:** don't redraft it. Write `drafts/repo/<path>.additions.md`: each missing section as ready-to-paste text, and where it goes (after which heading, `path:line`).
- **Present file:** no draft.
- **Always** write `drafts/repo/AGENTS.md.merge-and-deploy.md`: the "Merge and deploy" section for AGENTS.md, filled from step 4 in the template's bullet order, every line traceable to evidence or marked TODO(owner). If AGENTS.md already has an equivalent section, write this as a comparison: what it says, what you found, any differences.
- **Always** write `drafts/orchestra/projects/<slug>/state.how-work-lands.md`: the one-paragraph "How work lands" line the lead will put in `state.md`, derived from step 4 (e.g. "worker opens a PR; required checks X and Y; a human reviewer merges; the lead marks the story met when the PR merges").
- **Backlog tool:** if R7 is missing or partial, write `drafts/repo/BACKLOG-TOOL.gaps.md`: the verb-by-verb mapping of BACKLOG-CLI.md onto this tracker (which labels, fields, transitions and commands each verb uses) and what's missing. A contract mapping only, no code.
- Drafts never contain secrets, personal data from issues or commits beyond what the owner needs (use roles like "a maintainer", not names, unless naming who may merge requires it), or text copied from private orchestra files.

### 7. Write the report

`<out>/adoption-report.md`, in this order:

1. **Summary:** five lines at most: the repo, how ready it is (counts of present/partial/missing), the biggest gap, and whether Merge and deploy is fully understood.
2. **Inputs and limits:** what you were given, what you couldn't check (permissions, no CLI, stale local branch) and the commands you ran.
3. **Checklist:** one table, slot / status / evidence / what's needed. Every row has evidence.
4. **Merge and deploy, as it is:** the walk-through from step 4, then the PR-history comparison.
5. **What the orchestra needs from this process:** the gaps from step 5.
6. **Drafts:** a list of every file in `drafts/`, one line each: what it is and where it goes.
7. **Next steps for the owner:** review the drafts, answer the questions, commit the repo files through the repo's normal process, create the orchestra files, register the project, start the orchestrator.
8. **Questions:** one numbered list, everything you need the owner to decide or confirm, each tagged with its slot id. Put the merge and deploy questions first. This is the only place questions appear; elsewhere, point at them by number.

### 8. Check your output and report

1. Re-read the report against the hard rules: no secret values, no redacted-URL leaks, no "should adopt" language in Merge and deploy, every row with evidence.
2. Confirm nothing changed in the target: `git -C <repo> status --porcelain` matches what it was at the start (record it in step 1).
3. Final message to the user: the report path, the checklist counts, the three biggest gaps, the number of questions, and that the target repo is unchanged.

## Running as a subagent

When the `orchestra-adopter` agent runs this skill, it has no chat with the user: everything comes from its prompt. Missing required inputs make it stop and return `ADOPT QUESTION: <what's missing>`. Its final message is the report described in step 8, starting `ADOPT DONE <slug>: <report path>`, or `ADOPT BLOCKED <slug>: <why>` with what it finished.
