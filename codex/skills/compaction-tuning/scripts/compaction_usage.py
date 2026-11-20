"""Read local agent logs and estimate compaction tradeoffs without network access."""

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from statistics import median


def timestamp(value):
    if not value:
        return None
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Request timestamps must include a timezone")
    return result


def count(value):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value < 0):
        raise ValueError("Token counts must be nonnegative numbers")
    return value


def read_session(path, format_name="claude", selected_model=None):
    session = {"path": str(path.resolve()), "title": None, "role": None,
               "finished": None, "segments": [{}], "compactions": [],
               "malformed_records": 0, "models": set()}
    meta_path = path.with_suffix(".meta.json")
    if meta_path.exists():
        metadata = json.loads(meta_path.read_text(encoding="utf-8-sig"))
        session["role"] = metadata.get("agentType")
        session["finished"] = metadata.get("finished")
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            try:
                record = json.loads(line)
            except ValueError:
                session["malformed_records"] += 1
                continue
            if record.get("type") == "custom-title":
                session["title"] = record.get("customTitle")
            is_compact = record.get("subtype") == "compact_boundary"
            if format_name == "normalized":
                is_compact = record.get("type") == "compact"
            if is_compact:
                meta = record.get("compactMetadata", record)
                session["compactions"].append({
                    "pre": count(meta.get("preTokens", meta.get("pre_tokens", 0))),
                    "duration_ms": count(meta.get("durationMs", meta.get("duration_ms", 0))),
                })
                session["segments"].append({})
                continue
            message = record.get("message") or {}
            if format_name == "normalized":
                message = record
                if record.get("type") != "request":
                    continue
                usage = record
                key = record.get("id")
                plain = usage.get("input", 0)
                cached = usage.get("cache_read", 0)
                write_5m = usage.get("cache_write_5m", 0)
                write_1h = usage.get("cache_write_1h", 0)
                unknown_write = usage.get("cache_write_unknown", 0)
            else:
                if record.get("type") != "assistant":
                    continue
                usage = message.get("usage") or {}
                key = record.get("requestId") or message.get("id")
                plain = usage.get("input_tokens", 0)
                cached = usage.get("cache_read_input_tokens", 0)
                writes = usage.get("cache_creation_input_tokens", 0) or 0
                ttl = usage.get("cache_creation") or {}
                write_5m = ttl.get("ephemeral_5m_input_tokens", 0) or 0
                write_1h = ttl.get("ephemeral_1h_input_tokens", 0) or 0
                unknown_write = max(0, writes - write_5m - write_1h)
            model = message.get("model")
            if not model or model == "<synthetic>" or not key or not usage:
                continue
            session["models"].add(model)
            if selected_model and model != selected_model:
                continue
            values = [count(v or 0) for v in
                      (plain, cached, write_5m, write_1h, unknown_write)]
            if not sum(values):
                continue
            request = dict(zip(("input", "read", "write_5m", "write_1h", "unknown"), values))
            request.update(id=key, model=model, time=record.get("timestamp"),
                           output=count(usage.get("output", usage.get("output_tokens", 0)) or 0))
            timestamp(request["time"])
            prior = session["segments"][-1].get(key)
            if prior:
                request["output"] = max(request["output"], prior["output"])
                request["time"] = prior["time"]
            session["segments"][-1][key] = request
    session["segments"] = [list(segment.values()) for segment in session["segments"]]
    session["models"] = sorted(session["models"])
    return session


def requests(session):
    return [request for segment in session["segments"] for request in segment]


def occupancy(request):
    return sum(request[name] for name in ("input", "read", "write_5m", "write_1h", "unknown"))


def write_tokens(request):
    return request["write_5m"] + request["write_1h"] + request["unknown"]


def ttl_seconds(request, fallback):
    if request["write_1h"]:
        return 3600
    if request["write_5m"]:
        return 300
    return fallback


def request_cost(request, rates, fallback):
    unknown_rate = rates["cache_write_1h" if fallback == 3600 else "cache_write_5m"]
    return (request["input"] * rates["input"] + request["read"] * rates["cache_read"]
            + request["write_5m"] * rates["cache_write_5m"]
            + request["write_1h"] * rates["cache_write_1h"]
            + request["unknown"] * unknown_rate + request["output"] * rates["output"]) / 1e6


def summary(session):
    rows = requests(session)
    times = [r["time"] for r in rows if r["time"]]
    return {k: session[k] for k in ("path", "title", "role", "finished", "models",
                                    "malformed_records")} | {
        "requests": len(rows), "first": min(times, default=None),
        "last": max(times, default=None), "compactions": len(session["compactions"]),
        "peak_prompt_tokens": max(map(occupancy, rows), default=0),
    }


