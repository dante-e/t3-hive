"""Isolated T3 v2 projections for automatic delivery. Never edit a real T3 DB."""
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import hive_auto as auto
from hive import PREFIX
from hive_delivery import recipient, snapshot


class Project(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root / "state.sqlite"
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE projection_projects(project_id, workspace_root, deleted_at, archived_at);
            CREATE TABLE _t_threads(thread_id, project_id, active_provider_thread_id,
                deleted_at, archived_at, payload_json);
            CREATE TABLE _t_runs(thread_id, run_id, status, completed_at, requested_at,
                ordinal, provider, payload_json);
            CREATE TABLE _t_provider_threads(thread_id, provider_thread_id, driver, status, payload_json);
            CREATE TABLE _t_provider_turns(thread_id, provider_thread_id, status, payload_json);
            CREATE TABLE _t_subagents(thread_id, child_thread_id, run_id, status, started_at,
                completed_at, origin, subagent_id);
            CREATE TABLE _t_messages(thread_id, run_id, message_id, role, streaming, created_at,
                updated_at, payload_json);
        """.replace("_t_", PREFIX))
        self.db.execute("INSERT INTO projection_projects VALUES ('P',?,NULL,NULL)", (str(self.root),))
        self.thread("root")
        environ = patch.dict(os.environ, {"T3CODE_THREAD_ID": "root", "HIVE_DISABLED": "0"})
        environ.start()
        self.addCleanup(environ.stop)

    def sql(self, stmt, args=()):
        return self.db.execute(stmt.replace("_t_", PREFIX), args)

    def thread(self, name, *, project="P", driver="codex", parent=None, status="running"):
        lineage = {"parentThreadId": parent, "relationshipToParent": "subagent" if parent else None}
        self.sql("INSERT INTO _t_threads VALUES(?,?,?,NULL,NULL,?)",
                 (name, project, "p-" + name, json.dumps({"lineage": lineage})))
        self.sql("INSERT INTO _t_runs VALUES(?,?,?,?,?,1,?,?)",
                 (name, "r-" + name, status, 10 if status == "completed" else None, 1, driver,
                  json.dumps({"userMessageId": "task-" + name})))
        self.sql("INSERT INTO _t_provider_threads VALUES(?,?,?,'active',?)",
                 (name, "p-" + name, driver, json.dumps({"nativeThreadRef": {"nativeId": "s-" + name}})))
        if parent:
            self.sql("INSERT INTO _t_subagents VALUES(?,?,?,?,1,?,'app_owned',?)",
                     (parent, name, "r-" + parent, status, 10 if status == "completed" else None, "d-" + name))

    def message(self, name, text, *, role="assistant", ts=2, run=None, streaming=0, mid=None):
        mid = mid or (f"task-{name}" if role == "user" else f"msg-{name}-{ts}")
        self.sql("INSERT INTO _t_messages VALUES (?,?,?,?,?,?,?,?)",
                 (name, run or "r-" + name, mid, role, streaming, ts, ts, json.dumps(dict(text=text))))

    def payload(self, **extra):
        return dict(cwd=str(self.root), session_id="s-root", turn_id="turn1", **extra)


class Installation(Project):
    def test_default_off_and_probe(self):
        self.assertEqual(auto.context("startup", {}, root=self.root, path=self.path), "")
        auto.configure(self.root, "mcp", probe=True)
        marker = auto.context("startup", {}, root=self.root, path=self.path)
        self.assertRegex(marker, r"^Hive diagnostic marker HIVE-[a-f0-9]{20}$")
        record = auto.read_json(self.root / ".hive/probe-startup.json")
        self.assertIn(record["marker"], marker)
        self.assertIn("recipient", record)
        self.assertNotIn("root", json.dumps(record))
        self.assertFalse((self.root / ".codex").exists())
        auto.configure(self.root)
        self.assertEqual(auto.context("startup", {}, root=self.root, path=self.path), "")

    def test_hook_setup_and_removal(self):
        path = self.root / ".codex/hooks.json"
        data = {"description": "mine", "hooks": {"Stop": [{"hooks": [{"command": "mine"}]}],
                                                "PostToolUse": []}}
        auto.write_json(path, data)
        for _ in range(2):
            auto.configure(self.root, "both", probe=True)
            self.assertEqual(len(auto.read_json(path)["hooks"]["Stop"]), 2)
        auto.configure(self.root, "hooks", stop=False)
        self.assertEqual(auto.read_json(path)["hooks"]["Stop"], data["hooks"]["Stop"])
        auto.configure(self.root)
        self.assertEqual(auto.read_json(path), data)
        self.assertFalse((self.root / ".codex/config.toml").exists())

    def test_changed_file_preserved(self):
        path = self.root / ".codex/hooks.json"
        auto.configure(self.root, "hooks", probe=True)
        data = auto.read_json(path)
        data["hooks"]["Stop"][0]["hooks"][0]["command"] = "changed"
        auto.write_json(path, data)
        with self.assertRaises(ValueError):
            auto.configure(self.root)
        self.assertEqual(auto.read_json(path), data)
        self.assertEqual(auto.context("Stop", self.payload(), root=self.root, path=self.path), "")

    def test_bad_json_and_external_paths(self):
        path = self.root / ".codex/hooks.json"
        path.parent.mkdir()
        path.write_text("{")
        with self.assertRaises(ValueError):
            auto.configure(self.root, "both")
        self.assertEqual(path.read_text(), "{")
        with self.assertRaises(ValueError):
            auto.local(self.root, "dir/../elsewhere")

    def test_hook_probe_is_diagnostic_only(self):
        auto.configure(self.root, "hooks", probe=True)
        def run(event, **extra):
            return auto.context(event, self.payload(**extra), root=self.root, path=self.path)
        result = run("UserPromptSubmit", prompt="DO-NOT-LOG")
        self.assertRegex(result, "HIVE-")
        self.assertNotIn("DO-NOT-LOG", (self.root / ".hive/probe-UserPromptSubmit.json").read_text())
        self.assertFalse(run("PostToolUse", agent_id="native-child"))
        self.assertFalse(run("Stop"))
        self.assertFalse(run("startup"))
        with patch.dict(os.environ, HIVE_DISABLED="1"):
            self.assertFalse(run("UserPromptSubmit"))

    def test_hook_wire(self):
        def invoke(event):
            raw = json.dumps(self.payload(hook_event_name=event)).encode()
            with patch("sys.stdin", io.TextIOWrapper(io.BytesIO(raw))), \
                    patch("sys.stdout", new_callable=io.StringIO) as out, \
                    patch.object(auto, "context", return_value="evidence"):
                auto.hook()
                return json.loads(out.getvalue()) if out.getvalue() else None
        for event in ("UserPromptSubmit", "PostToolUse"):
            self.assertEqual(invoke(event), {"hookSpecificOutput": {
                "hookEventName": event, "additionalContext": "evidence"}})
        self.assertEqual(invoke("Stop"), {"decision": "block", "reason": "evidence"})
        self.assertIsNone(invoke("PermissionRequest"))

    def test_fail_open_input(self):
        for raw in (b"{", b'{"hook_event_name":"Stop"}', b"x" * (auto.MAX_INPUT + 1), b"null"):
            with patch("sys.stdin", io.TextIOWrapper(io.BytesIO(raw))), \
                    patch("sys.stdout", new_callable=io.StringIO) as out, \
                    patch.object(auto, "context", side_effect=RuntimeError):
                auto.hook()
                self.assertEqual(out.getvalue(), "")


class Identity(Project):
    def test_native_session_required_only_for_codex_hooks(self):
        self.thread("agent", driver="other")
        with snapshot(self.path) as db:
            self.assertEqual(recipient(db, self.root, session_id="s-root").thread, "root")
            self.assertEqual(recipient(db, self.root, "agent").thread, "agent")
            for tid, session in (("agent", "s-root"), ("root", "unknown"), ("agent", "s-agent"),
                                 (None, None), ("root", "")):
                with self.assertRaises(ValueError):
                    recipient(db, self.root, tid, session)
            with self.assertRaises(ValueError):
                recipient(db, self.root.parent, "root")
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("DELETE FROM projection_projects")

    def test_ambiguous_inactive_or_archived(self):
        self.thread("double")
        self.sql("UPDATE _t_provider_threads SET payload_json=(SELECT payload_json FROM _t_provider_threads LIMIT 1)")
        with snapshot(self.path) as db, self.assertRaises(ValueError):
            recipient(db, self.root, session_id="s-root")
        self.sql("UPDATE _t_runs SET status='completed' WHERE thread_id='double'")
        self.sql("UPDATE _t_threads SET archived_at=10 WHERE thread_id='root'")
        with snapshot(self.path) as db:
            for tid in ("root", "double"):
                with self.assertRaises(ValueError):
                    recipient(db, self.root, tid)
