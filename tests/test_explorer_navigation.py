import json
import tempfile
import unittest
from pathlib import Path

from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project
from flowpilot_core.store import MapError


class NavigationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "shop"
        for folder in ("sales", "billing"):
            (self.root / folder).mkdir(parents=True)
        (self.root / "billing/rules.py").write_text("def fee(v): return v\n")
        (self.root / "sales/cart.py").write_text(
            "from billing.rules import fee\n" +
            "".join(f"def buy{i}(v): return fee(v)\n" for i in range(34)) +
            "def unknown(rule): return rule(3)\n")
        doc, _ = Project(self.root).refresh()
        self.app = Explorer(self.root, doc["project_id"])
        self.app.refresh()

    def act(self, op, **args):
        return self.app.action(op, self.app.version, args)

    def test_levels(self):
        for level in ("project", "files"):
            page = self.act("browse", level=level)
            self.assertEqual(len(page["items"]), 2)
            edge, = page["edges"]
            self.assertEqual(edge["count"], 34)
            args = {k: edge[k] for k in ("source", "target", "level")}
            first = self.act("bundle", **args)
            second = self.act("bundle", **args, offset=24)
            self.assertEqual([len(x["sites"]) for x in (first, second)], [24, 10])
            self.assertEqual(first["sites"][0]["line"], 2)
            self.assertEqual(second["sites"][-1]["line"], 35)
        group = self.act("browse", level="files", scope="folder:sales")
        page = self.act("browse", level="symbols", scope=group["items"][0]["id"])
        self.assertEqual((len(page["items"]), page["total"]), (24,35))
        self.assertEqual(page["edges"], [])
        with self.assertRaises(MapError):
            self.act("browse", level="files", scope="../other")
        with self.assertRaises(MapError):
            self.act("bundle", **args, offset=-1)

    def test_nested_areas(self):
        for folder in ("sales/checkout", "billing/checkout", "sales/components"):
            (self.root / folder).mkdir()
        (self.root / "sales/checkout/page.py").write_text(
            "from billing.rules import fee\nfrom sales.cart import buy0\n"
            "def view(v): return fee(v) + fee(v) + buy0(v)\n")
        (self.root / "billing/checkout/page.py").write_text("def other(): pass\n")
        (self.root / "sales/components/total.tsx").write_text("PRIVATE")
        self.app.refresh()

        def view(scope=None):
            data = self.act("browse", level="areas", scope=scope)
            return data, {i["path"]: i for i in data["items"]}

        root, folders = view()
        self.assertEqual(root["edges"][0]["count"], 36)
        self.assertEqual(folders["sales"]["internal"], 1)
        sales, rows = view(folders["sales"]["id"])
        checkout = rows["sales/checkout"]["id"]
        self.assertNotEqual(view(folders["billing"]["id"])[1]["billing/checkout"]["id"], checkout)
        nested, peers = view(checkout)
        self.assertEqual([x["name"] for x in nested["trail"]], ["sales", "checkout"])
        self.assertTrue(peers["billing"]["boundary"])
        self.assertTrue(peers["sales/cart.py"]["boundary"])
        self.assertFalse(peers["sales/checkout/page.py"]["boundary"])
        self.assertEqual(sorted(e["count"] for e in nested["edges"]), [1, 2])
        args = dict(level="areas", source=peers["sales/checkout/page.py"]["id"],
                    target=peers["billing"]["id"], scope=checkout)
        sites = self.act("bundle", **args)["sites"]
        self.assertEqual([site["line"] for site in sites], [3, 3])
        self.assertNotEqual(sites[0]["column"], sites[1]["column"])
        self.assertEqual(sites[0]["target"]["name"], "billing.rules.fee")
        with self.assertRaises(MapError):
            self.act("bundle", **dict(args, scope=None))
        with self.assertRaises(MapError):
            view("../sales")
        (self.root / "billing/rules.py").write_text("def fee(v): return 2\n")
        with self.assertRaisesRegex(MapError, "source_changed"):
            self.act("bundle", **args)

    def test_sites_outside_first_area_page(self):
        for i in range(25):
            d = self.root / ("ui" + str(i))
            d.mkdir()
            (d / "page.py").write_text("from billing.rules import fee\nfee(42)\n")
        self.app.refresh()
        view = self.act("browse", level="areas")
        self.assertEqual(view["bundles"], 26)
        self.assertLess(len(view["edges"]), view["bundles"])
        last = self.act("browse", level="area_links", offset=24)
        self.assertEqual(len(last["edges"]), 2)
        for link in last["edges"]:
            self.assertEqual(link["callee"], "billing")
            self.assertEqual(self.act("bundle", level="areas", source=link["source"],
                                      target=link["target"])["total"], 1)

    def test_area_resource_metadata_and_pages(self):
        before = self.app.version.copy()
        for folder in (".env", ".venv", "vendor", "node_modules", "dist", ".private"):
            (self.root / folder).mkdir()
            (self.root / folder / "secret.ts").write_text("PRIVATE")
        for name in ("theme.css", "logo.svg", "page.html", "component.tsx", "package.json",
                     ".env.local", "config.json", ".env.ts"):
            (self.root / name).write_text("PRIVATE")
        for i in range(25):
            (self.root / ("group" + str(i))).mkdir()
            (self.root / ("group" + str(i)) / "asset.png").write_bytes(b"PRIVATE")
        first = self.act("browse", level="areas")
        rest = self.act("browse", level="areas", offset=24)
        self.assertEqual((len(first["items"]), len(rest["items"])), (24, 4))
        all_items = first["items"] + rest["items"]
        self.assertEqual(len({n["id"] for n in all_items}), 28)
        root = next(n for n in all_items if not n["path"])
        files = self.act("browse", level="areas", scope=root["id"])
        self.assertEqual({n["resource"] for n in files["items"]},
                         {"CSS", "SVG", "HTML", "TSX", "Package manifest"})
        self.assertNotIn("PRIVATE", json.dumps(files))
        self.assertEqual(self.app.version, before)
        self.assertNotIn("component.tsx", json.dumps(self.app.doc))
        with self.assertRaises(MapError):
            self.act("inspect", symbol_id=files["items"][0]["id"])
        (self.root / "component.tsx").unlink()
        self.assertEqual(self.act("browse", level="areas", scope=root["id"])["total"], 4)

    def test_routes(self):
        (self.root / "choices.py").write_text(
            "def end(): pass\ndef a(): end()\ndef b(): end()\n"
            "def c(): a()\ndef start(rule): a(); b(); c(); rule(); start(rule)\n")
        self.app.refresh()
        def find(name):
            return self.app.search("choices."+name)["items"][0]["id"]
        start, end = find("start"), find("end")
        args = dict(source=start, target=end)
        first = self.act("route", **args)
        self.assertEqual(first["alternatives"], 3)
        paths = [self.act("route", **args, choice=i)["items"] for i in range(3)]
        self.assertEqual([len(p) for p in paths], [3,3,4])
        self.assertNotEqual(paths[0][1]["id"], paths[1][1]["id"])
        self.assertEqual(first["items"][0]["unknown"], 1)
        self.assertEqual(self.act("route", source=end, target=start)["reason"], "unconnected")
        ids = [s["id"] for s in paths[0]]
        message = self.act("preview", route=args, ids=ids, question="How?")["message"]
        self.assertIn("def start", message)
        hops = json.loads(message[message.index("{"):])["static_route"]
        self.assertEqual(len(hops), 2)
        self.assertEqual((hops[0]["file"], hops[0]["line"]), ("choices.py", 5))
        self.assertEqual(hops[0]["target"], hops[1]["caller"])
        with self.assertRaises(MapError):
            self.act("preview", route=args, ids=ids[::-1], question="How?")
        branches = self.act("branches", symbol_id=start, shown=[ids[1]])
        self.assertTrue(any(s["peer"] is None for s in branches["sites"]))
        focus = self.act("focus", symbol_id=start, direction="out", depth=2)
        self.assertIn(end, [s["id"] for s in focus["items"]])
        self.assertNotIn(end, [s["id"] for s in self.act("focus", symbol_id=start)["items"]])
        self.assertEqual(self.act("focus", symbol_id=end, direction="out")["total"], 1)
        with self.assertRaises(MapError):
            self.act("focus", symbol_id=start, depth=4)

    def test_cross_page(self):
        fee = self.app.search("billing.rules.fee")["items"][0]["id"]
        distant = self.app.search("sales.cart.buy33")["items"][0]["id"]
        self.assertEqual(self.act("route", source=distant, target=fee)["alternatives"], 1)
        focus = self.act("focus", symbol_id=fee, direction="in")
        self.assertEqual(focus["total"], 24)
        self.assertTrue(focus["limited"])

    def test_long_route_and_nested_folder(self):
        nested = self.root / "sales" / "api"
        nested.mkdir()
        (nested / "chain.py").write_text(
            "".join(f"def step{i}(): step{i+1}()\n" for i in range(24)) +
            "def step24(): pass\n")
        self.app.refresh()
        files = self.act("browse", level="files", scope="folder:sales")
        self.assertIn("sales/api/chain.py", [s["path"] for s in files["items"]])
        def step(i):
            return self.app.search(f"sales.api.chain.step{i}")["items"][0]["id"]
        self.assertEqual(self.act("route", source=step(0), target=step(24))["reason"], "too_long")
        self.assertEqual(self.act("route", source=step(1), target=step(24))["total"], 24)

    def test_flat_project_and_repeated_calls(self):
        (self.root / "top.py").write_text("def f(): pass\ndef g(): f(); f()\n")
        (self.root / "empty.py").write_text("# no definitions\n")
        self.app.refresh()
        files = self.act("browse", level="files", scope="folder:")
        empty = next(i["id"] for i in files["items"] if i["path"] == "empty.py")
        self.assertEqual(self.act("browse", level="symbols", scope=empty)["total"], 0)
        edge, = files["edges"]
        self.assertEqual(edge["count"], 2)
        sites = self.act("bundle", level="files", source=edge["source"], target=edge["target"])
        self.assertNotEqual(sites["sites"][0]["column"], sites["sites"][1]["column"])
