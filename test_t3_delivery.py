import json
import os
import shutil
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import t3_delivery as adapter
import hive_auto
import hive
from test_auto import Project


class ProjectHooks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="hive with spaces ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.db = self.root / "t3.sqlite"
        p = adapter.PREFIX
        with closing(sqlite3.connect(self.db)) as con, con:
            con.executescript(f"""
              CREATE TABLE projection_projects(project_id, workspace_root, deleted_at, archived_at);
              CREATE TABLE {p}threads(thread_id,project_id,active_provider_thread_id,deleted_at,archived_at);
              CREATE TABLE {p}runs(thread_id,run_id,status,completed_at);
              CREATE TABLE {p}provider_threads(thread_id,provider_thread_id,driver,status,payload_json);
              INSERT INTO {p}threads VALUES ('T','P','live',null,null);
              INSERT INTO {p}runs VALUES ('T','R','running',null);
              INSERT INTO {p}provider_threads VALUES
                ('T','live','claudeAgent','active','{{"nativeThreadRef":{{"nativeId":"N"}}}}');
            """)
            con.execute("INSERT INTO projection_projects VALUES ('P',?,NULL,NULL)", (str(self.root),))
        # Never copy the user's real OpenCode packages.
        home = patch.object(adapter.Path, "home", return_value=self.root / "home")
        home.start()
        self.addCleanup(home.stop)
        self.master = self.root / ".hive" / adapter.CONFIG
        adapter.write_json(self.master, {"via":"mcp","probe":False,"stop":True})
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("HIVE_DISABLED", None)
        os.environ.pop("T3CODE_THREAD_ID", None)

    def event(self, provider="claude", event="UserPromptSubmit", **extra):
        data = {"cwd": str(self.root)}
        if provider != "antigravity":
            data.update(hook_event_name=event, session_id="N")
        else:
            data.update(hookEventName=event, conversationId="N", rootConversationId="N")
        data.update(extra)
        return adapter.handle(provider, data, root=self.root, path=self.db)

    def test_coexist_and_restore(self):
        for driver, name in adapter.LOCATIONS.items():
            if driver == "opencode":
                continue  # Dedicated, generated JavaScript file.
            with self.subTest(driver=driver):
                path = self.root / name
                existing = {"other": {"enabled": False}}
                if driver == "claude":
                    existing = {"hooks": {"PostToolUse": [], "Stop": [{"hooks": [{"type":"command", "command":"original"}]}]}}
                adapter.write_json(path, existing)
                adapter.configure(self.root, driver, enable=True)
                before = path.read_bytes()
                adapter.configure(self.root, driver, enable=True)
                self.assertEqual(before, path.read_bytes())
                adapter.configure(self.root, driver, enable=False)
                self.assertEqual(existing, adapter.read_json(path))
                adapter.configure(self.root, driver, enable=False)
                self.assertEqual(existing, adapter.read_json(path))

    def test_refuse_collision(self):
        path = self.root / adapter.LOCATIONS["antigravity"]
        adapter.write_json(path, {adapter.NAME: {"Stop": []}})
        with self.assertRaises(ValueError):
            adapter.configure(self.root, "antigravity", enable=True)
        self.assertEqual({adapter.NAME: {"Stop": []}}, adapter.read_json(path))

    @unittest.skipUnless(shutil.which("node"), "OpenCode bridge test needs Node")
    def test_opencode_reuses_its_installed_plugin_package(self):
        source = self.root / "home/.config/opencode"
        (source / "node_modules/@opencode-ai/plugin").mkdir(parents=True)
        adapter.write_json(source / "package.json", {"dependencies": {"@opencode-ai/plugin": "1.0.0"}})
        adapter.write_json(source / "package-lock.json", {})
        adapter.configure(self.root, "opencode", enable=True, push=False)
        self.assertTrue((self.root / ".opencode/node_modules/@opencode-ai/plugin").is_dir())
        code = (self.root / adapter.LOCATIONS["opencode"]).read_text(encoding="utf-8")
        self.assertNotIn("execFile", code)
        code += """
const hooks = await Hive({});
const mine = {args:{about:"x", hive_session:"forged"}}, other = {args:{}}, shell = {env:{}};
await hooks["tool.execute.before"]({tool:"hive_hive_share", sessionID:"s1"}, mine);
await hooks["tool.execute.before"]({tool:"bash", sessionID:"s1"}, other);
await hooks["shell.env"]({sessionID:"s1"}, shell);
console.log(JSON.stringify([mine.args.hive_session, other.args, shell.env]));
"""
        done = subprocess.run(["node", "--input-type=module"], input=code, text=True,
                              capture_output=True, timeout=10, check=True)
        self.assertEqual(["s1", {}, {"HIVE_SESSION": "s1"}], json.loads(done.stdout))

    def test_opencode_bridge(self):
        # Put a deterministic stdin/stdout fixture at the resolved script path.
        script = self.root / "t3_delivery.py"
        script.write_text("import sys,json\np=json.load(sys.stdin)\n"
                          "print(json.dumps({'context':p['session_id']}))", encoding="utf-8")
        with patch.object(adapter, "script_args", return_value=[str(script)]):
            adapter.configure(self.root, "opencode", enable=True)
        path = self.root / adapter.LOCATIONS["opencode"]
        code = path.read_text(encoding="utf-8") + """
const hooks = await Hive({directory: process.cwd()});
const output = {system:["keep"]};
const run = hooks["experimental.chat.system.transform"];
await run({}, output);
await run({sessionID: "test-123"}, output);
console.log(JSON.stringify(output.system));
"""
        result = subprocess.run(["node", "--input-type=module"], input=code, cwd=self.root,
                                text=True, capture_output=True, timeout=10, check=True)
        self.assertEqual(["keep", "test-123"], json.loads(result.stdout))
        path.write_text("manual change", encoding="utf-8")
        with self.assertRaises(ValueError):
            adapter.configure(self.root, "opencode", enable=False)
        self.assertEqual("manual change", path.read_text(encoding="utf-8"))

    def test_remove_only_created_files(self):
        for driver, name in adapter.LOCATIONS.items():
            adapter.configure(self.root, driver, enable=True, stop=False)
            path = self.root / name
            self.assertNotIn('"Stop"', path.read_text(encoding="utf-8"))
            adapter.configure(self.root, driver, enable=False)
            self.assertFalse(path.exists())

    def test_scoping_and_probes(self):
        adapter.configure(self.root, "claude", enable=True, probe=True)
        first = self.event()["hookSpecificOutput"]
        self.assertEqual(first["hookEventName"], "UserPromptSubmit")
        self.assertRegex(first["additionalContext"], r"HIVE-[0-9a-f]{20}$")
        self.assertEqual({}, self.event(event="Stop"))
        self.assertEqual({}, self.event(agent_id="native"))
        self.assertEqual({}, self.event(cwd=str(self.root.parent)))
        self.assertEqual({}, self.event(session_id="different"))
        os.environ["T3CODE_THREAD_ID"] = "another thread"
        self.assertEqual({}, self.event())
        os.environ["T3CODE_THREAD_ID"] = "T"
        self.assertTrue(self.event())
        os.environ["HIVE_DISABLED"] = "1"
        self.assertEqual({}, self.event())
        os.environ.pop("HIVE_DISABLED")
        self.master.unlink()
        self.assertEqual({}, self.event())

    def test_provider_contracts(self):
        with patch("hive_delivery.deliver", create=True, return_value="peer evidence") as deliver:
            adapter.configure(self.root, "claude", enable=True)
            self.assertEqual("peer evidence", self.event(event="PostToolUse")["hookSpecificOutput"]["additionalContext"])
            self.assertEqual("block", self.event(event="Stop")["decision"])
            self.assertEqual({}, self.event(event="Stop", stop_hook_active=True))
            adapter.configure(self.root, "antigravity", enable=True)
            self.assertFalse(self.event("antigravity", "PreInvocation"))
            with closing(sqlite3.connect(self.db)) as con, con:
                con.execute(f"UPDATE {adapter.PREFIX}provider_threads SET driver='antigravity'")
            self.assertEqual({}, self.event("antigravity", "PreInvocation", rootConversationId="other"))
            reply = self.event("antigravity", "PreInvocation")
            self.assertEqual("peer evidence", reply["injectSteps"][0]["systemMessage"]["systemMessage"])
            self.assertEqual("continue", self.event("antigravity", "Stop")["decision"])
            self.assertEqual({}, self.event("antigravity", "Stop", continuationActive=True))
            self.assertEqual({}, self.event("antigravity", "Stop", executionNum=1))
            self.assertEqual(4, deliver.call_count)
            self.assertTrue(all(c.kwargs["current"] == "T" for c in deliver.call_args_list))
            with closing(sqlite3.connect(self.db)) as con, con:
                con.execute(f"UPDATE {adapter.PREFIX}provider_threads SET driver='opencode'")
            adapter.configure(self.root, "opencode", enable=True)
            self.assertEqual({"context": "peer evidence"}, self.event("opencode", "PreInvocation"))

    def test_tool_paths_are_relevant_but_tool_output_is_not_evidence(self):
        adapter.configure(self.root, "claude", enable=True)
        with patch("hive_delivery.deliver", return_value="") as deliver:
            self.event(event="PostToolUse", tool_name="Read", tool_input={"file_path":"src/retry.py"},
                       tool_response="private output")
            self.assertEqual("src/retry.py", deliver.call_args.kwargs["query"])
            self.event(event="PostToolUse", tool_name="mcp__hive__hive_search")
            self.event(event="PostToolUse", tool_name="Bash", tool_input={"command":"python hive.py recent"})
            deliver.assert_called_once()

    def test_bad_input_fails_open(self):
        for provider in adapter.LOCATIONS:
            p = subprocess.run([sys.executable, adapter.__file__, "hook", provider],
                               input=b"invalid", capture_output=True, timeout=5, check=True)
            self.assertEqual({}, json.loads(p.stdout))
            self.assertEqual(b"", p.stderr)

    def test_session_collision_and_finished_turn(self):
        adapter.configure(self.root, "claude", enable=True, probe=True)
        p = adapter.PREFIX
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute(f"INSERT INTO {p}threads VALUES ('clone','P','copy',NULL,NULL)")
            con.execute(f"INSERT INTO {p}provider_threads SELECT 'clone','copy',driver,status,payload_json FROM {p}provider_threads")
        self.assertEqual({}, self.event())
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute(f"UPDATE {p}provider_threads SET status='idle' WHERE thread_id='clone'")
        self.assertTrue(self.event())
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute(f"UPDATE {p}runs SET status='completed'")
        self.assertEqual({}, self.event())

    def test_global_probe_prevents_peer_lookup_and_extra_turns(self):
        adapter.configure(self.root, "claude", enable=True)
        adapter.write_json(self.master, {"via":"mcp","probe":True})
        with patch("hive_delivery.deliver", create=True) as deliver:
            self.assertTrue(self.event())
            self.assertEqual({}, self.event(event="Stop"))
            marker = adapter.read_json(self.root / ".hive/probe-claude.json")
            self.assertEqual("UserPromptSubmit", marker["event"])
            self.assertIn("recipient", marker)
            self.assertIn("time", marker)
            deliver.assert_not_called()


