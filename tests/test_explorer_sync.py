"""Local changes, silent edits, competing writers and a long-lived terminal host."""
import asyncio
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client

from flowpilot_core.claude_plugin import build
from flowpilot_core.project import Project
from flowpilot_core.sessions import WorkspaceSessions
from flowpilot_core.store import MapError
from flowpilot_core.sync import AUDIT_SECONDS, TerminalSync


class SyncTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root / "sample.py"
        self.path.write_text("def price(): return 10\n")
        (self.root / "other.py").write_text("def other(): return 1\n")
        self.project = Project(self.root)
        self.project.refresh()
        self.sessions = WorkspaceSessions(self.root / "package")
        self.addCleanup(self.sessions.shutdown)
        self.opened = self.sessions.open({"workspace": str(self.root)})
        self.version = self.opened["map"]["version"]
        self.target = self.call("search", query="sample.price")["items"][0]["id"]
        self.now = 10
        timer = patch("flowpilot_core.sync.monotonic", side_effect=lambda: self.now)
        timer.start()
        self.addCleanup(timer.stop)

    def call(self, operation, **args):
        return self.sessions.action(self.opened["token"], operation, self.version, args)

    def poll(self, seconds=1):
        self.now += seconds
        return self.call("sync")["state"]

    def test_burst_conflict_and_reconcile(self):
        saved = self.call("save", kind="explanation", ids=[self.target], text="Author note")
        self.version = saved["version"]
        tour = self.call("walk", command="create", ids=[self.target], question="What changed?",
                         audience="Reader", title="Price", claim="Ten", why="Threshold", note="Keep me")
        self.version = tour["map"]["version"]
        original = self.project.read()
        app = self.sessions._sessions[self.opened["token"]]
        app.function_summaries[self.target] = "old"
        app.node_ticket = app.function_ticket = app.pending = {"ticket": "old"}
        initial = self.path.stat()
        for n in range(11, 16):
            self.path.write_text(f"def price(): return {n}\n")
            # The simulated 200 ms edits can share a real Windows clock tick.
            os.utime(self.path, ns=(initial.st_atime_ns, initial.st_mtime_ns + (n - 10) * 200_000_000))
            self.assertEqual(self.poll(.2), "pending")
        self.assertEqual(self.poll(.2), "pending")
        self.assertEqual(self.project.read(), original)
        self.assertEqual(self.poll(), "changed")
        fresh = self.call("refresh")
        self.assertEqual(fresh["parsed"], 1)
        self.assertEqual(fresh["version"]["revision"], self.version["revision"] + 1)
        self.assertFalse(app.function_summaries or app.node_ticket or app.function_ticket or app.pending)
        with self.assertRaisesRegex(MapError, "revision_conflict"):
            self.project.store.commit(original, work={})
        self.version = fresh["version"]
        rival = self.project.read()
        self.project.save_reference(rival, "note", self.target, "Other host")
        with self.assertRaisesRegex(MapError, "stale_snapshot"):
            self.call("pin", symbol_id=self.target)
        self.assertEqual(self.poll(), "pending")
        self.assertEqual(self.poll(), "changed")
        self.assertEqual(self.call("refresh")["parsed"], 0)
        self.sessions.shutdown()
        reopened = self.sessions.open({"workspace": str(self.root)})
        self.assertEqual(reopened["map"]["parsed"], 0)
        records = {w["type"]: w for w in self.project.read()["work"].values()}
        self.assertEqual(records["note"]["text"], "Other host")
        self.assertEqual(records["explanation"]["text"], "Author note")
        self.assertEqual(records["explanation"]["status"], "needs_review")
        stop, = records["walkthrough"]["stops"]
        self.assertEqual((stop["note"], stop["status"]), ("Keep me", "needs_review"))

    def test_missed_change_recovery_and_ownership(self):
        self.assertEqual(self.poll(), "pending")
        self.assertEqual(self.poll(), "current")
        before = self.path.stat()
        self.path.write_text("def price(): return 20\n")
        os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual(self.poll(), "current")
        self.assertEqual(self.poll(AUDIT_SECONDS), "changed")
        self.version = self.call("refresh")["version"]
        with self.assertRaisesRegex(MapError, "invalid_scope"):
            self.call("sync", layer="godot")
        prior = self.root / "prior"
        (self.root / ".flowpilot").rename(prior)
        with self.assertRaisesRegex(MapError, "missing_map"):
            self.poll()
        with self.assertRaisesRegex(MapError, "wrong_project"):
            self.call("refresh")
        self.assertFalse((self.root / ".flowpilot").exists())
        prior.rename(self.root / ".flowpilot")
        self.assertEqual(self.call("refresh")["version"], self.version)

    def test_overview_detects_new_scene_names_without_opening_source(self):
        self.assertEqual(self.call("browse", level="areas")["godot"], 0)
        self.assertEqual(self.call("sync", layer="areas")["state"], "pending")
        (self.root / "Game.tscn").write_text("[gd_scene format=3]")
        self.now += 1
        self.assertEqual(self.call("sync", layer="areas")["state"], "pending")
        self.now += 1
        self.assertEqual(self.call("sync", layer="areas")["state"], "changed")
        self.assertEqual(self.call("refresh")["parsed"], 0)
        self.assertEqual(self.call("browse", level="areas")["godot"], 1)
        self.assertFalse(hasattr(self.sessions._sessions[self.opened["token"]], "_godot"))

    def test_terminal_ignores_cache_and_stops_before_a_new_owner(self):
        watcher = TerminalSync(self.project, self.version)
        self.assertEqual(watcher.tick(), "pending")
        self.now += 1
        self.assertEqual(watcher.tick(), "current")
        (self.root / ".cache").mkdir()
        (self.root / ".cache/tool.py").write_text("raise Exception()")
        self.assertEqual(watcher.tick(), "current")
        self.path.unlink()
        self.assertEqual(watcher.tick(), "pending")
        self.now += 1
        self.assertEqual(watcher.tick(), "changed")
        self.assertNotIn("sample.py", self.project.read()["index"]["files"])
        (self.root / ".flowpilot").rename(self.root / "previous")
        self.project.refresh()
        self.assertEqual(watcher.tick(), "pending")
        self.now += 1
        with self.assertRaisesRegex(MapError, "wrong_project"):
            watcher.tick()


class TerminalTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_mcp_session_updates_without_a_second_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            package = build(work / "market") / "traceribbon"
            folder = work / "workspace"
            folder.mkdir()
            source = folder / "demo.py"
            source.write_text("def greet(): pass\n")
            project = Project(folder)
            first, _ = project.refresh()

            async def roots(ctx):
                return types.ListRootsResult(roots=[types.Root(uri=folder.as_uri())])

            params = StdioServerParameters(command=sys.executable, cwd=package,
                                            args=["-I", "-B", "-u", str(package / "server.py")])
            async with stdio_client(params) as streams, ClientSession(*streams, list_roots_callback=roots) as client:
                await client.initialize()
                opened = await client.call_tool("workspace", {"command": "open"})
                self.assertFalse(opened.isError)
                source.write_text("from pathlib import Path\nPath('executed').touch()\ndef changed(): pass\n")
                async with asyncio.timeout(16):
                    while project.read()["revision"] == first["revision"]:
                        await asyncio.sleep(.2)
                self.assertEqual(project.read()["revision"], first["revision"] + 1)
                self.assertFalse((folder / "executed").exists())
                result = await client.call_tool("graph_query", {"question": "callers", "target": "demo.changed"})
                self.assertFalse(result.isError, result.content)
                self.assertIn("demo.changed", result.content[0].text)