def observed(sessions, rates, fallback):
    rows = [r for session in sessions for r in requests(session)]
    total = sum(map(occupancy, rows))
    gaps = []
    backwards = 0
    for session in sessions:
        timed = [timestamp(r["time"]) for r in requests(session) if r["time"]]
        gaps.extend((end - start).total_seconds() for start, end in zip(timed, timed[1:]))
    backwards = sum(gap < 0 for gap in gaps)
    compactions = [c for s in sessions for c in s["compactions"]]
    durations = [c["duration_ms"] for c in compactions if c["duration_ms"] > 0]
    return {"sessions": len(sessions), "requests": len(rows),
            "sessions_with_compaction": sum(bool(s["compactions"]) for s in sessions),
            "compactions": len(compactions), "prompt_tokens": total,
            "cache_read_fraction": sum(r["read"] for r in rows) / total if total else 0,
            "write_5m_tokens": sum(r["write_5m"] for r in rows),
            "write_1h_tokens": sum(r["write_1h"] for r in rows),
            "unknown_write_tokens": sum(r["unknown"] for r in rows),
            "gaps_over_5m": sum(g > 300 for g in gaps),
            "gaps_over_1h": sum(g > 3600 for g in gaps),
            "decreasing_timestamps": backwards,
            "compaction_pre_tokens": [c["pre"] for c in compactions],
            "median_compaction_seconds": median(durations) / 1000 if durations else None,
            "logged_request_cost": sum(request_cost(r, rates, fallback) for r in rows)}


def fit(sessions, args):
    after = [segment[0] for s in sessions for segment in s["segments"][1:] if segment]
    base = args.base_tokens
    stable = args.stable_prefix_tokens
    if base is None and after:
        base = median(map(occupancy, after))
    if stable is None and after:
        stable = median(r["read"] for r in after)
    if base is None or stable is None:
        raise ValueError("No reset samples. Supply --base-tokens and --stable-prefix-tokens")
    if stable > base:
        raise ValueError("Stable prefix cannot exceed reset occupancy")
    return base, stable, len(after)


