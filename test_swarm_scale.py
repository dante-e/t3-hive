"""Run 'python test_swarm_scale.py' for a synthetic coverage and latency check.

The driver and T3 database are fixtures. Retrieval, formatting, budget checks and
durable receipts run locally. This isn't a model quality or throughput benchmark.
"""
import json
import os
from statistics import median
from time import perf_counter

import hive_auto
import t3_delivery
from test_auto import Project

PROVIDERS = ("codex", "claudeAgent", "antigravity")


class SwarmScale(Project):
    def setUp(self):
        super().setUp()
        hive_auto.configure(self.root, via="mcp")
        for provider in ("claude", "antigravity"):
            t3_delivery.configure(self.root, provider, enable=True)
        self.sql("CREATE INDEX _t_message_order ON _t_messages(thread_id,created_at)")
        self.message("root", "Audit settlement receipts.", role="user")
        self.sql("BEGIN")
        for i in range(50):
            name = f"worker-{i:03d}"
            self.thread(name, driver=PROVIDERS[i % 3], parent="root")
            self.message(name, f"Investigate the source of ticket TX-{11000+i} payment mismatch. "
                               "Report the journal reference.", role="user")
            # Each worker has a different worker's answer. Newer unrelated
            # activity should not crowd out an early exact identifier.
            dest = 11000 + (i + 1) % 50
            self.message(name, f"Ticket TX-{dest} payment mismatch confirmed. "
                               f"Journal reference was QZ{dest}AB.", ts=3)
            for j in range(10):
                self.message(name, f"Release {i} service {j} passed all unit tests. "
                                   "No new warnings in health checks.", ts=4+j)
        self.sql("COMMIT")

    def read(self, i):
        name = f"worker-{i:03d}"
        os.environ["T3CODE_THREAD_ID"] = name
        provider = PROVIDERS[i % 3]
        if provider == "codex":
            return hive_auto.context("startup", {}, path=self.path, root=self.root)
        if provider == "antigravity":
            payload = dict(conversationId="s-" + name, hookEventName="PreInvocation")
        else:
            provider = "claude"
            payload = dict(session_id="s-" + name, hook_event_name="UserPromptSubmit")
        return t3_delivery.handle(provider, dict(cwd=str(self.root), **payload),
                                  path=self.path, root=self.root)

    def check_worker(self, i):
        start = perf_counter()
        answer = json.dumps(self.read(i))
        elapsed = perf_counter() - start
        self.assertIn(f"QZ{11000+i}AB", answer)
        self.assertEqual(1, answer.count("Journal reference"))
        self.assertFalse(self.read(i))
        return elapsed

    def test_early_middle_and_late_recipients(self):
        for i in (0, 25, 47):
            with self.subTest(worker=i):
                self.check_worker(i)


if __name__ == "__main__":
    case = SwarmScale()
    try:
        case.setUp()
        times = [case.check_worker(i) * 1000 for i in range(50)]
        print(f"50/50 exact handoffs, no unrelated references or second deliveries. "
              f"Median {median(times):.1f} ms, max {max(times):.1f} ms (in process).")
    finally:
        case.doCleanups()
