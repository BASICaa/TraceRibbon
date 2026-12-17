import json
from xml.etree import ElementTree

from flowpilot_core.portable import detached, render
from pathlib import Path
import tempfile
import unittest

from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project
from flowpilot_core.store import MapError


class PortableTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "PRIVATE_PROJECT"
        self.root.mkdir()
        self.file = self.root / "PRIVATE_PATH.py"
        self.file.write_text('def fee(x): return "PRIVATE_SOURCE"\ndef HIDDEN_NODE(): pass')
        doc, _ = Project(self.root).refresh()
        self.app = Explorer(self.root, doc["project_id"])
        self.app.refresh()
        ids = [self.app.search(q)["items"][0]["id"] for q in ["fee", "HIDDEN_NODE"]]
        self.words = dict(title="Fee rule", claim="Look at the amount.", why="Check the caller.")
        tour = self.act("walk", command="create", ids=ids[:1], question="Why a fee?",
                        audience="Developer", note="PRIVATE_NOTE", **self.words)["tour"]
        self.args = dict(route_id=tour["id"], selected=[tour["current"]])
        self.hidden = self.act("walk", command="add", route_id=tour["id"], ids=ids[1:],
                               title="PRIVATE_TITLE", claim="PRIVATE_CLAIM", why="PRIVATE_WHY")["tour"]["current"]

    def act(self, op, **args):
        return self.app.action(op, self.app.version, args)

    def download(self, kind):
        review = self.act("share", **self.args, kind=kind)
        return self.act("share", **self.args, kind=kind, approval=review["approval"])["content"]

    def test_portable_hidden_data_in_all_formats(self):
        # Synthetic future data on the selected stop, never part of the release schema.
        from copy import deepcopy
        work = deepcopy(self.app.doc["work"])
        stop = work[self.args["route_id"]]["stops"][0]
        stop.update(runtime={"locals": {"value": "RUNTIME_SENTINEL"}},
                    command="COMMAND_SENTINEL", path="ABSOLUTE_SENTINEL",
                    extra={"credential": "CREDENTIAL_SENTINEL"})
        self.app._bind(self.app.project.store.commit(self.app.doc, work=work))
        for kind in ("html", "svg", "flowpilot"):
            raw = self.download(kind).encode()
            self.assertIn(b"Fee rule", raw)
            for marker in (b"PRIVATE_", b"HIDDEN_NODE", b"_SENTINEL", b"map_action",
                           self.app.expected.encode(), self.app.version["snapshot_id"].encode()):
                self.assertNotIn(marker, raw)

    def test_resource_graph_never_enters_exports(self):
        (self.root / ".env").write_text("PRIVATE_MODE=PRIVATE_SECRET")
        (self.root / "shop.js").write_text(
            'import lib from "private-package"; function run(){return process.env.PRIVATE_MODE || "PRIVATE_SECRET"}')
        (self.root / "package.json").write_text('{"dependencies":{"private-package":"^3.7.8"}}')
        (self.root / "logo_PRIVATE.svg").write_text(
            '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="#bc2323"/></svg>')
        (self.root / "token.css").write_text(":root {--PRIVATE_COLOR:#234321}")
        menu = self.act("web", catalog="")
        self.assertEqual(len(menu["resources"]), 4)
        for key in menu["resources"]:
            page = self.act("web", key=key["id"])
            self.assertNotIn("PRIVATE_SECRET", json.dumps(page))
            if key["type"] == "image":
                self.assertIn("shapes", page["preview"])
        for kind in ("html", "svg", "flowpilot"):
            raw = self.download(kind)
            for marker in ("PRIVATE", "private-package", "3.7.8", "#bc2323", "shop.js", "token.css",
                           "package.json", menu["revision"]):
                self.assertNotIn(marker, raw)
        self.assertNotIn("PRIVATE_MODE", json.dumps(self.app.project.read()))

    def test_portable_subset(self):
        before = self.app.project.read()
        content = self.download("html")
        self.assertIn("Fee rule", content)
        for marker in ["PRIVATE_", "HIDDEN_NODE", self.app.expected, self.args["route_id"],
                       self.args["selected"][0], self.app.version["snapshot_id"], "map_action", "fetch("]:
            self.assertNotIn(marker, content)
        self.assertEqual(before, self.app.project.read())

    def test_portable_approval(self):
        token = self.act("share", **self.args)["approval"]
        for ids in [[], ["bad"], [self.hidden], self.args["selected"] * 2]:
            with self.assertRaises(MapError):
                self.act("share", route_id=self.args["route_id"], selected=ids, approval=token)
        self.act("share", **self.args, approval=token)
        with self.assertRaises(MapError):
            self.act("share", **self.args, approval=token)
        token = self.act("share", **self.args)["approval"]
        self.file.write_text("def fee(x): return 100")
        with self.assertRaisesRegex(MapError, "source_changed"):
            self.act("share", **self.args, approval=token)
        self.app.refresh()
        with self.assertRaisesRegex(MapError, "review_required"):
            self.act("share", **self.args)

    def test_portable_text(self):
        args = dict(route_id=self.args["route_id"])
        self.act("walk", command="go", **args, stop=self.args["selected"][0])
        for claim in [r"C:\Users\private", "api_key=SECRET_VALUE", "/home/user/code", "token: opaque"]:
            self.act("walk", command="edit", **args, **dict(self.words, claim=claim), note="")
            with self.assertRaisesRegex(MapError, "sensitive_text"):
                self.act("share", **self.args)
        literal = "</script><script>alert(12)</script>"
        self.act("walk", command="edit", **args, **dict(self.words, claim=literal), note="")
        content = self.download("html")
        self.assertNotIn(literal, content)
        payload = content.split('id="data">')[1].split("</script>")[0]
        self.assertEqual(json.loads(payload)["stops"][0]["claim"], literal)

    def test_detached_snapshot(self):
        before = self.app.project.read()
        content = self.download("flowpilot")
        self.assertNotIn("PRIVATE_", content)
        doc = detached(content.encode())
        doc["stops"][0]["claim"] = "Updated without a project."
        roundtrip = detached(render(doc, "flowpilot").encode())
        self.assertIn("Updated without a project.", render(roundtrip, "html"))
        self.assertEqual(self.app.project.read(), before)
        for raw in [b"{}", b"\xff", b" " * 512001, json.dumps(dict(doc, format="new")).encode(),
                    json.dumps(dict(doc, root="elsewhere")).encode(),
                    json.dumps(dict(doc, stops=[dict(doc["stops"][0], note="secret")])).encode()]:
            with self.assertRaises(MapError):
                detached(raw)

    def test_detached_svg(self):
        review = self.act("share", **self.args, kind="svg")
        self.assertEqual(review["inventory"], [{"title":"Fee rule", "name":"fee", "line":1}])
        with self.assertRaises(MapError):
            self.act("share", **self.args, kind="html", approval=review["approval"])
        content = self.download("svg")
        self.assertNotIn("PRIVATE_", content)
        self.assertNotIn("Look at the amount.", content)
        doc = detached(self.download("flowpilot").encode())
        doc["stops"][0]["title"] = '<script>alert(1)</script> & "abc"'
        root = ElementTree.fromstring(render(doc, "svg"))
        self.assertFalse(any(e.tag.endswith("script") for e in root.iter()))
        self.assertIn("alert(1)", "".join(root.itertext()))
