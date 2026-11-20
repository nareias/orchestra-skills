---
name: compaction-tuning
description: Analyze recent agent session usage and compare compaction thresholds, cache costs, interruptions, and rework break-even points. Use when choosing when different agents or models should compact.
---

# Compaction tuning

Recommend a compaction policy from recent usage of the user's agents. Work across roles and projects. Distinguish measured usage, simulated behavior, and evidence of rework. Explain uncertainty when it affects the choice.

## Establish the comparison

Identify the harness, model, billing method, session lifetime, and requested candidates. Inspect configuration read-only and verify current provider documentation for supported settings, prices, cache lifetimes, context limits, and setting scope. A setting may be shared by model, inherited by subagents, or overridden by an environment variable.

Keep the configured window, reserve, and actual trigger explicit. Derive the reserve from current documentation or configuration and check observed compaction boundaries. Supply it to the replay. Avoid carrying a reserve or price from an earlier analysis into a different model or client version.

Use a representative recent time range. Find sessions through titles, registry entries, and subagent metadata, then group them by role, model, cache lifetime, and completed versus unfinished work. Include every eligible worker in the cohort, including workers that never compacted. Keep parent and child usage separate when calculating denominators. If the user must use one setting per model, compare the combined cost and role tradeoffs for that model.

## Measure recent work

Read [references/method.md](references/method.md) before running a replay. The bundled standard-library Python helper reads Claude Code JSONL logs and a documented normalized format for other harnesses. It emits aggregate metadata and token counts. Keep raw conversation text, tool arguments, account identifiers, and credentials out of reports and committed artifacts.

Discover sessions with `python scripts/compaction_usage.py inventory --root <log-root> --since <ISO-date>`. Select exact files from the inventory, inspect only enough metadata to establish their role, and run `analyze` using the reference examples. State the actual cohort, dates, incomplete sessions, malformed records, and model coverage.

Measure unique model requests, input and output tokens, cache read share, five-minute and one-hour writes, cache gaps, actual compaction count and duration, post-compaction prompt size and writes, and the percentage of sessions that compact. Count streaming responses once. Context occupancy and cumulative usage are different quantities.

## Compare candidates

Use current rates supplied explicitly through a pricing JSON file. Fit post-compaction prompt size and stable prefix from the observed cohort. Estimate summary length with a disclosed method and run sensitivity checks. The helper models recorded context growth, changed cache writes, cache expiry, summarization, and rebuilding the conversation prefix. Compare the existing setting and the requested candidates over the same workload.

Report actual observations separately from replay results. Provide candidate setting, actual trigger, total compactions, percentage of agents that compact, estimated API-equivalent cost, and cumulative pause time. For shared settings, show each role and the weighted combined result. Avoid translating API-equivalent dollars into subscription quota without a documented conversion.

Quantify the extra cost per avoided compaction and the amount of rework that would offset it. Inspect a small sample around real compactions for duplicate reads, repeated actions, lost decisions, or a restarted investigation when the user asks whether compaction causes rework. Repeated reads alone do not establish a causal link. The recorded sequence already contains any existing rework, so replay cannot prove it disappears under a larger window.

Prefer a range or a tie when differences are smaller than model uncertainty. Recommend a setting based on the user's cost, continuity, and latency preferences. If useful, propose a limited comparison on future comparable completed tasks using total usage per completed task and outcome quality. Change configuration only when the user requests it.
