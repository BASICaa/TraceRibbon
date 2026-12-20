"""Shared runtime contracts exercised without a real conversation or user profile."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from threading import Event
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

    def test_lost_create_reply_is_recoverable_only_for_the_original_session(self):
        token = self.a.open(self.request)["token"]
        first = self.a.action(token, "initialize", {}, {})
        with patch("flowpilot_core.store.Store.commit", side_effect=AssertionError("second write")):
            self.assertEqual(self.a.action(token, "initialize", {}, {}), first)
        other = self.b.open(self.request)
        with self.assertRaises(MapError):
            self.b.action(other["token"], "initialize", {}, {})
        (self.root / "sample.py").write_text("def greet(): return 43\n")
        with self.assertRaisesRegex(MapError, "source_changed"):
            self.a.action(token, "initialize", {}, {})
        updated = self.b.open(self.request)["map"]
        self.assertEqual(updated["parsed"], 1)
        with self.assertRaisesRegex(MapError, "stale_snapshot"):
            self.a.action(token, "initialize", {}, {})

    def test_background_creation_reconnect_cancel_and_restart(self):
        token = self.a.open(self.request)["token"]
        second = self.a.open(self.request)["token"]
        def start(key):
            return self.a.action(key, "initialize", {}, {"background": True})

        entered, release = Event(), Event()
        def pause(*args):
            entered.set()
            release.wait(5)
        with patch("flowpilot_core.analysis.parse_file", side_effect=pause):
            try:
                job = start(token)
                self.assertTrue(entered.wait(3))
                self.assertEqual(start(token), job)
                with self.assertRaisesRegex(MapError, "busy"):
                    start(second)
                with self.assertRaisesRegex(MapError, "invalid_request"):
                    self.a.action(second, "cancel_creation", {}, job)
                self.assertEqual(self.a.action(token, "cancel_creation", {}, job)["phase"], "stopping")
            finally:
                release.set()
            self.a._jobs[token].thread.join(5)
        self.assertEqual(self.a.action(token, "creation_status", {}, job)["phase"], "cancelled")
        self.assertFalse((self.root / ".flowpilot").exists())
        fresh = start(token)
        self.a._jobs[token].thread.join(5)
        with self.assertRaisesRegex(MapError, "invalid_request"):
            self.a.action(token, "creation_status", {}, job)
        ready = self.a.action(token, "cancel_creation", {}, fresh)
        self.assertEqual(ready["phase"], "ready")
        self.assertEqual(self.a.action(token, "creation_status", {}, fresh), ready)
        (self.root / "sample.py").write_text("def greet(): return 43\n")
        with self.assertRaisesRegex(MapError, "source_changed"):
            self.a.action(token, "creation_status", {}, fresh)
        (self.root / "sample.py").write_text("def greet(): return 42\n")
        self.a.shutdown()
        self.assertEqual(self.b.open(self.request)["map"]["version"], ready["map"]["version"])

    def test_tour_scope_rename_and_background_recovery(self):
        from flowpilot_core.walkthrough import _route
        folder = self.root / "Data"
        folder.mkdir()
        (folder / "helper.py").write_text("def helper(): return 42")
        token, version, _ = self.start_workspace()
        app = self.a._sessions[token]
        symbol = next(k for k, s in app.symbols.items() if s["path"] == "Data/helper.py" and s["kind"] == "function")
        stop = app._stop([symbol], "Helper", "Result", "Context")
        tour = _route("What happens?", "Developers", [stop])
        app._bind(app.project.store.commit(app.doc, work={tour["id"]: tour}))
        version = app.version
        view = self.a.action(token, "scope_preview", version, {})
        self.assertEqual(view["folders"][0]["anchors"], 1)
        def finish(op, args):
            job = self.a.action(token, op, version, args)
            self.a._jobs[token].thread.join(5)
            result = self.a.action(token, "creation_status", version, job)
            self.assertEqual(result["phase"], "ready", result)
            self.assertEqual(self.a.action(token, op, version, args), job)
            self.assertEqual(self.a.action(token, "creation_status", version, job), result)
            return result["map"]
        result = finish("scope_apply", dict(background=True, job="1"*32, excluded=["Data"]))
        self.assertEqual(result["files"], 1)
        self.assertEqual(result["routes"][0]["reviews"], 1)
        version = result["version"]
        if (self.root / "data").exists():
            folder.rename(self.root / "temp")
            (self.root / "temp").rename(self.root / "data")
        self.a._sessions[token].baseline = {"ids": []}
        result = finish("refresh", dict(background=True, job="2"*32))
        self.assertTrue(result["comparing"])
        self.assertEqual(result["files"], 1)
        self.assertEqual(result["version"], version)
        view = self.a.action(token, "scope_preview", version, {})
        self.assertEqual(view["excluded"], [view["folders"][0]["name"]])
        self.assertEqual(len(view["folders"]), 1)

    def test_delayed_final_scan_is_polled(self):
        token = self.a.open(self.request)["token"]
        args = self.a.action(token, "initialize", {}, {"background": True, "job": "c"*32})
        job = self.a._jobs[token]
        job.thread.join(5)
        wait = Event()
        with patch.object(job, "verify", side_effect=lambda: wait.wait(3)):
            try:
                status = self.a.action(token, "creation_status", {}, dict(args, poll=True))
                self.assertEqual(status["phase"], "verifying")
            finally:
                wait.set()
            job.verification.result(3)
            self.assertEqual(self.a.action(token, "creation_status", {}, dict(args, poll=True))["phase"], "ready")

    def test_early_cancellation_and_process_lock(self):
        from flowpilot_core.store import Store, indexing_lock
        token = self.a.open(self.request)["token"]
        key = "a"*32
        self.a.action(token, "cancel_creation", {}, dict(job=key, early=True))
        result = self.a.action(token, "initialize", {}, dict(job=key, background=True))
        self.assertEqual(result["phase"], "cancelled")
        self.assertNotIn(token, self.a._jobs)
        other = self.b.open(self.request)["token"]
        with indexing_lock(Store(self.root)):
            with self.assertRaisesRegex(MapError, "busy"):
                self.b.action(other, "initialize", {}, {})
            with indexing_lock(Store(self.root.parent)):
                self.assertFalse((self.root / ".flowpilot").exists())
        self.assertEqual(self.b.action(other, "initialize", {}, {})["files"], 1)

    def test_scope_preview_create_reset_and_stale_host(self):
        for folder in ("data", "src", ".venv"):
            path = self.root / folder
            path.mkdir()
            (path / "logic.py").write_text("def calculate(): return 1")
            (path / "menu.tscn").write_text('[node name="Menu" type="Control"]')
        (self.root / ".env").write_text("SECRET=hidden")
        token = self.a.open(self.request)["token"]
        invoke = lambda op, version, **kw: self.a.action(token, op, version, kw)
        preview = invoke("scope_preview", {})
        self.assertEqual([r["name"] for r in preview["folders"]], ["data", "src"])
        self.assertFalse((self.root / ".flowpilot").exists())
        for name in (".venv", "../src", "unseen", ".env"):
            with self.assertRaisesRegex(MapError, "invalid_scope"):
                invoke("initialize", {}, background=True, excluded=[name])
        job = invoke("initialize", {}, background=True, excluded=["data"])
        self.a._jobs[token].thread.join(5)
        saved = invoke("creation_status", {}, **job)["map"]
        self.assertEqual(saved["files"], 2)
        other = self.b.open(self.request)
        self.assertEqual(other["map"]["excluded"], ["data"])
        from flowpilot_core.web import snapshot, _godot_source
        self.assertEqual(list(snapshot(self.b._sessions[other["token"]], _godot_source)[1]), ["src/menu.tscn"])
        v = saved["version"]
        self.assertEqual(invoke("scope_preview", v)["excluded"], ["data"])
        reset = invoke("scope_apply", v, excluded=[])
        self.assertEqual(reset["files"], 3)
        self.assertEqual(reset["parsed"], 1)
        self.assertEqual(reset["excluded"], [])
        with self.assertRaisesRegex(MapError, "stale_snapshot"):
            self.b.action(other["token"], "scope_preview", v, {})
        hit = invoke("search", reset["version"], query="data.logic.calculate")["items"][0]
        pinned = invoke("pin", reset["version"], symbol_id=hit["id"])
        view = invoke("scope_preview", pinned["version"])
        self.assertEqual(view["folders"][0]["anchors"], 1)
        changed = invoke("scope_apply", pinned["version"], excluded=["data"])
        self.assertEqual(changed["pins"][0]["status"], "missing")
        self.assertEqual(self.b.open(self.request)["map"]["excluded"], ["data"])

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
        preview = action(command="preview", nodes=[row])
        ticket = preview["ticket"]
        import json
        ref = json.loads(preview["message"].split("\n",2)[-1])["nodes"][0]["citation"]
        reply = dict(ticket=ticket, descriptions=[f"[{ref}] Returns 42."])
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

    def test_arrangements_require_review_current_source_and_one_use(self):
        token, version, _ = self.start_workspace()
        self.b.open(self.request)

        def action(command, **args):
            return self.a.action(token, "arrangement", version, dict(command=command, **args))

        def preview(channel):
            return action("preview", channel=channel, goal="Follow dependencies",
                          cards=[dict(number=1, locked=False), dict(number=2, locked=True)],
                          links=[[1, 2, "calls"]])

        first = preview("codex")
        key = first["ticket"]
        reply = dict(ticket=key, direction="horizontal", lanes=[[1], [2]], reason="Caller first")
        self.assertNotIn("sample.py", first["message"])
        self.assertNotIn("return 42", first["message"])
        with self.assertRaisesRegex(MapError, "expired_request"):
            self.a.propose("arrangement", **reply)
        self.assertEqual(action("authorize", ticket=key)["message"], first["message"])
        with self.assertRaisesRegex(MapError, "expired_request"):
            self.b.propose("arrangement", **reply)
        with self.assertRaisesRegex(MapError, "draft_pending"):
            action("check", ticket=key)
        for invalid in [dict(lanes=[[True, 2]]), dict(lanes=[[1, 1]]), dict(lanes=[[1]]),
                        dict(lanes=[[2, 3]]), dict(lanes=[[], [1, 2]]), dict(reason=" "),
                        dict(direction="diagonal"), dict(path="private")]:
            with self.subTest(invalid=invalid), self.assertRaisesRegex(MapError, "invalid_arrangement"):
                self.a.propose("arrangement", **(reply | invalid))
        self.a.propose("arrangement", **reply)
        with self.assertRaisesRegex(MapError, "expired_request"):
            self.a.propose("arrangement", **reply)
        self.assertEqual(action("check", ticket=key)["lanes"], [[1], [2]])
        action("apply", ticket=key)
        with self.assertRaisesRegex(MapError, "expired_request"):
            action("apply", ticket=key)
        second = preview("claude")
        self.assertTrue(second["message"].startswith("/traceribbon:arrange "))
        key = second["ticket"]
        action("authorize", ticket=key)
        with self.assertRaisesRegex(MapError, "expired_request"):
            self.a.propose("arrangement", **dict(reply, ticket=key))
        with self.assertRaisesRegex(MapError, "invalid_arrangement"):
            action("paste", ticket=key, reply=reply)
        action("paste", ticket=key, reply=dict(reply, ticket=key))
        with patch("flowpilot_core.organization.monotonic", return_value=10**14):
            with self.assertRaisesRegex(MapError, "expired_request"):
                action("apply", ticket=key)
        (self.root / "sample.py").write_text("def greet(): return 24\n")
        with self.assertRaisesRegex(MapError, "source_changed"):
            action("apply", ticket=key)
        self.assertFalse((self.root / ".flowpilot/layouts.json").exists())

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
