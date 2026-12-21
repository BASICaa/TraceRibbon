"""Compare both shipped MCP transports on the exact same saved, synthetic map."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client

from flowpilot_core import bundle, claude_plugin
from flowpilot_core.evidence import LIMIT, MAX_BYTES
from flowpilot_core.project import Project
from flowpilot_core.sessions import WorkspaceSessions
from flowpilot_core.store import MapError


def fixture(root):
    root.mkdir()
    (root / "price.py").write_text('def fee(): return "SECRET_LITERAL"\n')
    (root / "shop.py").write_text(
        "from price import fee\n"
        "def checkout(): return fee()\n"
        "def cart(): return checkout()\n"
        "def dynamic(fn): return fn('PRIVATE_ARGUMENT')\n"
        "def duplicate(): pass\n"
        "def duplicate(): pass\n"
        "def unresolved(): return duplicate()\n"
        "raise Exception('never execute')\n")
    (root / "Light.tscn").write_text(
        '[gd_scene format=3]\n'
        '[ext_resource type="Script" path="res://switch.gd" id="1"]\n'
        '[node name="Lamp" type="Node"]\nscript = ExtResource("1")\n'
        '[connection signal="pressed" from="." to="." method="turn_on"]\n'
        '[connection signal="changed" from="." to="." method="unknown_method"]\n')
    (root / "switch.gd").write_text("extends Node\nfunc turn_on():\n    pass # SECRET_LITERAL\n")


class EvidenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_host_parity_and_freshness(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            codex = bundle.build(None, work / "codex", universal=True)
            claude = claude_plugin.build(work / "market") / "traceribbon"
            self.assertIn(claude_plugin.GRAPH_TOOL, (claude / "skills/graph/SKILL.md").read_text())
            root = work / "Shop"
            fixture(root)

            async def roots(ctx):
                return types.ListRootsResult(roots=[types.Root(uri=root.as_uri())])

            def params(package):
                return StdioServerParameters(command=sys.executable, cwd=package,
                    args=["-I", "-B", "-u", str(package / "server.py")])

            async with (stdio_client(params(codex)) as a, ClientSession(*a) as left,
                        stdio_client(params(claude)) as b, ClientSession(*b, list_roots_callback=roots) as right):
                await left.initialize()
                await right.initialize()
                tools = [{t.name: t for t in (await client.list_tools()).tools} for client in (left, right)]
                self.assertEqual(tools[0]["graph_query"].inputSchema, tools[1]["graph_query"].inputSchema)
                self.assertNotIn("map_action", tools[1])
                self.assertEqual(tools[0]["map_action"].meta["ui"]["visibility"], ["app"])

                async def both(question, target, error=None, **extra):
                    payload = dict(question=question, target=target, **extra)
                    replies = []
                    for client in (left, right):
                        reply = await client.call_tool("graph_query", payload)
                        self.assertFalse(reply.meta or reply.structuredContent)
                        text = reply.content[0].text
                        self.assertEqual(bool(reply.isError), error is not None, text)
                        self.assertLessEqual(len(text.encode()), MAX_BYTES)
                        for marker in ("SECRET_LITERAL", "PRIVATE_ARGUMENT", "never execute", "token",
                                       "project_id", "snapshot_id", "expression", str(work)):
                            self.assertNotIn(marker, text)
                        replies.append(text)
                    self.assertEqual(*replies)
                    if error:
                        self.assertEqual(replies[0], error)
                        return
                    result = json.loads(replies[0])
                    self.assertEqual(result["evidence"], "static")
                    return result

                await both("callers", "price.fee", "open_map_first")
                self.assertFalse((root / ".flowpilot").exists())
                opened = await left.call_tool("open_map", {"workspace": str(root)})
                await both("callers", "price.fee", "open_map_first")
                private = opened.meta["explorer"]
                await left.call_tool("map_action", dict(token=private["token"], operation="initialize",
                                                         version={}, args={}))
                saved = root / ".flowpilot/project.json"
                before = saved.read_bytes()
                route = root / "app/api/items/route.ts"
                route.parent.mkdir(parents=True)
                route.write_text("export function GET(){}")
                client = root / "client.ts"
                client.write_text('fetch("/api/items"); fetch(dynamic); fetch("/SECRET_LITERAL")')
                routes = await both("routes", "client.ts")
                self.assertEqual({e["status"] for e in routes["links"]}, {"resolved","unresolved","candidate"})
                handler = await both("routes", "app/api/items/route.ts")
                self.assertTrue(handler["partial"])
                self.assertEqual(handler["coverage"]["uncertain_sites"],1)
                self.assertEqual(handler["links"][0]["receiver"]["role"], "handler")
                client.write_text('fetch("/api/items");\n'*13)
                first = await both("routes", "client.ts")
                page, rows = first, list(first["links"])
                while "next_offset" in page:
                    self.assertEqual(page["next_offset"], len(rows))
                    page = await both("routes", "client.ts", version=first["version"], offset=len(rows))
                    self.assertTrue(page["links"])
                    rows.extend(page["links"])
                self.assertEqual(len(rows), 26)
                self.assertEqual([e["line"] for e in rows if e["status"]=="candidate"], list(range(1,14)))
                await both("routes","client.ts","invalid_request",offset=12)
                for bad in (-1, True, 999):
                    await both("routes","client.ts","invalid_request",offset=bad,version=first["version"])
                client.write_text('const {fetch}=fake; fetch("/api/items")')
                await both("routes","client.ts","stale_snapshot",offset=12,version=first["version"])
                await both("routes", "client.ts", "stale_snapshot", version=routes["version"])
                self.assertEqual((await both("routes", "client.ts"))["links"][0]["status"], "unresolved")
                (root/"repeat.gd").write_text("signal tick\nfunc send():\n    pass\nfunc send():\n    pass\nfunc setup():\n    tick.connect(send)\n")
                self.assertEqual((await both("signals","repeat.gd"))["links"][0]["resolution"], "ambiguous")
                callers = await both("callers", "price.fee")
                site, = callers["links"]
                self.assertEqual((site["path"], site["line"], site["caller"]["name"]),
                                 ("shop.py", 2, "shop.checkout"))
                deps = await both("dependencies", "shop.checkout", version=callers["version"])
                self.assertEqual(deps["links"], [site])
                downstream = await both("impact", "price.fee")
                self.assertEqual([(i["depth"], i["line"]) for i in downstream["links"]], [(1, 2), (2, 3)])
                self.assertTrue((await both("impact", "price.fee", limit=1))["partial"])
                for symbol, status in (("dynamic", "unknown"), ("unresolved", "ambiguous")):
                    link, = (await both("dependencies", "shop." + symbol))["links"]
                    self.assertEqual(link["status"], status)
                    self.assertIsNone(link["callee"])
                await both("dependencies", "shop.duplicate", "ambiguous_symbol")
                signals = await both("signals", "res://Light.tscn")
                known, uncertain = signals["links"]
                self.assertEqual((known["path"], known["line"], known["signal"]), ("Light.tscn", 5, "pressed"))
                self.assertEqual(known["receiver"], dict(name="turn_on", path="switch.gd", line=2))
                self.assertEqual(uncertain["status"], "unknown")
                self.assertEqual((await both("signals", "switch.gd"))["links"], [known])
                for fields in ({"source": True}, {"values": True}, {"workspace": str(work)},
                               {"operation": "run"}, {"limit": LIMIT + 1}, {"limit": True}):
                    await both("callers", "price.fee", "invalid_request", **fields)
                await both("run", "price.fee", "invalid_request")
                await both("signals", "../other.gd", "unknown_godot_file")
                (root / "switch.gd").write_text("extends Node\n")
                await both("signals", "Light.tscn", "stale_snapshot", version=signals["version"])
                self.assertEqual((await both("signals", "Light.tscn"))["links"][0]["status"], "unknown")
                (root / "price.py").write_text("def fee(): return 10\n")
                await both("callers", "price.fee", "source_changed")
                self.assertEqual(saved.read_bytes(), before)
                refreshed = await left.call_tool("open_map", {"workspace": str(root)})
                self.assertFalse(refreshed.isError)
                await both("callers", "price.fee", "stale_snapshot", version=callers["version"])
                self.assertNotEqual((await both("callers", "price.fee"))["version"], callers["version"])

    def test_limit_and_workspace_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            sessions = WorkspaceSessions(work / "package")
            self.addCleanup(sessions.shutdown)
            args = dict(question="callers", target="price.fee")
            for name in ("One", "Two"):
                folder = work / name
                fixture(folder)
                (folder / "users.py").write_text("from price import fee\n" + "fee()\n" * 50)
                Project(folder).refresh()
                sessions.open({"workspace": str(folder)})
                result = json.loads(sessions.graph_query(args, host_root=str(folder)))
                self.assertEqual(len(result["links"]), LIMIT)
                self.assertTrue(result["partial"])
                if name == "One":
                    first = result["version"]
                else:
                    with self.assertRaisesRegex(MapError, "stale_snapshot"):
                        sessions.graph_query(dict(args, version=first), host_root=str(folder))
            with self.assertRaisesRegex(MapError, "select_one_workspace"):
                sessions.graph_query(args)
