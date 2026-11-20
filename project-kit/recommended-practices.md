# Recommended practices

Each practice here is a rule the orchestra lives by, with the incident that made it a rule. Most incidents come from the project this kit was extracted from, anonymized and with details generalized. A story marked *(illustrative)* is a typical case of the failure the practice prevents, not a record of one event. Read the story before you decide a practice doesn't apply to you: most of them looked unnecessary until the day they weren't.

The practices are about **planning and execution**: how work is cut, run, watched, unstuck and recorded. How code is merged, tested in CI, promoted and deployed belongs to your team, and the kit doesn't change it. Where a practice touches merging, it says what the orchestra needs from your pipeline, not how your pipeline should work. If you have no pipeline yet, the last section has specs you can build from.

Contents:

1. [Touches: safe parallel slots](#1-touches-safe-parallel-slots)
2. [The attempt log, the stuck rule and second opinions](#2-the-attempt-log-the-stuck-rule-and-second-opinions)
3. [Difficulty-based model routing](#3-difficulty-based-model-routing)
4. [A directives digest plus an append-only log](#4-a-directives-digest-plus-an-append-only-log)
5. [AGENTS.md as the single cross-harness source](#5-agentsmd-as-the-single-cross-harness-source)
6. [Guardrails in hooks and tests, not prose](#6-guardrails-in-hooks-and-tests-not-prose)
7. [Inbox items before messages](#7-inbox-items-before-messages)
8. [Evidence on PRs](#8-evidence-on-prs)
9. [A flake is a flake only after a passing rerun on the same commit](#9-a-flake-is-a-flake-only-after-a-passing-rerun-on-the-same-commit)
10. [A sandbox branch with promotion, when merges queue up](#10-a-sandbox-branch-with-promotion-when-merges-queue-up)
11. [A weekly health check](#11-a-weekly-health-check)
12. [If your project has no pipeline yet](#12-if-your-project-has-no-pipeline-yet)

---

## 1. Touches: safe parallel slots

**Practice.** Every story lists, under Scope, the files, modules or areas it will change (`Touches:`). The lead runs two stories at once only when their Touches don't overlap. The backlog tool refuses to mark a story ready without Touches.

**Why.** Parallel workers are the orchestra's main speed-up, and their main cost is merge conflicts. A conflict found at merge time costs a rebase, a rerun of the suite and often a second look from the lead, and when two workers keep editing the same file, the conflicts repeat on every round. Touches move that discovery to planning time, when it is free: the lead sees the overlap before launching and serializes the two stories instead.

**The incident** *(illustrative)*. Early on, stories had a Goal and a Done-when but no Touches. On a busy day the lead launched four workers on four stories that looked unrelated: a new report, a config cleanup, a logging fix and a retry change. Three of them edited the same central settings module. The first merged; the other two hit conflicts, rebased, reran their suites, and then conflicted with each other. Most of the afternoon's capacity went to rebasing. The next day every story got a Touches line, and `ready` started refusing stories without one.

**How to apply.**
- Touches name things a reviewer can check: paths (`src/billing/`), modules, config files, schemas, shared docs. "The backend" is too coarse to be useful.
- A shared file every story tends to touch (a registry, a central config, a changelog) is its own hazard: give it a fragment pattern (one file per change) or a single owner.
- When a worker finds it needs to touch something outside its Touches, it says so in its report before it goes ahead, and the lead checks for overlap with running slots.

## 2. The attempt log, the stuck rule and second opinions

**Practice.** Every time a worker ends a try at a story without meeting its Done-when, it posts an attempt log comment: what it tried, what happened, whether the Done-when got **closer**, **no closer**, or was **met**, and what to try next. A follow-up story carries the attempt count of the story it continues. **Two "no closer" in a row, or a worker saying it is stuck, flags the goal as stuck.** A stuck goal gets a troubleshooter: a fresh agent that reads the story, the attempt log and the evidence, and posts one Diagnosis with one verdict. If the troubleshooter can't settle it, escalation gets one deeper look, then one more try, and then the goal is parked with a question for the owner.

**Why.** An agent that fails will always find a plausible next step. Each step is reasonable on its own, so nothing in a normal loop notices that the goal isn't moving. The attempt log makes progress measurable against the Done-when instead of against effort, and the stuck rule turns "no closer, twice" into an action. The second opinion works because the troubleshooter has none of the context that made the earlier tries look promising.

**The incident.** One goal (getting an end-to-end check to pass) went through eight follow-up stories in about forty hours, with no stuck flag raised anywhere. Each worker found a real problem, fixed it, and wrote "next: fix X" in its report; the lead opened the next story. Every report sounded like progress. Nobody compared the reports with each other, and the end-to-end check itself never got measurably closer to passing. When the owner read the chain, it was plain that the loop had no point at which anyone was asked to stop and take a fresh look. The attempt log format, the closer/no-closer field, the attempt count carried across follow-ups and the troubleshooter role all came out of that review.

**How to apply.**
- The format is in WORK.md, "When a story is stuck". Keep it short: four lines and a Next.
- "Closer" means a Done-when item that failed now passes, or the failure moved measurably further along. A different error at the same point is "no closer".
- Count across follow-ups. Splitting a goal into new stories must not reset the count.
- The troubleshooter's verdicts: **next try** (with exactly what to try), **story wrong** (rewrite the story), **the owner's call** (a decision only the owner can make), **escalate**. It never builds.
- Park rather than grind. A parked goal with a clear question costs the owner two minutes; an unparked one costs a worker slot every day.

## 3. Difficulty-based model routing

**Practice.** Every story says `Difficulty: routine` or `Difficulty: hard`, and the lead launches its worker on the model and effort the routing table in WORK.md gives that class. A story with no Difficulty runs as routine. Which work counts as hard is defined in `docs/story-difficulty.md`, with dated entries.

**Why.** The strongest model on high effort is slow and uses plan capacity fast; the mid-tier model is fast and right most of the time. Routing by story lets routine work run cheap and puts the expensive model where it pays. Writing the class into the story means the decision is made once, by whoever writes the story with the most context, and the lead doesn't guess at launch.

**The incident.** For weeks every worker ran on the mid-tier model. Most stories went fine. One class of work didn't: its stories failed the same way again and again, each time with a confident report. Moving that class to the strongest model at high effort got it moving again. The owner made it a directive ("this kind of work is hard, always") and the difficulty file was born, so the rule outlived the session where it was made.

**How to apply.**
- Start with routine as the default and a short list of hard classes. Add a class to the difficulty file when you see a repeat failure pattern, not on a hunch.
- A stuck goal's next try is a good moment to upgrade: the troubleshooter can say "next try on hard".
- Codex has the same table in its own models and efforts. Keep both harnesses' rows in WORK.md.

## 4. A directives digest plus an append-only log

**Practice.** The owner's standing instructions live in two places. `directives-log.md` (orchestra folder) records each one as said: the date, the exact quote, why, and what it decides or supersedes. It is append-only. `directives.md` (orchestra folder) and `DIRECTIVES.md` (repo) are digests: the current rules by topic, rewritten whenever a directive changes them. Agents read the digest before work; anyone resolving a dispute reads the log.

**Why.** A rule the owner said in chat lives in that session's context and dies with it. A digest alone drifts: rules get paraphrased, merged, softened, and after a few rewrites nobody can tell what was actually said or why. The log keeps the owner's words and reasons; the digest keeps the current state small enough to read every time. Superseding is explicit, so an older line in some doc can't quietly win.

**The incident** *(illustrative)*. The owner told one session not to start a certain paid resource without asking. Two days later another session, with no record of that conversation, started one for a test. Separately, a doc said one thing about the test-account policy and a later chat said the opposite, and two sessions acted on different versions the same afternoon. After that, every directive was logged verbatim with its date, and the repo got a DIRECTIVES.md that overrides older text in other docs.

**How to apply.**
- Templates: `templates/orchestra/directives.md.template`, `directives-log.md.template`, `templates/repo/DIRECTIVES.md.template`.
- The orchestrator records directives: it appends the log entry and updates the digest. The planner then carries every lasting rule into the repo (DIRECTIVES.md, AGENTS.md or a doc they link) through a docs PR, because only orchestra sessions read the orchestra folder.
- Quote the owner exactly in the log. Paraphrase only in the digest.
- The digest's "Last updated" line names the log entry it reflects.

## 5. AGENTS.md as the single cross-harness source

**Practice.** All repo context and rules live in `AGENTS.md`. `CLAUDE.md` is one line, `@AGENTS.md`, plus only the notes that need Claude Code features. A test enforces it: CLAUDE.md starts with the import, AGENTS.md has the key sections, and CLAUDE.md repeats none of AGENTS.md's lines.

**Why.** Claude Code reads CLAUDE.md; Codex reads AGENTS.md. A rule written in one is invisible to the other harness. Two copies drift. One source plus an import means both harnesses see the same rules, and the test catches the moment someone writes a rule into the wrong file.

**The incident.** The repo's rules had grown up in CLAUDE.md. When Codex sessions started working in the same repo, they read AGENTS.md and never saw those rules, so they followed a different workflow from the Claude sessions beside them. Nothing was wrong with the Codex sessions: the rules just weren't in the file they read. The repo moved everything into AGENTS.md the same day and added the sync test (`reference/test_agents_md_sync.py`).

**How to apply.**
- Put a rule in CLAUDE.md only if it names a Claude Code feature (the Agent tool, `.claude/` settings, a Claude-only hook). Keep a list of those items and their Codex equivalents in your orchestra guide.
- Edit the test's KEY_HEADINGS to the sections every harness must see.

## 6. Guardrails in hooks and tests, not prose

**Practice.** When a rule can be checked by a machine, check it with a hook or a test, not just a sentence in a doc. The doc still says the rule and why; the hook or test makes it hold.

**Why.** Agents read docs, mostly. A rule in prose holds until a session misses it, skims it, or follows a tool's default. A check that runs on every commit or every suite holds every time, and the failure message teaches the rule at the moment it matters.

**The incidents.**
- *BOMs.* AGENTS.md said "write files as UTF-8 without a BOM". Several PRs still landed with BOMs, because PowerShell 5.1's default writers add one and a session in a hurry used them. A pre-commit hook now strips BOMs from staged text files, and a test fails if any tracked file starts with one (`reference/hooks/`, `reference/test_repo_hygiene.py`).
- *Console windows.* The rule "start processes hidden" was written down. Then code paths that started child processes without the no-window flag ran from windowless parents, and console windows kept flashing up on the owner's machine, stealing focus from whatever he was doing. The fix was a single wrapper module through which code starts processes, and a test that fails on any bare `subprocess` call outside it. The windows never came back.

**How to apply.**
- Every time a written rule is broken twice, ask: can a hook or a test check this? If yes, write it, and link the rule's doc line to it.
- Pre-commit hooks must be enabled once per clone (`git config core.hooksPath <dir>`); the test is the backstop for a clone where they aren't.
- Put the reason in the failure message. "Use the wrapper, not bare subprocess: a child started without CREATE_NO_WINDOW opens a console" teaches; "forbidden call" doesn't.

## 7. Inbox items before messages

**Practice.** Work for a session goes into a file-backed inbox first (an L-, P-, X- or E- item, with an id), and only then does the sender send a short message pointing at it. The receiver works from the item, not from the message. A message that fails to deliver loses nothing.

**Why.** Session-to-session messages can be dropped, rate-limited or arrive while the receiver is busy, and their content lives only in the receiver's context. An inbox item is durable, has an id that later reports can cite, and can be re-read after the receiver clears its context.

**The incident.** A lead hit the message send limit in the middle of a busy evening. The orchestrator kept sending it new work; most of the messages never arrived, and the ones that did referred to earlier ones that hadn't. The lead stalled, waiting for clarifications that had already been sent. The next day the inbox helper existed: the orchestrator writes the item, then sends "L-123 in your inbox", and a lead that missed a message finds the item on its next read.

**How to apply.**
- Use the inbox helper the orchestrator skill ships. Briefs and protocol are in `claude/skills/orchestrator/references/`.
- Keep messages to a pointer and one line of context. The item holds the full brief.
- Cite the item id in reports, parked questions and handoffs, so anyone can trace a decision back.

## 8. Evidence on PRs

**Practice.** Before a PR merges, it carries evidence a reviewer can check without rerunning anything: the commit that was tested, the base it was tested against, and the result (pass counts, the CI run link, a screenshot for a UI change). A worker's DONE report links the evidence; the lead accepts the work by reading it, not by trusting the report.

**Why.** "Tests pass" in a worker's report is a claim. A link to the run on the exact commit is a fact. Workers sometimes test a stale commit, run a subset, or misread output; evidence on the PR makes each of those visible. It also lets a later reader see what was known at merge time when a regression turns up.

**The incident** *(illustrative)*. Two PRs merged on the same morning, each with a report saying the suite was green. Main went red. Both suites had been green, but each was run before the other PR merged, and neither had been rerun on a base that included the other. Since then, the evidence comment names the tested commit and the base commit it included, and the merge rule says when a green result still counts after the base moves.

**How to apply.**
- Your pipeline decides what evidence counts (a required CI check, a posted comment, a deploy preview). AGENTS.md "Merge and deploy" says where it appears and how an agent reads it.
- If your CI already gates merges on green checks, the evidence is the check, and the worker's job is to link it.
- If nothing posts evidence today, see the spec in section 12.

## 9. A flake is a flake only after a passing rerun on the same commit

**Practice.** A failing test counts as flaky only when a rerun of the full suite on the **same commit** passes. Then it is filed as a flake story, with both run links. A failure that hasn't been rerun is a failure.

**Why.** "Probably flaky" is the most convenient thing an agent can say about a red test, and it is often wrong. Rerunning on the same commit separates the two cases cleanly: if the code didn't change and the result did, it's the test or the environment; if the rerun is red too, it's the code. Filing every real flake keeps the list visible, so a test that flakes weekly gets fixed instead of retried forever.

**The incident** *(illustrative)*. A worker called a failure a flake, reran on its next commit (which included a fix for something else), got green, and merged. The failure was real and was masked by an unrelated change in the second commit; it came back on main the next day. The rule became "same commit", and flake stories became mandatory.

**How to apply.**
- Write the rule into WORK.md (the template has it) and point your CI's retry policy at it if it has one.
- A red rerun is red: fix it. Don't switch to another runner or environment to get a green result.

## 10. A sandbox branch with promotion, when merges queue up

**Practice (only if your team controls its branching).** When many agents merge into one branch, let them merge into a sandbox branch (often `main`) after their own green suite, and advance a protected branch (say `prod`) only from a commit that passed a full run on the combined code. Promotion runs on a schedule and can be triggered on demand; a red promotion files a blocker story that takes the next worker slot.

**Why.** With one shared branch that must always be green, every merge has to serialize behind a lock that tests the combined code first. With several agents producing PRs all day, the lock becomes the bottleneck. A sandbox branch lets merges flow, and the promotion step still guarantees that what reaches production passed on the combined code.

**The incident.** The project started with a merge lock: a PR took the lock, merged the latest main into itself, ran the full suite, and merged. On one day three PRs never merged at all, because each time one finished its suite, another had merged first and its result no longer counted. On the next day seven PRs sat in the lock queue at once, with workers idle and waiting. The lock was dropped, main became the sandbox, and a nightly promotion to a protected branch took over the guarantee.

**How to apply.**
- **If your company already has a release process, it wins.** Describe it in AGENTS.md "Merge and deploy" and don't build this. The adopter skill describes what you have; it never proposes replacing it.
- If you do build it, see the nightly promotion and hotfix spec in section 12.

## 11. A weekly health check

**Practice.** Once a week, an escalation session reviews the project: the roadmap against what actually shipped, stories parked or stuck, recurring flakes, expiring credentials, whether the directives digest still matches the log, and whether the backlog's next stories still serve the current goal. It posts one short report with findings and proposed stories. A cron reminder starts it.

**Why.** Day-to-day orchestration optimizes the next story, and slow drift goes unseen: a parked question nobody answered, a credential expiring next week, a phase of the roadmap that quietly stopped mattering. A fixed weekly look catches drift while it's cheap.

**The incident** *(illustrative)*. An API credential used by the nightly job expired over a weekend. Nightly runs failed for two days, filing blocker stories that workers tried to fix by changing code, until someone noticed the real cause. The credential's expiry date had been visible in its settings page the whole time. The health check now starts with the expiring-credentials table in `health-checks.md`, and anything expiring within two weeks goes to the owner's queue.

**How to apply.**
- Templates: `templates/orchestra/health-checks.md.template` and `crons.md.template`.
- Record credentials by what they are and when they expire, never their values.
- Keep the report short: what changed, what's at risk, what to do. Proposed stories go through the normal backlog.

---

## 12. If your project has no pipeline yet

**Skip this section if your team has a merge, CI and release process.** Describe that process in AGENTS.md "Merge and deploy" and stop here. These are specs, not code, for a project starting from nothing. Build only the parts you need.

### 12.1 Merge evidence and when a green result still counts

- **Evidence.** Before merging, a PR carries one comment with: the tested commit SHA, the base-branch commit it included, the command or job that ran, and the pass/fail/skip counts. A tool posts it, not a person.
- **Validity.** A green result counts for the PR as long as the PR's own code hasn't changed since the tested commit. Merging newer base commits into the PR keeps the result valid **if** the merge had no conflicts, because promotion (12.2) tests the combined code. A new code commit on the PR needs a new run. Changes only to docs that no test reads need none.
- **A check command** reports one of: `counts` (merge), `docs-only` (merge after the hygiene tests), `needs-suite` (run the suite), `conflict` (sync and rerun).
- **Flakes** follow practice 9.

### 12.2 Nightly promotion and hotfix

- **Branches.** `main` is the sandbox; `prod` (protected) is what deploys. Nobody pushes to `prod` by hand.
- **Promotion.** On a schedule (say once a night) and on demand, a job tests the tip of `main` in a clean checkout. Green: fast-forward `prod` to that SHA and tag it with the date. Red: open or update exactly one `promotion-blocker` story listing the failing tests and run link; it takes the next free worker slot.
- **Merging while red.** A PR may merge to `main` during a red promotion only if every test that failed is already listed on the open blocker. Otherwise main stays frozen to new code until the blocker is fixed.
- **Hotfix.** Branch `hotfix/<name>` from `prod`, fix, run the full suite on it, and promote that SHA directly. Then merge the hotfix into `main` with a merge commit (not a squash), so the promoted SHA is in `main`'s history and the next promotion stays a fast-forward.

### 12.3 Changelog fragments with a bot stamp

- Each behaviour-changing PR adds `changelog.d/<branch>.md`: first line `minor` or `patch`, then the entry. PRs never edit the version or CHANGELOG.md; the merge tool refuses a hand edit.
- After a merge, a CI job stamps pending fragments: one version per merged PR, oldest first, the entry under it with the merge date, fragments deleted, one bot commit `Stamp <version> (#<pr>)`. A rejected push retries on the new main.
- Major versions are made by hand by the owner.
- Reference implementation: `reference/changelog/`.

### 12.4 A cost gate with dated caps and an append-only ledger

For any action that spends money (cloud runners, paid APIs, test environments):

- **Caps** live in one file, each with a kind (e.g. `ci`, `experiments`), a period (day, month), an amount, the date it was set and the directive that set it. Example: `ci: <EXAMPLE: 25 per month>, set 2027-02-01 by directive 2027-02-01 "cap CI spend"`. A change adds a new dated line; the old one stays.
- **Gate.** Every spending command estimates its cost first and asks the gate. The gate sums the ledger for that kind and period, adds the estimate, and refuses if the total would pass the cap. The refusal says the cap, the spend so far and the estimate. A refused run falls back to a free path if one exists (e.g. local tests), never to a different paid path.
- **Ledger.** Append-only JSON lines: time, kind, estimate, actual (filled in when known), what ran, who started it, the story. Never rewrite past lines; corrections are new lines.
- **Cleanup.** Anything that bills by the hour stops itself when done and is checked for leftovers after every run.
