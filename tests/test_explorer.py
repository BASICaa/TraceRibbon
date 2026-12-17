import shutil
import tempfile
import unittest
from pathlib import Path

from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project
from flowpilot_core.store import MapError

BASE = Path(__file__).resolve().parents[1]


class ExplorerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "shop"
        shutil.copytree(BASE / "study/fixtures/delivery", self.root)
        doc, _ = Project(self.root).refresh()
        self.app = Explorer(self.root, doc["project_id"])
        self.app.refresh()

    def act(self, op, **args):
        return self.app.action(op, self.app.version, args)

    def find(self, name):
        return next(s["id"] for s in self.act("search", query=name)["items"] if s["name"] == name)

    def test_inspection(self):
        self.assertEqual(self.act("search", query="fee")["total"], 2)
        item = self.act("inspect", symbol_id=self.find("orders.checkout"))
        self.assertIn("subtotal - credit", item["item"]["source"])
        self.assertEqual(item["links"][0]["peer"]["name"], "parcel.fee")
        self.assertEqual(item["links"][0]["line"], 7)
        unknown = self.act("inspect", symbol_id=self.find("orders.partner"))["links"][0]
        self.assertEqual(unknown["status"], "unknown")
        self.assertIsNone(unknown["peer"])

    def test_graph_edges(self):
        page = self.act("search")
        names = {s["id"]: s["name"] for s in page["items"]}
        edges = [(names[e["source"]], e["kind"], names[e["target"]]) for e in page["edges"]]
        self.assertIn(("orders", "defines", "orders.checkout"), edges)
        self.assertIn(("orders.checkout", "calls", "parcel.fee"), edges)
        self.assertEqual(len([e for e in edges if e[1] == "calls"]), 2)
        self.assertEqual(self.act("search", query="fee")["edges"], [])
        module = next(k for k, name in names.items() if name == "orders")
        self.assertEqual(len(self.act("inspect", symbol_id=module)["children"]), 3)
        (self.root / "loops.py").write_text("def rec(): rec(); rec()")
        self.app.refresh()
        rec = self.find("loops.rec")
        repeated = self.act("search", query="loops.rec")["edges"]
        self.assertEqual(repeated, [dict(source=rec, target=rec, kind="calls")])
        self.assertEqual(len(self.act("inspect", symbol_id=rec)["links"]), 2)

    def test_bad_ids_and_stale(self):
        with self.assertRaises(MapError):
            self.act("inspect", symbol_id="../outside")
        with self.assertRaisesRegex(MapError, "wrong_project"):
            self.app.action("search", {"project_id": "other"}, {})
        key = self.find("orders.checkout")
        (self.root / "parcel.py").write_bytes(b"def fee(x): pass")
        with self.assertRaisesRegex(MapError, "stale_snapshot"):
            self.act("inspect", symbol_id=key)

    def test_depth_cycle_and_pins(self):
        (self.root / "cycle.py").write_text("def one(): two()\ndef two(): three()\ndef three(): one()")
        self.app.refresh()
        a, b, c = [self.find("cycle." + name) for name in ("one", "two", "three")]
        near = self.act("impact", symbol_id=a, depth=1)
        self.assertEqual([x["caller"]["id"] for x in near["paths"]], [c])
        self.assertTrue(near["limited"])
        far = self.act("impact", symbol_id=a, depth=3)
        self.assertEqual([x["caller"]["id"] for x in far["paths"]], [c, b])
        self.assertFalse(far["limited"])
        self.act("pin", symbol_id=b)
        self.act("pin", symbol_id=a)
        reopened = Explorer(self.root, self.app.expected)
        self.assertEqual([p["id"] for p in reopened.refresh()["pins"]], [b, a])
        (self.root / "cycle.py").unlink()
        pins = self.app.refresh()["pins"]
        self.assertTrue(all(p["status"] == "missing" for p in pins))
        self.assertEqual(len(self.act("unpin", key=pins[0]["key"])["pins"]), 1)

    def test_preview_and_author_boundary(self):
        target = self.find("parcel.fee")
        other = self.find("parking.fee")
        self.act("save", kind="explanation", ids=[target], text="PRIVATE_MARKER")
        text = self.act("preview", ids=[target], question="Why?")["message"]
        self.assertIn("parcel.fee", text)
        self.assertNotIn("parking", text)
        self.assertNotIn("PRIVATE_MARKER", text)
        with self.assertRaises(MapError):
            self.act("save", kind="verified_run", ids=[target], text="unsupported")
        with self.assertRaises(MapError):
            self.act("preview", ids=[target, other], question="more")
        for key in [target, other]:
            self.act("pin", symbol_id=key)
        self.act("save", kind="feature", ids=[target, other], text="Charging")
        self.assertEqual(self.act("search", query="charging")["total"], 2)
        reopened = Explorer(self.root, self.app.expected)
        reopened.refresh()
        note, = reopened.inspect(target)["explanations"]
        self.assertEqual(note["text"], "PRIVATE_MARKER")
        with self.assertRaises(MapError):
            self.act("save", kind="explanation", ids=[other], text="retarget", key=note["key"])
        (self.root / "parcel.py").write_text("def fee(v): return v")
        with self.assertRaisesRegex(MapError, "stale_snapshot"):
            self.act("preview", ids=[target], question="Why?")
        self.app.refresh()
        self.assertEqual(self.app.inspect(target)["explanations"][0]["status"], "needs_review")

    def test_paged_sources_and_ambiguity(self):
        path = self.root / "many.py"
        path.write_text("".join(f"def item{i}(): pass\n" for i in range(70)) +
                        "def repeated(): pass\ndef repeated(): pass\ndef call(): repeated(); repeated()\n")
        self.app.refresh()
        self.assertEqual(len(self.act("search", query="item")["items"]), 24)
        self.assertEqual(len(self.act("search", query="item", offset=48)["items"]), 22)
        key = self.find("many.call")
        sites = self.act("inspect", symbol_id=key)["links"]
        self.assertEqual(len(sites), 2)
        self.assertEqual(len(sites[0]["candidates"]), 2)
        self.assertNotEqual(sites[0]["column"], sites[1]["column"])
        self.assertIsNone(sites[0]["peer"])
        module = next(s["id"] for s in self.app.symbols.values() if s["name"] == "many")
        self.assertTrue(self.act("inspect", symbol_id=module)["item"]["truncated"])
        with self.assertRaises(MapError):
            self.act("impact", symbol_id=module, depth=20)

    def test_foreign_root_and_old_revision(self):
        before = self.app.version
        target = self.find("parcel.fee")
        self.act("pin", symbol_id=target)
        with self.assertRaisesRegex(MapError, "stale_snapshot"):
            self.app.action("preview", before, {"ids": [target], "question": "Old?"})
        with self.assertRaisesRegex(MapError, "wrong_project"):
            Explorer(self.root, "foreign").refresh()
        with self.assertRaisesRegex(MapError, "invalid_scope"):
            self.act("preview", ids=[target, target], question="duplicate")
        self.assertEqual(len(self.app.refresh()["pins"]), 1)
