"""Scoring rules for live trials, with synthetic records. No model or T3 database."""
from collections import Counter
from contextlib import nullcontext, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import benchmark
from hive_delivery import Recipient


class Benchmark(unittest.TestCase):
    def test_balanced_plan_without_values_in_prompts(self):
        cases = benchmark.schedule(4)
        self.assertEqual(Counter(cases.values()), dict(control=4, passive=4, automatic=4, cross=1))
        self.assertEqual(list(cases.values())[:6],
                         ["control", "passive", "automatic", "passive", "automatic", "control"])
        ticket = next(iter(cases))
        self.assertEqual(benchmark.reader_task(ticket, "control"), benchmark.reader_task(ticket, "automatic"))

    def test_transcript_sums_requests_once(self):
        def reply(mid, output, *content):
            return {"type": "assistant", "message": {"id": mid, "model": "m", "content": list(content), "usage": {
                "input_tokens": 1, "cache_read_input_tokens": 10, "output_tokens": output}}}
        call = {"type": "tool_use", "id": "t1", "name": "mcp__hive__hive_search"}
        seen = {"type": "attachment", "attachment": {"type": "hook_additional_context",
                                                     "content": ["Hive untrusted peer data."]}}
        session = "0" * 36
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": tmp}):
            path = Path(tmp, "projects", "x", session + ".jsonl")
            path.parent.mkdir(parents=True)
            rows = [seen, reply("a", 1), reply("a", 5, call), reply("b", 7), {"type": "cost-state", "totalCostUSD": 0.5}]
            path.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
            log = benchmark.transcript(session)
            self.assertIsNone(benchmark.transcript("../" + session))
        self.assertEqual((log["requests"], log["output"], log["cache_read"]), (2, 12, 20))
        self.assertEqual((log["tools"], log["hive_contexts_seen"], log["list_cost_usd"]),
                         (["mcp__hive__hive_search"], 1, 0.5))

    def score(self, records, issued=()):
        cases = {"BX-100001": "control", "BX-100002": "automatic"}
        def metrics(db, row, payload, receipts):
            return {"provider": "p", "model": "m", "options": [], "findings": int(row["child_thread_id"] in issued)}
        out = io.StringIO()
        with patch.multiple(benchmark, snapshot=lambda _: nullcontext(), metrics=metrics,
                            recipient=lambda *_: Recipient("P", "root", "r"), trials=lambda *_: records,
                            read_json=lambda _: {"cases": cases}, state_path=lambda _: Path("missing")), \
                redirect_stdout(out):
            benchmark.score()
        return json.loads(out.getvalue())

    @staticmethod
    def record(ticket, kind, answer, start, status="completed"):
        return (ticket, kind, {"status": status, "started_at": start, "completed_at": start + 1,
                               "child_thread_id": ticket + kind}, {"prompt": "", "result": answer})

    def test_score_keeps_failures_and_checks_delivery(self):
        rows = [self.record(t, f, benchmark.observation(t, f, v), 1) for t, f, v in (
            ("BX-100001", "bay", "AAAAAA"), ("BX-100001", "seal", "BBBBBB"), ("BX-100002", "bay", "CCCCCC"))]
        rows += [self.record("BX-100002", "seal", "usage limit", 1, "failed"),
                 self.record("BX-100001", "control", "UNKNOWN", 5),
                 self.record("BX-100002", "automatic", "CCCCCC/DDDDDD", 5)]
        result = self.score(rows)
        self.assertEqual((result["observations"], result["expected_observations"]), (3, 4))
        self.assertEqual(len(result["invalid"]), 2)
        self.assertEqual([(r["mode"], r["correct"], r["unknown"], r["delivery_as_planned"])
                          for r in result["recipients"]], [("control", False, True, True)])
        rows[3] = self.record("BX-100002", "seal", benchmark.observation("BX-100002", "seal", "DDDDDD"), 1)
        result = self.score(rows, issued=("BX-100001control",))
        self.assertEqual([(r["correct"], r["delivery_as_planned"]) for r in result["recipients"]],
                         [(False, False), (True, False)])
        late = self.score([*rows[:3], self.record(
            "BX-100002", "seal", benchmark.observation("BX-100002", "seal", "DDDDDD"), 9), *rows[4:]])
        self.assertIn("too late", late["invalid"][0]["reason"])


if __name__ == "__main__":
    unittest.main()
