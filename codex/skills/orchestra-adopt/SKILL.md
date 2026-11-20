---
name: orchestra-adopt
description: Survey an existing repo read-only for orchestra adoption and write an adoption report plus draft context files to an output folder outside the repo, describing its existing merge, CI and deploy process as it is.
---

# Orchestra adopt

Inputs: the target repo path and an output folder outside it (both required; ask if missing), and optionally the orchestra state folder, a project slug and the kit folder (the `project-kit/` of an orchestra-skills checkout). The Claude skill `claude/skills/orchestra-adopt/SKILL.md` is the full version; follow its slot table, gap list and report layout when you have it.

Hard rules for the whole run:

- Read-only on the target. Write only in the output folder. No commits, pushes, fetches, branch switches, PRs, issues, labels, hooks, CI or settings changes, and `gh api` with GET only. Push or open a PR only if the user explicitly says so in chat, and then only through the repo's own contribution process.
- Never open `.env` files, keys, certificates, credential stores or other secret files. Never print a secret value or the credentials in a remote URL.
- Every finding cites `path:line`, a read command and its output, or "not found (searched: ...)".
- Merge and deploy is described, never redesigned. Write what the repo does today from docs, CI configs, branch protection and recent merged PRs. Don't propose a new pipeline; flag what agents need that it doesn't give, as questions.

Work in this order:

1. Record `git status --porcelain` on the target. Take the inventory with `git ls-files`.
2. Read the context docs (README, AGENTS/CLAUDE/CONTRIBUTING, CODEOWNERS, issue and PR templates, any work-policy, directives, roadmap and difficulty docs), the CI and release configs (workflows, gitlab-ci, Jenkinsfile, azure-pipelines, buildkite, Makefile/justfile, package scripts, release, deploy and merge scripts, changelog and version files, plus any doc a keyword search for merge, promot, release, deploy or hotfix turns up), branch protection and rulesets via read-only `gh api`, the tracker (labels, a few recent stories and merged PRs), the test commands and the hooks and whether they're enabled.
3. Map everything onto the checklist slots R1-R14, M1-M9 and O1-O7 from `project-kit/README.md` as present, partial, missing, n/a or unknown, with evidence. Check story validation piece by piece: Touches, Difficulty and Done when are separate requirements.
4. Write the merge and deploy walk-through from "branch ready" to production, plus hotfixes, and compare it with 3-5 recently merged PRs. Report differences without judging them.
5. List the gaps G1-G12 (where workers read CI results, who merges, local tests, pushing branches, story linking, backlog access including a `show` verb off GitHub, parking status, evidence, flake handling, Windows hygiene, paid runs and their caps, docs that contradict each other), each with evidence and a question.
6. Write drafts to `<out>/drafts/repo/` and `<out>/drafts/orchestra/`: full drafts from the kit templates for missing files, `<file>.additions.md` for partial ones, always `AGENTS.md.merge-and-deploy.md` and `projects/<slug>/state.how-work-lands.md`, and `BACKLOG-TOOL.gaps.md` if the backlog tool is missing or partial. Mark every unknown `TODO(owner): ...`.
7. Write `<out>/adoption-report.md`: summary, inputs and limits, checklist table, merge and deploy as it is, what the orchestra needs from it, the drafts list, next steps, and one numbered list of questions at the end, merge and deploy first.
8. Check the target's `git status --porcelain` is unchanged. Report the report path, the checklist counts, the three biggest gaps and the number of questions.
