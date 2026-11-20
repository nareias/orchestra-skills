"""Small offline regressions for token accounting and replay invariants."""

import json
from pathlib import Path
import tempfile
import unittest

import compaction_usage as usage


RATES = {"input": 4, "cache_read": 0.2, "cache_write_5m": 5,
         "cache_write_1h": 8, "output": 20, "compaction_output": 20}


def row(key="one", time="2026-11-01T10:00:00Z", **overrides):
    request = {"id": key, "time": time, "model": "test-model", "input": 0,
               "read": 30000, "write_5m": 10000, "write_1h": 0,
               "unknown": 0, "output": 100}
    request.update(overrides)
    return request


def session(*rows):
    return {"segments": [list(rows)], "compactions": []}


class UsageTests(unittest.TestCase):
    def parse(self, records, format_name="normalized"):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "session.jsonl"
            path.write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")
            return usage.read_session(path, format_name)

    def test_streaming_snapshots_count_once(self):
        records = [{"type": "request", "id": "a", "model": "test",
                    "input": 2, "cache_read": 100, "output": n}
                   for n in (10, 20)]
        result = usage.requests(self.parse(records))
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["output"], 20)
        self.assertEqual(usage.occupancy(result[0]), 102)

    def test_native_cache_occupancy_and_unknown_ttl(self):
        record = {"type": "assistant", "requestId": "req",
                  "message": {"model": "test", "usage": {"input_tokens": 2,
                  "cache_read_input_tokens": 100, "cache_creation_input_tokens": 30,
                  "cache_creation": {"ephemeral_1h_input_tokens": 20}, "output_tokens": 5}}}
        result = usage.requests(self.parse([record], "claude"))[0]
        self.assertEqual(usage.occupancy(result), 132)
        self.assertEqual(result["unknown"], 10)

    def test_no_trigger_matches_observed_request_cost(self):
        rows = [row(), row("two", read=40000, write_5m=5000)]
        result = usage.replay([session(*rows)], 100000, 30000, 20000, 1000, RATES, 300, 40)
        measured = sum(usage.request_cost(r, RATES, 300) for r in rows)
        self.assertAlmostEqual(result["estimated_cost"], measured)
        self.assertEqual(result["compactions"], 0)

    def test_expired_prompt_gets_full_write(self):
        rows = [row(), row("two", time="2026-11-01T10:06:00Z", read=40000, write_5m=5000)]
        result = usage.replay([session(*rows)], 100000, 30000, 20000, 1000, RATES, 300, 40)
        expected = usage.request_cost(rows[0], RATES, 300) + (45000 * 5 + 100 * 20) / 1e6
        self.assertAlmostEqual(result["estimated_cost"], expected)

    def test_one_hour_cache_survives_six_minutes(self):
        rows = [row(write_5m=0, write_1h=10000),
                row("two", time="2026-11-01T10:06:00Z", read=40000, write_5m=0, write_1h=5000)]
        result = usage.replay([session(*rows)], 100000, 30000, 20000, 1000, RATES, 3600, 40)
        self.assertAlmostEqual(result["estimated_cost"], sum(usage.request_cost(r, RATES, 3600) for r in rows))

    def test_compaction_rebuild_preserves_system_prefix(self):
        rows = [row(), row("two", read=40000, write_5m=15000)]
        result = usage.replay([session(*rows)], 50000, 30000, 20000, 1000, RATES, 300, 40)
        extra = (55000 * 0.2 + 1000 * 20 + 10000 * 5 + 20000 * 0.2 + 100 * 20) / 1e6
        self.assertAlmostEqual(result["estimated_cost"], usage.request_cost(rows[0], RATES, 300) + extra)
        self.assertEqual(result["compactions"], 1)
        self.assertEqual(result["fraction_with_compaction"], 1)

    def test_replayed_boundary_does_not_charge_observed_rebuild(self):
        data = session(row(), row("two", read=40000, write_5m=10000))
        data["compactions"] = [{"pre": 55000, "duration_ms": 40000}]
        data["segments"].append([row("three", read=20000, write_5m=10000)])
        result = usage.replay([data], 100000, 30000, 20000, 1000, RATES, 300, 40)
        self.assertEqual(result["compactions"], 0)
        self.assertEqual(result["mean_prompt_tokens"], (40000 + 50000 + 55000) / 3)

    def test_all_workers_stay_in_denominator(self):
        data = [session(row(), row("two", read=40000, write_5m=15000)), session(row())]
        result = usage.replay(data, 50000, 30000, 20000, 1000, RATES, 300, 40)
        self.assertEqual(result["fraction_with_compaction"], 0.5)

    def test_bad_counts_rejected(self):
        for value in (-1, True, float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                usage.count(value)

    def test_naive_timestamp_rejected(self):
        with self.assertRaises(ValueError):
            usage.timestamp("2026-11-01T10:00:00")


if __name__ == "__main__":
    unittest.main()
