"""One Hive checkout serving a different project, run as real processes against a fixture DB."""
import json
import os
from pathlib import Path
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from hive_state import SOURCE, read_json
from test_auto import Project

LAUNCHER = SOURCE / "hive_in.py"


class OtherProject(Project):
    def setUp(self):
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.thread("reader", driver="claudeAgent", parent="root")
        self.thread("agy", driver="antigravity", parent="root")
        self.thread("source", parent="root", status="completed")
        for name in ("reader", "agy"):
            self.message(name, "Investigate QZ-4112", role="user")
        self.message("source", "QZ-4112 lease expires after 17 seconds", ts=3)
        # Code in the selected project must never be imported by Hive.
        for name in ("hive_state.py", "hive.py", "json.py"):
            (self.root / name).write_text("raise SystemExit('imported project code')", encoding="utf-8")
        self.before = self.settings()

    @staticmethod
    def settings():
        names = [".hive/automatic.json", ".hive/claude.json", ".hive/antigravity.json",
                 ".claude/settings.local.json", ".agents/hooks.json"]
        return {n: (SOURCE / n).read_bytes() if (SOURCE / n).is_file() else None for n in names}

    def env(self, thread):
        target = self.home / "userdata/statev2.sqlite"
        target.parent.mkdir(exist_ok=True)
        out = sqlite3.connect(target)
        try:
            self.db.backup(out)
        finally:
            out.close()
        return {**os.environ, "T3CODE_HOME": str(self.home), "T3CODE_THREAD_ID": thread}

    def run_hive(self, *args, project=None, thread="root"):
        return subprocess.run([sys.executable, str(LAUNCHER), str(project or self.root), *args],
                              cwd=self.root, env=self.env(thread), capture_output=True,
                              encoding="utf-8", timeout=30)

    def test_opencode_agents_share_through_the_real_server(self):
        try:
            import asyncio
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            self.skipTest("The mcp package is not installed")
        self.thread("open", driver="opencode", parent="root")
        env = {k: v for k, v in self.env("").items() if k != "T3CODE_THREAD_ID"}
        reader = {**env, "T3CODE_THREAD_ID": "reader"}

        async def talk(env, *calls):
            server = StdioServerParameters(command=sys.executable, args=[str(LAUNCHER), str(self.root), "serve"], env=env)
            async with stdio_client(server) as streams, ClientSession(*streams) as client:
                self.assertIn("hive_share", (await client.initialize()).instructions)
                self.assertNotIn("hive_session", str([t.inputSchema for t in (await client.list_tools()).tools]))
                return [(await client.call_tool(name, args)).content[0].text for name, args in calls]
        fact = dict(about="a_4", finding="on when colour is red", status="proven")
        shared, unknown = asyncio.run(talk(env, ("hive_share", {**fact, "hive_session": "s-open"}),
                                           ("hive_share", {**fact, "hive_session": "s-reader"})))
        self.assertIn("Shared as proven", shared)
        self.assertIn("not linked", unknown)
        self.assertIn("colour is red", asyncio.run(talk(reader, ("hive_search", dict(query="a_4"))))[0])
        done = subprocess.run([sys.executable, str(LAUNCHER), str(self.root), "share", "on when legs is 1", "--about",
                               "a_5", "--status", "proven"], env={**env, "HIVE_SESSION": "s-open"},
                              capture_output=True, encoding="utf-8", timeout=30)
        self.assertIn("Shared as proven", done.stdout, done.stderr)

    def test_server_starts_with_ideas_on_and_off(self):
        try:
            import asyncio
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            self.skipTest("The mcp package is not installed")

        async def shape():
            server = StdioServerParameters(command=sys.executable, args=[str(LAUNCHER), str(self.root), "serve"],
                                           env=self.env("reader"))
            async with stdio_client(server) as streams, ClientSession(*streams) as client:
                await client.initialize()
                return next(t for t in (await client.list_tools()).tools if t.name == "hive_share")
        for ideas in (True, False):
            with self.subTest(ideas=ideas):
                (self.root / ".hive").mkdir(exist_ok=True)
                (self.root / ".hive/automatic.json").write_text(json.dumps({"ideas": ideas}))
                tool = asyncio.run(shape())
                self.assertEqual("idea" in tool.inputSchema["properties"], ideas)
                self.assertEqual("idea:" in tool.description, ideas)
                self.assertIn("next:", tool.description)

    def install(self, project=None):
        for args in (("auto", "install", "--via", "mcp"), ("adapters", "install", "claude", "antigravity")):
            done = self.run_hive(*args, project=project)
            self.assertEqual(done.returncode, 0, done.stderr)

    def fire(self, provider, thread, project=None):
        """Execute the generated command exactly as saved in the project settings."""
        project = project or self.root
        if provider == "claude":
            group = read_json(project / ".claude/settings.local.json")["hooks"]["UserPromptSubmit"][0]
            command = shlex.split(group["hooks"][0]["command"])
            payload = {"hook_event_name": "UserPromptSubmit", "session_id": "s-" + thread}
        else:
            hooks = read_json(project / ".agents/hooks.json")["hive-t3-delivery"]
            command = hooks["PreInvocation"][0]["command"]
            if os.name != "nt":
                command = shlex.split(command)
            payload = {"hookEventName": "PreInvocation", "conversationId": "s-" + thread}
        done = subprocess.run(command, input=json.dumps({**payload, "cwd": str(project)}),
                              cwd=project, env=self.env(thread), capture_output=True,
                              encoding="utf-8", timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_generated_hooks_deliver_in_the_selected_project(self):
        self.install()
        for provider, thread in (("claude", "reader"), ("antigravity", "agy")):
            with self.subTest(provider=provider):
                self.assertIn("17 seconds", self.fire(provider, thread))
                self.assertNotIn("17 seconds", self.fire(provider, thread))  # Already received.
        self.assertEqual(self.before, self.settings())  # The Hive checkout has its own settings.

    def test_another_project_gets_nothing(self):
        with tempfile.TemporaryDirectory(prefix="hive other ") as name:
            other = Path(name).resolve()
            self.install(other)
            self.assertEqual(json.loads(self.fire("claude", "reader", other)), {})

    def test_disable_leaves_no_hooks(self):
        self.install()
        for args in (("adapters", "disable", "claude", "antigravity"), ("auto", "disable")):
            self.assertEqual(self.run_hive(*args).returncode, 0)
        for name in (".claude/settings.local.json", ".agents/hooks.json", ".hive/automatic.json"):
            self.assertFalse((self.root / name).exists(), name)

    @unittest.skipUnless(shutil.which("git"), "Git not installed")
    def test_git_status(self):
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.install()
        done = self.run_hive("adapters", "install", "antigravity")
        self.assertIn(".agents/hooks.json", done.stderr)
        status = subprocess.run(["git", "-C", str(self.root), "status", "--porcelain", "-uall"],
                                capture_output=True, encoding="utf-8", check=True).stdout
        self.assertNotIn(".hive/", status)

    def test_mcp_startup(self):
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            self.skipTest("MCP package not installed")
        import asyncio
        self.assertEqual(self.run_hive("auto", "install", "--via", "mcp").returncode, 0)

        async def instructions():
            params = StdioServerParameters(command=sys.executable, cwd=str(self.root),
                                           args=[str(LAUNCHER), str(self.root), "serve"],
                                           env=self.env("reader"))
            async with stdio_client(params) as streams, ClientSession(*streams) as client:
                return (await client.initialize()).instructions
        self.assertIn("17 seconds", asyncio.run(instructions()))

    def test_requires_an_absolute_folder(self):
        for bad in (Path("relative"), self.root / "missing"):
            self.assertEqual(self.run_hive("auto", "doctor", project=bad).returncode, 2)


del Project  # Imported base fixture, not a test case here.

if __name__ == "__main__":
    unittest.main()
