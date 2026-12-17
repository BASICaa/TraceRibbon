import json
import shutil
import tempfile
import unittest
from pathlib import Path

from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project
from flowpilot_core.store import MapError


class WalkthroughTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "shop"
        shutil.copytree(Path(__file__).resolve().parents[1] / "study/fixtures/delivery", self.root)
        doc, _ = Project(self.root).refresh()
        self.app = Explorer(self.root, doc["project_id"])
        self.app.refresh()
        self.rule, self.other, self.caller = [
            self.app.search(name)["items"][0]["id"]
            for name in ("parcel.fee", "parking.fee", "orders.checkout")]
        self.setup = dict(question="Why a fee?", audience="New developer")
        self.words = dict(title="Boundary", claim="Check the minimum", why="Follow the amount")

    def walk(self, command, **args):
        return self.app.action("walk", self.app.version, dict(command=command, **args))

    def manual(self):
        return self.walk("create", ids=[self.rule], **self.setup, **self.words,
                         note="PRIVATE")["tour"]["id"]

    def test_recorded_stops_commit_together(self):
        before = self.app.project.read()
        one = dict(self.words, id=self.caller, offset=1)
        two = dict(self.words, id=self.rule, offset=None)
        for steps in ([], [one] * 25, [one, dict(two, id="unknown")], [one, dict(two, offset=True)],
                      [one, dict(two, offset=99)], [one, dict(two, trace="PRIVATE")]):
            with self.assertRaises(MapError):
                self.walk("record", steps=steps, **self.setup)
            self.assertEqual(self.app.project.read(), before)
        result = self.walk("record", steps=[one, two, one], **self.setup)
        self.assertEqual(result["map"]["version"]["revision"], before["revision"] + 1)
        key = result["tour"]["id"]
        self.app = Explorer(self.root, self.app.expected)
        self.app.refresh()
        route = self.walk("open", route_id=key)["tour"]
        self.assertEqual([s["anchors"][0] for s in route["stops"]], [self.caller, self.rule, self.caller])
        self.assertEqual(route["stops"][0]["highlight"], 1)
        self.assertNotIn("highlight", json.dumps(self.walk("reader", route_id=key)))
        file = self.root / "orders.py"
        file.write_text(file.read_text().replace("subtotal - credit", "subtotal + credit"))
        with self.assertRaises(MapError):
            self.walk("record", steps=[one], **self.setup)
        self.assertEqual(len(self.app.refresh()["routes"]), 1)
        self.assertNotIn("highlight", self.walk("open", route_id=key)["tour"]["stops"][0])

    def test_ordered_codex_path(self):
        path = dict(source=self.caller, target=self.rule, choice=0)
        ids = [self.caller, self.rule]
        for invalid in [ids[::-1], [self.caller, self.other], [self.caller]]:
            with self.assertRaises(MapError):
                self.walk("prompt", path=path, ids=invalid, **self.setup)
        ticket = self.walk("prompt", path=path, ids=ids, **self.setup)["ticket"]
        self.walk("authorize", ticket=ticket)
        proposal = [dict(self.words, source=i) for i in [1, 2]]
        with self.assertRaises(MapError):
            self.app.propose(ticket, proposal[::-1])
        self.app.propose(ticket, proposal)
        self.assertFalse(self.app.summary()["routes"])
        self.assertEqual(len(self.walk("accept", ticket=ticket)["tour"]["stops"]), 2)

    def test_manual(self):
        key = self.manual()
        route = self.walk("add", route_id=key, ids=[self.other], **self.words)["tour"]
        current = route["current"]
        self.walk("earlier", route_id=key)
        self.app = Explorer(self.root, self.app.expected)
        self.assertEqual(self.app.refresh()["routes"][0]["position"], 1)
        self.assertEqual(self.walk("undo", route_id=key)["tour"], route)
        self.walk("pin", route_id=key)
        split = self.walk("split", route_id=key)["tour"]
        self.assertEqual(len(split["stops"]), 3)
        self.assertFalse(split["stops"][-1]["pinned"])
        self.assertEqual(self.walk("remove", route_id=key)["tour"]["current"], current)
        reader = self.walk("reader", route_id=key)
        for marker in ["PRIVATE", "note", "anchors", "undo", "return 0"]:
            self.assertNotIn(marker, json.dumps(reader))

    def test_draft(self):
        before = self.app.project.read()
        preview = self.walk("prompt", ids=[self.rule], **self.setup)
        ticket = preview["ticket"]
        valid = [dict(source=1, **self.words)]
        with self.assertRaises(MapError):
            self.app.propose(ticket, valid)
        self.assertEqual(self.walk("authorize", ticket=ticket)["message"], preview["message"])
        for bad in [2, True, 0, "external", -1]:
            with self.assertRaises(MapError):
                self.app.propose(ticket, [dict(source=bad, **self.words)])
        self.app.propose(ticket, valid)
        with self.assertRaises(MapError):
            self.app.propose(ticket, valid)
        self.assertEqual(self.walk("check", ticket=ticket)["draft"]["stops"][0]["origin"], "suggestion")
        self.assertEqual(self.app.project.read(), before)
        route = self.walk("accept", ticket=ticket)["tour"]
        self.assertEqual(route["stops"][0]["claim"], self.words["claim"])
        with self.assertRaises(MapError):
            self.walk("accept", ticket=ticket)

    def test_one_replacement(self):
        key = self.manual()
        preview = self.walk("prompt", route_id=key)
        self.assertNotIn("PRIVATE", preview["message"])
        args = dict(route_id=key, ticket=preview["ticket"])
        self.walk("authorize", **args)
        new = [dict(self.words, claim="Revision", source=1)]
        with self.assertRaises(MapError):
            self.app.propose(args["ticket"], new * 2)
        self.app.propose(args["ticket"], new)
        self.assertNotIn("Revision", json.dumps(self.app.project.read()))
        saved = self.walk("accept", **args)["tour"]["stops"][0]
        self.assertEqual((saved["claim"], saved["note"]), ("Revision", "PRIVATE"))
        self.assertEqual(self.walk("undo", route_id=key)["tour"]["stops"][0]["claim"], self.words["claim"])

    def test_expired_or_changed(self):
        ticket = self.walk("prompt", ids=[self.rule], **self.setup)["ticket"]
        self.walk("authorize", ticket=ticket)
        self.app.pending["expiry"] = 0
        with self.assertRaises(MapError):
            self.app.propose(ticket, [dict(source=1, **self.words)])
        ticket = self.walk("prompt", ids=[self.rule], **self.setup)["ticket"]
        (self.root / "parcel.py").write_text("def fee(x): return x")
        with self.assertRaises(MapError):
            self.walk("authorize", ticket=ticket)
        self.app.refresh()
        with self.assertRaises(MapError):
            self.walk("authorize", ticket=ticket)

    def test_change_targets_dependents_only(self):
        key = self.manual()
        self.walk("add", route_id=key, ids=[self.caller], **self.words)
        self.walk("add", route_id=key, ids=[self.other, self.rule], **self.words)
        self.walk("add", route_id=key, ids=[self.other], **self.words, note="unrelated")
        rule = self.root / "parcel.py"
        rule.write_text("\n\n" + rule.read_text())
        self.assertEqual(self.app.refresh()["routes"][0]["reviews"], 0)
        rule.write_text(rule.read_text().replace("50", "75"))
        self.assertEqual(self.app.refresh()["routes"][0]["reviews"], 3)
        tour = self.walk("open", route_id=key)["tour"]
        one, caller, linked, unrelated = tour["stops"]
        self.assertEqual(one["note"], "PRIVATE")
        self.assertEqual(caller["status"], "needs_review")
        self.assertEqual([r["changed"] for r in linked["references"]], [False, True])
        self.assertEqual((unrelated["status"], unrelated["note"]), ("current", "unrelated"))
        self.walk("go", route_id=key, stop=one["id"])
        self.walk("edit", route_id=key, **self.words, note="PRIVATE")
        with self.assertRaisesRegex(MapError, "review_required"):
            self.walk("reader", route_id=key)
        updated = self.walk("repair", route_id=key)["tour"]
        self.assertEqual(updated["stops"][0]["status"], "current")
        restored = self.walk("undo", route_id=key)["tour"]
        self.assertEqual(restored["stops"][0]["status"], "needs_review")
        self.assertEqual(restored["stops"][0]["note"], "PRIVATE")

    def test_repair_multiple_missing_sources(self):
        key = self.walk("create", ids=[self.rule, self.other], **self.setup, **self.words)["tour"]["id"]
        for file in ("parcel", "parking"):
            (self.root / (file + ".py")).rename(self.root / ("new_" + file + ".py"))
        self.app.refresh()
        for old, label, expected in [(self.rule, "new_parcel.fee", "missing"),
                                     (self.other, "new_parking.fee", "needs_review")]:
            new = self.app.search(label)["items"][0]["id"]
            tour = self.walk("repair", route_id=key, replace=old, with_id=new)["tour"]
            self.assertEqual(tour["stops"][0]["status"], expected)
        self.assertEqual(self.walk("repair", route_id=key)["tour"]["stops"][0]["status"], "current")

    def test_lost_reference_needs_explicit_relink(self):
        key = self.manual()
        (self.root / "parcel.py").rename(self.root / "renamed.py")
        self.app.refresh()
        old = self.walk("open", route_id=key)["tour"]["stops"][0]
        self.assertEqual((old["status"], old["anchors"]), ("missing", [self.rule]))
        with self.assertRaises(MapError):
            self.walk("repair", route_id=key)
        new = self.app.search("renamed.fee")["items"][0]["id"]
        result = self.walk("repair", route_id=key, replace=self.rule, with_id=new)["tour"]
        stop = result["stops"][0]
        self.assertEqual((stop["anchors"], stop["note"], stop["claim"]), ([new], "PRIVATE", old["claim"]))
        self.assertEqual(self.walk("undo", route_id=key)["tour"]["stops"][0]["status"], "missing")
