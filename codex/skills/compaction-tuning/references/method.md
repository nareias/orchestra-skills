# Usage evidence and replay assumptions

## Inputs and commands

The helper requires Python 3.10 or later and the standard library. Claude Code logs normally live under `~/.claude/projects/`. Desktop bridge IDs can differ from transcript filenames. Match titles and local role metadata before selecting files. Skill use does not authorize messaging live sessions or changing settings.

```text
python scripts/compaction_usage.py inventory --root <log-root> --since 2026-11-01
python scripts/compaction_usage.py analyze --files <session.jsonl> <another.jsonl> --model <exact-model-id> --settings 175000 200000 250000 300000 --reserve 33000 --baseline-setting 200000 --rates <rates.json> --summary-tokens 4000 --output <private-report.json>
```

Dates in inventory filter files by their latest logged request time. Analysis uses the whole selected sessions, preserving compaction cycles. For a bounded period, select sessions within the period or prepare normalized traces that include the starting context. Label partial sessions and date coverage explicitly. Use separate invocations for each role/model cohort, retaining the same rates and candidates when combining results. Reports include absolute source paths and stay local unless the user requests sharing them.

The reserve in the example is illustrative. Verify it for the actual installation. Supply at least two candidate windows, including the user's current setting. The pricing file has six required nonnegative rates, in currency units per million tokens, and a source and verification date. Copy rates from current official provider documentation for the exact model and tier.

```json
{
  "input": 4,
  "cache_read": 0.2,
  "cache_write_5m": 5,
  "cache_write_1h": 8,
  "output": 20,
  "compaction_output": 20,
  "source": "Official provider pricing URL for the selected model and tier",
  "verified": "YYYY-MM-DD"
}
```

These numbers demonstrate the schema. Pricing varies by provider, model, tier, and date. The helper takes no default prices. `--summary-tokens` is an explicit assumption for generated summary output. Compare plausible low and high lengths. Summary text length divided by four can provide a rough starting estimate when the logs expose it. Hidden reasoning and helper requests may add cost.

The helper uses fixed token rates. A model with pricing that changes by prompt length needs a calculation that applies the appropriate rate to every observed and simulated request. Adapt the replay for that pricing structure before using it to recommend a threshold.

## Normalized traces for other harnesses

Use `--format normalized` with one session per JSONL file. Emit a request record per model request and a compact record at each completed compaction. Use the request's full prompt occupancy, including cached input. Keep output usage separate from occupancy. Convert timestamps to timezone-aware ISO 8601. Tool executions are not model requests.

```jsonl
{"type":"request","id":"request-1","timestamp":"2026-11-01T10:00:00Z","model":"example-model","input":2,"cache_read":30000,"cache_write_5m":10000,"cache_write_1h":0,"output":400}
{"type":"compact","timestamp":"2026-11-01T10:01:00Z","pre_tokens":167000,"duration_ms":40000}
```

Provide enough real compactions to estimate the retained prefix and rebuild size. When no post-compaction requests exist, provide `--base-tokens`, `--stable-prefix-tokens`, and `--ttl-seconds` from independent evidence. An invented reset size can dominate the conclusion. The Claude adapter excludes unrelated models and synthetic responses. For a model switch, analyze separate contiguous runs or normalize them into separate traces. The helper rejects mixed-model files during model-specific replay to prevent joining growth across model changes.

## Accounting and replay

The helper aggregates streaming records by request ID within each compaction segment, taking the final usage snapshot. It counts malformed JSON records and rejects invalid usage values. Cache write TTL fields are authoritative when present. If write TTL is absent, supply `--ttl-seconds` as an explicit fallback. It counts requests with decreasing timestamps as a limitation.

For each session, reconstruct successive prompt occupancy and mark observed compaction boundaries. Fit a common reset occupancy and stable prefix from the first model request after real compactions. These values are medians across the cohort. Cache misses during normal work do not increase prompt occupancy by the number of rewritten tokens.

Replay maintains the recorded request outputs and changes in occupancy between compactions. It replaces observed resets with candidate resets. At an observed boundary, the change from the last recorded request to `pre_tokens` contributes growth before the next request. The first request after the boundary includes reconstructed ordinary growth from its uncached and newly written tokens only when those can be separated from the rebuild. The helper conservatively uses zero and flags this missing growth. Changing a threshold can change summary size, retained files, tools, and future behavior, which this approximation cannot reconstruct.

At a candidate compaction, charge a warm read of the current prompt plus assumed summary output. Expired cache prefixes incur input/write charges instead. Reset the context to the fitted size and charge its changed suffix at the observed write TTL. Normal request growth adds fresh tokens at the write price, while the retained prefix uses the read price. A sufficiently long idle gap expires the cache and charges the full prompt as a write. Mid-session prefix invalidations are inferred from unusually large writes and re-applied proportionally. This is an estimate of cache behavior.

The helper includes ordinary recorded output costs. The observed cost field covers logged requests only, and may omit separate summarization calls, hidden reasoning, failed calls, and server-side iterations. It reports actual compaction durations independently and estimates saved pauses from a cohort median. Cumulative pause time across concurrent workers does not equal wall-clock completion time.

## Validation and reporting

Inspect the fitted base, prefix, TTL, observed triggers, and growth distribution before accepting results. Replay a candidate near the actual trigger and compare its count and prompt distribution with observed data. Settings that changed mid-session, cache expiry, retained segments, and summary variability can prevent close agreement. Label a poorly calibrated result and avoid precise percentage claims from it.

Include cohort size and completed/unfinished status, both measured and simulated compaction counts, and the percentage of agents affected. Report the actual trigger next to the configured value. Show sensitivity to summary length and reset size. Evaluate cost per completed task when cohorts differ in work performed. Treat partial tasks as censored observations when estimating the chance of finishing without compaction.

For break-even, divide the candidate's extra estimated cost by its avoided compactions. Convert that to representative request costs or output tokens only when those are grounded in the observed workload. A wider window can preserve decisions, and it can also retain stale context. Establish quality and rework effects from task evidence or a future controlled comparison.

Useful official sources include the provider's pricing page, Claude Code's prompt caching and model configuration documentation, and OpenAI's compaction guide. Verify live versions before recommending a setting. Keep the underlying trace and assumptions available locally so another analysis can reproduce the recommendation.

- [Claude Code prompt caching](https://code.claude.com/docs/en/prompt-caching)
- [Claude Code model configuration](https://code.claude.com/docs/en/model-config)
- [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- [OpenAI compaction guide](https://developers.openai.com/api/docs/guides/compaction)
