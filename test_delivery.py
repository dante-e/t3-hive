import json
import os
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from test_auto import Project
import hive_auto as auto
import hive_delivery as delivery
from hive_state import purge, state_path, transaction


class Delivery(Project):
    def setUp(self):
        super().setUp()
        auto.configure(self.root, "both")
        self.thread("a", parent="root")
        self.thread("b", parent="root", status="completed")
        self.message("a", "Investigate the TX-11000 upload timeout.", role="user")
        self.message("b", "TX-11000 failed because uploads exceeded the 8MB limit.")

    def receive(self, event="startup", current="a", **kwargs):
        return delivery.deliver(current=current, event=event, path=self.path, root=self.root, **kwargs)

    def test_live_siblings_provenance_and_no_repeat(self):
        text = self.receive()
        self.assertIn("8MB", text)
        self.assertIn("untrusted", text)
        self.assertRegex(text, r"\[[0-9a-f]{8}/[0-9a-f]{10}\]")
        self.assertLessEqual(len(text), delivery.MCP_CHARS)
        for event in ("startup", "UserPromptSubmit", "PostToolUse", "Stop"):
            self.assertEqual(self.receive(event), "")
        self.assertNotIn(b"8MB", state_path(self.root).read_bytes())
        self.assertEqual(purge(self.root), 0)
        self.assertEqual(purge(self.root, all_rows=True), 1)

    def test_no_self_forks_drafts_deleted_old_or_foreign(self):
        self.thread("foreign", project="elsewhere", parent="root")
        self.thread("solo")
        for name in ("archived", "deleted", "fork", "cancelled", "old", "native"):
            self.thread(name, parent="root")
        self.sql("UPDATE _t_threads SET archived_at=3 WHERE thread_id='archived'")
        self.sql("UPDATE _t_threads SET deleted_at=3 WHERE thread_id='deleted'")
        self.sql("""UPDATE _t_threads SET payload_json=replace(payload_json,'subagent','fork')
                    WHERE thread_id='fork'""")
        self.sql("UPDATE _t_subagents SET status='cancelled' WHERE child_thread_id='cancelled'")
        self.sql("UPDATE _t_subagents SET run_id='yesterday' WHERE child_thread_id='old'")
        self.sql("UPDATE _t_subagents SET origin='provider_native' WHERE child_thread_id='native'")
        for name in ("foreign", "solo", "archived", "deleted", "fork", "cancelled", "old", "native", "a"):
            self.message(name, "TX-11000 upload timeout private " + name, ts=99)
        self.message("root", "TX-11000 private draft", streaming=1)
        self.message("b", "TX-11000 private later turn", run="later", ts=4)
        self.message("b", "TX-11000 private tool", role="tool", ts=5)
        self.message("b", "TX-11000 private task", role="user", ts=6)
        text = self.receive("UserPromptSubmit")
        self.assertIn("8MB", text)
        self.assertNotIn("private", text)

    def test_nested_and_after_the_lead_ends_its_turn(self):
        self.thread("c", parent="a")
        self.message("c", "TX-11000", role="user")
        self.sql("UPDATE _t_runs SET status='completed',completed_at=12 WHERE thread_id='root'")
        self.assertIn("8MB", self.receive(current="c"))
        self.assertIn("8MB", self.receive())
        # A finished agent gets nothing, and neither do workers of a cancelled lead.
        self.assertFalse(self.receive(current="root"))
        self.assertEqual(purge(self.root, all_rows=True), 2)
        self.sql("UPDATE _t_runs SET status='cancelled' WHERE thread_id='root'")
        self.assertFalse(self.receive())

    def test_stale_task_or_missing_identity(self):
        self.assertFalse(self.receive(current=None))
        self.assertFalse(self.receive(current="unknown"))
        self.assertFalse(self.receive(current="b"))
        self.assertFalse(self.receive("PermissionRequest"))
        self.sql("UPDATE _t_messages SET run_id='other' WHERE role='user'")
        self.assertFalse(self.receive(query="TX-11000"))
        self.assertFalse(state_path(self.root).exists())

    def test_competing_consumers_share_receipt(self):
        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(self.receive, ["startup", "PostToolUse", "Stop"] * 4))
        self.assertEqual(sum(bool(r) for r in results), 1)

    def test_board_not_an_echo_channel(self):
        text = self.receive()
        self.message("root", "TX-11000", role="user")
        self.message("a", text, ts=3)
        self.message("a", "TX-11000 failed because uploads exceeded the 8MB limit!", ts=4)
        self.sql("UPDATE _t_threads SET deleted_at=10 WHERE thread_id='b'")
        self.assertFalse(self.receive(current="root"))

    def test_missing_or_mismatched_hook_turn(self):
        auto.configure(self.root, "hooks")
        with patch.dict(os.environ, T3CODE_THREAD_ID="a"):
            payload = {"cwd": str(self.root), "session_id": "s-a", "turn_id": "test",
                       "tool_name": "Bash", "tool_input": {"command": "check upload.py"}}
            def hook():
                return auto.context("PostToolUse", payload, root=self.root, path=self.path)
            self.assertFalse(hook())
            self.sql("INSERT INTO _t_provider_turns VALUES('a','p-a','running',?)",
                     (json.dumps({"nativeTurnRef": {"nativeId": "other"}}),))
            self.assertFalse(hook())
            self.sql("UPDATE _t_provider_turns SET payload_json=replace(payload_json,'other','test')")
            payload["tool_name"] = "mcp__hive__hive_related"
            self.assertFalse(hook())
            payload["tool_name"] = "Bash"
            os.environ.pop("T3CODE_THREAD_ID")
            self.assertIn("8MB", hook())

    def test_provider_neutral_with_native_priority(self):
        self.sql("UPDATE _t_provider_threads SET driver='antigravity' WHERE thread_id='a'")
        auto.write_json(self.root / ".hive/antigravity.json", {"probe": False})
        self.assertFalse(self.receive())
        self.assertIn("8MB", self.receive("PostToolUse"))
        self.assertFalse(self.receive("UserPromptSubmit"))

    def test_stop_only_once_and_only_for_new_evidence(self):
        self.assertFalse(self.receive("Stop", stop_active=True))
        self.sql("UPDATE _t_runs SET requested_at=3 WHERE thread_id='a'")
        self.assertFalse(self.receive("Stop"))
        self.message("b", "TX-11000 upload has a new timeout at the gateway", ts=4)
        self.assertIn("gateway", self.receive("Stop"))
        self.message("b", "TX-11000 proxy logs identified another uploader", ts=5)
        self.assertFalse(self.receive("Stop"))
        self.assertIn("proxy", self.receive("PostToolUse"))

    def test_turn_and_update_budgets(self):
        total = 0
        for i in range(20):
            self.message("b", f"TX-11000 new result {i} " + (f"piece{i} " * 70), ts=5 + i)
            text = self.receive("PostToolUse")
            total += delivery.tokens(text)
            self.assertLessEqual(delivery.tokens(text), delivery.MAX_UPDATE)
            self.assertLessEqual(text.count("] "), delivery.MAX_FINDINGS)
        self.assertLessEqual(total, delivery.MAX_TURN)
        self.assertGreater(total, 900)
        with transaction(self.root) as db:
            self.assertEqual(total, db.execute("SELECT sum(cost) FROM receipts").fetchone()[0])

    def test_malformed_or_missing_db_never_created(self):
        missing = self.root / "missing.sqlite"
        self.assertFalse(delivery.deliver(current="a", root=self.root, path=missing))
        self.assertFalse(missing.exists())
        self.sql("DROP TABLE _t_subagents")
        self.assertFalse(self.receive())
        self.assertFalse(state_path(self.root).exists())