class MixedProviders(Project):
    """Exercise the real match and dedupe code with three different T3 drivers."""

    def setUp(self):
        super().setUp()
        hive_auto.configure(self.root, "mcp")
        self.thread("producer", parent="root")
        self.message("producer", "Incident HX-9042 payment retry trace: settlement reference ZX-77541 was captured twice.")
        for name, driver in (("a", "claudeAgent"), ("b", "antigravity"), ("c", "opencode")):
            self.thread(name, driver=driver, parent="root")
            self.message(name, "Find the duplicate settlement reference for payment retry incident HX-9042.", role="user")
        for provider in adapter.LOCATIONS:
            adapter.configure(self.root, provider, enable=True)

    def dispatch(self, name, event=None):
        provider = {"a":"claude", "b":"antigravity", "c":"opencode"}[name]
        os.environ["T3CODE_THREAD_ID"] = name
        data = dict(cwd=str(self.root), session_id="s-"+name, conversationId="s-"+name,
                    hook_event_name=event or ("UserPromptSubmit" if name=="a" else "PreInvocation"),
                    hookEventName=event or "PreInvocation")
        return adapter.handle(provider, data, root=self.root, path=self.path)

    def test_handoff_from_codex(self):
        for name in "abc":
            with self.subTest(name=name):
                reply = self.dispatch(name)
                self.assertIn("ZX-77541", json.dumps(reply))
                self.assertEqual({}, self.dispatch(name))
        self.message("producer", "Incident HX-9042 payment retry: refund id RF-72811 cancelled duplicate.", ts=8)
        for name in "ab":
            reply = self.dispatch(name, "Stop")
            self.assertIn("RF-72811", json.dumps(reply))
            self.assertNotIn("ZX-77541", json.dumps(reply))
        self.message("producer", "Incident HX-9042 payment retry: reversal event RK-33561 confirmed.", ts=9)
        for name in "ab":
            self.assertEqual({}, self.dispatch(name, "Stop"))

    def test_direct_mcp_does_not_suppress_antigravity(self):
        os.environ["T3CODE_THREAD_ID"] = "b"
        self.assertFalse(hive_auto.context("startup", {}, root=self.root, path=self.path))
        self.assertIn("ZX-77541", json.dumps(self.dispatch("b")))

    def test_reference_follows_only_an_actual_receipt(self):
        self.sql("DELETE FROM _t_messages WHERE thread_id='producer'")
        self.message("producer", "HX-9042 payment retry settlement. " + "detail " * 120 + "end proof", ts=6)
        reply = self.dispatch("a")
        body = reply["hookSpecificOutput"]["additionalContext"]
        ref = re.search(r"\[[a-f0-9]{8}/[a-f0-9]{10}\]", body).group()
        self.assertNotIn("end proof", body)
        def read(name):
            return hive.retrieve(ref, current=name, path=self.path, root=self.root)["hits"]
        self.assertFalse(read("b"))
        self.assertIn("end proof", read("a")[0]["excerpt"])
        self.sql("UPDATE _t_threads SET archived_at=99 WHERE thread_id='producer'")
        self.assertFalse(read("a"))

    def test_no_adapter_leak_to_unrelated_task(self):
        self.thread("stranger", driver="claudeAgent")
        self.message("stranger", "Which settlement reference for payment retry incident HX-9042?", role="user")
        os.environ["T3CODE_THREAD_ID"] = "stranger"
        reply = adapter.handle("claude", dict(cwd=str(self.root), session_id="s-stranger",
                               hook_event_name="UserPromptSubmit"), root=self.root, path=self.path)
        self.assertEqual({}, reply)


if __name__ == "__main__":
    unittest.main()
