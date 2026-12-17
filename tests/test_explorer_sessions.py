"""Shared runtime contracts exercised without a real conversation or user profile."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from flowpilot_core.bundle import stage_runtime
from flowpilot_core.sessions import SESSION_LIMIT, WorkspaceSessions
from flowpilot_core.store import MapError


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.package = base / "package"
        self.root = base / "workspace"
        self.root.mkdir()
        (self.root / "sample.py").write_text("def greet(): return 42\n")
        self.request = {"workspace": str(self.root)}
        self.a = WorkspaceSessions(self.package)
        self.b = WorkspaceSessions(self.package)
        self.addCleanup(self.a.shutdown)
        self.addCleanup(self.b.shutdown)

    def start_workspace(self):
        pending = self.a.open(self.request)
        self.assertEqual(pending["confirm"], str(self.root))
        self.assertFalse((self.root / ".flowpilot").exists())
        token = pending["token"]
        version = self.a.action(token, "initialize", {}, {})["version"]
        result = self.a.action(token, "search", version, {"query": "greet"})
        return token, version, result["items"][0]

    def test_two_hosts_share_authored_work_and_recover_from_a_stale_write(self):
        pending = self.b.open(self.request)
        token, version, symbol = self.start_workspace()
        with self.assertRaisesRegex(MapError, "reopen_workspace"):
            self.b.action(pending["token"], "initialize", {}, {})
        other = self.b.open(self.request)
        self.assertEqual(other["map"]["version"], version)
        self.assertEqual(other["map"]["parsed"], 0)
        with self.assertRaisesRegex(MapError, "invalid_request"):
            self.b.action(token, "search", version, {})
        pin = {"symbol_id": symbol["id"]}
        updated = self.a.action(token, "pin", version, pin)
        with self.assertRaisesRegex(MapError, "stale_snapshot"):
            self.b.action(other["token"], "pin", version, pin)
        fresh = self.b.action(other["token"], "refresh", version, {})
        self.assertEqual(fresh["pins"], updated["pins"])
        self.assertEqual(fresh["version"], updated["version"])
        self.assertEqual(self.b.action(other["token"], "search", fresh["version"], {"query": "greet"})["total"], 1)
        self.a.shutdown()
        self.assertEqual(self.b.open(self.request)["map"]["pins"][0]["id"], symbol["id"])

    def test_review_tickets_are_host_local_and_one_use(self):
        token, version, symbol = self.start_workspace()
        other = self.b.open(self.request)
        row = {k: symbol[k] for k in ("name", "id", "kind", "path")}
        row["fact"] = "No local callers"
        def action(**args):
            return self.a.action(token, "descriptions", version, args)
        ticket = action(command="preview", nodes=[row])["ticket"]
        reply = dict(ticket=ticket, descriptions=["Returns 42."])
        with self.assertRaisesRegex(MapError, "expired_request"):
            self.a.propose("node_descriptions", **reply)
        action(command="authorize", ticket=ticket)
        with self.assertRaisesRegex(MapError, "expired_request"):
            self.b.propose("node_descriptions", **reply)
        self.a.propose("node_descriptions", **reply)
        self.assertEqual(action(command="check", ticket=ticket), {"descriptions": reply["descriptions"]})
        with self.assertRaisesRegex(MapError, "expired_request"):
            self.a.propose("node_descriptions", **reply)
        self.assertEqual(other["map"]["version"], self.b.open(self.request)["map"]["version"])
        self.assertNotIn(ticket, (self.root / ".flowpilot/project.json").read_text())

    def test_eviction_and_shutdown_release_session_resources(self):
        token, version, _ = self.start_workspace()
        empty = self.root.parent / "empty"
        empty.mkdir()
        with patch("flowpilot_core.runs.RunSession.close", autospec=True) as close:
            for _ in range(SESSION_LIMIT):
                last = self.a.open(dict(workspace=str(empty)))
            close.assert_called_once()
            self.assertFalse((empty / ".flowpilot").exists())
            with self.assertRaisesRegex(MapError, "invalid_request"):
                self.a.action(token, "refresh", version, {})
            self.a.shutdown()
            with self.assertRaisesRegex(MapError, "invalid_request"):
                self.a.action(last["token"], "initialize", {}, {})

    def test_runtime_stages_without_codex_or_mcp(self):
        stage_runtime(self.package, host_name="Local test", version="1.0",
                      bridge="const canvasHost={connect:async()=>{}}")
        html = (self.package / "canvas.html").read_text(encoding="utf-8")
        self.assertIn("Ask Local test", html)
        self.assertIn("const canvasHost=", html)
        for marker in ("__HOST_NAME__", "Codex", "parent.postMessage", "tools/call", "ui/message"):
            self.assertNotIn(marker, html, marker)
        for name in ("plugin.json", "mcp.json", "skills", "server.py", "binding.json"):
            self.assertFalse((self.package / name).exists())
        # Fresh interpreter with no site-packages, importing only the staged core.
        subprocess.run([sys.executable, "-I", "-S", "-B", "-c", """
import sys
sys.path.insert(0, sys.argv[1])
from flowpilot_core.sessions import WorkspaceSessions
service = WorkspaceSessions(sys.argv[1])
opened = service.open({"workspace":sys.argv[2]})
assert service.action(opened["token"], "initialize", {}, {})["files"] == 1
assert "mcp" not in sys.modules
service.shutdown()
""", str(self.package), str(self.root)], check=True, timeout=15)