def replay(sessions, trigger, base, stable, summary_tokens, rates, fallback, pause):
    total_cost = 0
    compactions = 0
    affected = 0
    prompt_sum = 0
    request_count = 0
    for session in sessions:
        current = None
        previous_time = None
        previous_ttl = fallback
        pending_growth = 0
        session_compactions = 0
        for index, segment in enumerate(session["segments"]):
            for offset, request in enumerate(segment):
                actual = occupancy(request)
                time = timestamp(request["time"])
                gap = (time - previous_time).total_seconds() if time and previous_time else 0
                ttl = ttl_seconds(request, previous_ttl)
                write_rate = rates["cache_write_1h" if ttl == 3600 else "cache_write_5m"]
                if current is None:
                    current = actual
                    total_cost += request_cost(request, rates, fallback)
                else:
                    growth = actual - occupancy(segment[offset - 1]) if offset else 0
                    current = max(base, current + growth + pending_growth)
                    pending_growth = 0
                    expired = gap > previous_ttl
                    if current >= trigger:
                        read_rate = rates["input"] if expired else rates["cache_read"]
                        total_cost += (current * read_rate + summary_tokens * rates["compaction_output"]) / 1e6
                        current = base
                        # This request installs the newly compacted prefix and new suffix.
                        written = current if expired else current - stable
                        total_cost += (written * write_rate + (current - written) * rates["cache_read"]
                                       + request["output"] * rates["output"]) / 1e6
                        session_compactions += 1
                    else:
                        # Observed reset requests contain a rebuild, which the candidate replaces.
                        written = min(current, max(0, growth)) if not offset else write_tokens(request)
                        if expired:
                            written = current
                        elif offset and written >= actual * 0.65:
                            written = current * written / actual
                        written = min(current, written)
                        plain = min(request["input"], current - written)
                        total_cost += (written * write_rate + plain * rates["input"]
                                       + (current - written - plain) * rates["cache_read"]
                                       + request["output"] * rates["output"]) / 1e6
                prompt_sum += current
                request_count += 1
                previous_time, previous_ttl = time, ttl
            if segment and index < len(session["compactions"]):
                pending_growth += max(0, session["compactions"][index]["pre"] - occupancy(segment[-1]))
        compactions += session_compactions
        affected += bool(session_compactions)
    return {"compactions": compactions, "sessions_with_compaction": affected,
            "fraction_with_compaction": affected / len(sessions), "estimated_cost": total_cost,
            "mean_prompt_tokens": prompt_sum / request_count,
            "cumulative_pause_seconds": compactions * pause if pause is not None else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    inventory = sub.add_parser("inventory")
    inventory.add_argument("--root", type=Path, required=True)
    inventory.add_argument("--since", default="0001-01-01")
    inventory.add_argument("--format", choices=("claude", "normalized"), default="claude")
    analyze = sub.add_parser("analyze")
    analyze.add_argument("--files", nargs="+", type=Path, required=True)
    analyze.add_argument("--format", choices=("claude", "normalized"), default="claude")
    analyze.add_argument("--model", required=True)
    analyze.add_argument("--settings", nargs="+", type=int, required=True)
    analyze.add_argument("--reserve", type=int, required=True)
    analyze.add_argument("--baseline-setting", type=int, required=True)
    analyze.add_argument("--rates", type=Path, required=True)
    analyze.add_argument("--summary-tokens", type=int, required=True)
    analyze.add_argument("--base-tokens", type=int)
    analyze.add_argument("--stable-prefix-tokens", type=int)
    analyze.add_argument("--ttl-seconds", type=int, choices=(300, 3600))
    analyze.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.command == "inventory":
        result = []
        for path in sorted(args.root.rglob("*.jsonl")):
            item = summary(read_session(path, args.format))
            if item["requests"] and item["last"] and item["last"] >= args.since:
                result.append(item)
        print(json.dumps(result, indent=2))
        return
    if len(set(args.settings)) < 2 or args.reserve < 0 or args.summary_tokens < 0:
        parser.error("Supply at least two different settings and nonnegative reserve/summary")
    if args.baseline_setting not in args.settings:
        parser.error("The baseline setting must be included in --settings")
    for value in (args.base_tokens, args.stable_prefix_tokens):
        if value is not None:
            count(value)
    rates = json.loads(args.rates.read_text(encoding="utf-8-sig"))
    for key in ("input", "cache_read", "cache_write_5m", "cache_write_1h", "output", "compaction_output"):
        count(rates[key])
    if not rates.get("source") or not rates.get("verified"):
        parser.error("Rates require source and verified fields")
    paths = list(dict.fromkeys(p.resolve() for p in args.files))
    sessions = [read_session(p, args.format, args.model) for p in paths]
    sessions = [s for s in sessions if requests(s)]
    if not sessions:
        parser.error("No requests match the selected model")
    if any(len(s["models"]) > 1 for s in sessions):
        parser.error("Mixed-model traces require separate contiguous normalized traces")
    rows = [r for s in sessions for r in requests(s)]
    if any(r["unknown"] for r in rows) and args.ttl_seconds is None:
        parser.error("Unknown cache-write TTL requires --ttl-seconds")
    lifetimes = [ttl_seconds(r, None) for r in rows if write_tokens(r)]
    known_lifetimes = Counter(value for value in lifetimes if value)
    fallback = args.ttl_seconds
    if fallback is None and known_lifetimes:
        fallback = known_lifetimes.most_common(1)[0][0]
    if fallback is None:
        parser.error("No observed cache TTL. Supply --ttl-seconds")
    base, stable, samples = fit(sessions, args)
    if any(setting - args.reserve <= base for setting in args.settings):
        parser.error("Every effective trigger must exceed fitted reset occupancy")
    facts = observed(sessions, rates, fallback)
    result = {"model": args.model, "sessions": [summary(s) for s in sessions],
              "observed": facts, "assumptions": {"rates": rates, "reserve": args.reserve,
              "base_tokens": base, "stable_prefix_tokens": stable,
              "baseline_setting": args.baseline_setting,
              "reset_samples": samples, "fallback_ttl_seconds": fallback,
              "summary_tokens": args.summary_tokens}, "candidates": [],
              "limitations": ["Recorded work is held fixed, including any existing rework",
              "Reset size, stable prefix, and summary output are fitted or assumed",
              "Ordinary growth in the first request after observed resets is unavailable",
              "API-equivalent cost does not establish subscription quota usage",
              "Separate unlogged compaction calls and hidden reasoning may be missing"]}
    for setting in sorted(set(args.settings)):
        row = {"setting": setting, "trigger": setting - args.reserve}
        row.update(replay(sessions, row["trigger"], base, stable, args.summary_tokens,
                          rates, fallback, facts["median_compaction_seconds"]))
        row["cost_sensitivity"] = [
            {"base_tokens": test_base, "summary_tokens": test_summary,
             "estimated_cost": replay(sessions, row["trigger"], test_base, stable,
                                      test_summary, rates, fallback, None)["estimated_cost"]}
            for test_base in (max(stable, base * 0.9), base * 1.1)
            for test_summary in (args.summary_tokens * 0.5, args.summary_tokens * 1.5)
            if test_base < row["trigger"]]
        result["candidates"].append(row)
    baseline = next(row for row in result["candidates"] if row["setting"] == args.baseline_setting)
    mean_request_cost = facts["logged_request_cost"] / facts["requests"]
    for row in result["candidates"]:
        extra_cost = row["estimated_cost"] - baseline["estimated_cost"]
        avoided = baseline["compactions"] - row["compactions"]
        row["cost_change_fraction"] = extra_cost / baseline["estimated_cost"] if baseline["estimated_cost"] else None
        row["avoided_compactions"] = avoided
        row["extra_cost_per_avoided_compaction"] = extra_cost / avoided if avoided > 0 else None
        row["rework_requests_to_break_even_per_avoided_compaction"] = (
            max(0, extra_cost) / avoided / mean_request_cost
            if avoided > 0 and mean_request_cost else None)
    text = json.dumps(result, indent=2)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as error:
        raise SystemExit(str(error)) from error
