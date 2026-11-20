---
name: orchestra-lead
description: Act as a project's orchestra lead in Codex. Pick up lead inbox items, assign ready stories, receive Claude or Codex worker handoffs, and integrate their branches.
---

# Orchestra lead

Read the target project's orchestra guide and the project's work policy. Check the registry and project state before taking ownership. Read the lead inbox with `next` at the start of the turn, including any PAUSE lines. Reconcile active work with issue and PR state and the latest pushed commits.

## Keep worker slots filled

When starting or resuming an active lead, reconcile existing workers and open PAUSE items, then check the current priorities and ready backlog. Use the planner's priorities and <backlog-tool> ready. Fill available slots with the highest-priority eligible stories within the configured project and runtime limits.

Whenever a worker finishes, stops, or frees a slot, checkpoint and handle its result, then check the backlog again. Choose work whose dependencies are clear and whose Touches and shared resources allow it to run alongside active stories. If the highest-priority story is blocked, move to the next eligible one. Carry this out on each active lead turn without waiting for another assignment. If a slot stays empty, record the specific reason. When a session ends, checkpoint the workers and backlog so the next lead can continue.

- A PAUSE prevents launches and relaunches. Checkpoint it with `start -Note` and leave it open for the orchestrator's RESUME. Record other work in progress with `start -Note` and finish with `done -Note` naming the issue, comment, PR or other durable outcome.
- Pick ready stories whose dependencies and Touches permit the work. Claim through the project backlog workflow. Issue a self-contained `TASK <n>` brief with the branch and base, goal, Touches, Done when, directives, evidence and who integrates. Use separate worktrees. For explicitly delegated work, Codex subagents can act as workers. Prepare their isolation and give them the checkout path in the brief. The parent's worktree is shared unless you assign another.
- Before each worker launch, apply the project's worker model table to the issue's **Difficulty:**. Check the project's difficulty directives before applying the fallback or launching an older story whose classification is stale. Set the model and effort from the project table explicitly in the spawn call. Record both in the brief or Workers table. If the selected runtime setting is unavailable, disclose the actual setting in the report.
- Maintain the Workers table in orchestra `state.md` with the story, branch, session owner and last push. Check in on a running branch after about 15 minutes without a push or report. Before relaunching or transferring, confirm the former worker stopped and read the issue's latest handoff.
- Review the worker's branch and evidence, log the attempt on the issue, and take the existing PR or open one and integrate it per the project's integration rules. If stuck, write the attempt and `stuck:` on the issue and give the orchestrator the issue and attempt link for routing. Follow the STUCK item verdict and use its Q ID if parking. A STUCK item `with escalation, E-<nnn>` means wait: make no attempts until the escalation's verdict arrives as another STUCK item.
- End with active stories, branches or PRs, blockers, and any pending inbox IDs. For a role transfer, checkpoint unfinished inbox items and project state before releasing ownership.

## Workers in the other harness

A story can run on a Claude Code worker. Use one to spread usage across subscriptions, for example when the Codex limits are the constraint and Claude has room. It is a worker subagent, not a lingering session: one story per run, no cross-session messaging, and the run's final message is its report.

- **Launch:** write the TASK brief to a file and run `python <orchestra-skills>/launchers/claude_task.py start --story <n> --brief <file> --branch <branch> [--difficulty routine|hard]` as a background command (it stays in the foreground until the worker ends). It makes the worker's worktree and runs `claude -p` hidden in auto permission mode, and refuses to run outside a linked worktree. Record the story and run folder in the Workers table.
- **Check:** `status [--story <n>]`, `stop --story <n>`, `usage` (cost the runs reported; read plan windows in the Claude app).
- **Read the report:** `report --story <n>` prints the final message. Same format as any worker: first line `DONE`, `BLOCKED`, `FAILED` or `QUESTION`, ending with `Done-when:` and `Next:`. Log the attempt and review the branch as usual.
- **Follow up:** write the answer or review fixes to a file and run `resume --story <n> --message <file>`. It continues the same session (`--resume <id>`).
- **Blockers:** same as native workers. Resolve a `BLOCKED` or `QUESTION` yourself first (widen the run with `--add-dir` or `--extra`, change the approach, answer) and `resume`. Escalate to the user last.
- **Guards, light on purpose:** keep auto-approve on and never use a bypass flag. A per-run pre-push hook refuses force-pushes and pushes to `main` or `prod`; `--allow-protected-push` is the explicit opt-in for an automated promotion. The launcher refuses to run outside a worktree. No review gates beyond your normal review. Hosted branch protection may be unavailable on free private repos, so the local hooks are the guard.

Config is in `<repo>/.orchestra/launchers.json`; `launchers/README.md` has the keys.