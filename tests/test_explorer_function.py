import json
import tempfile
import unittest
from pathlib import Path

from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project
from flowpilot_core.store import MapError


class FunctionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "shop"
        self.root.mkdir()
        self.path = self.root / "fees.py"
        self.path.write_text("def fee(amount: int = 0) -> int:\n    return 0 if amount >= 50 else 6\n")
        (self.root / "orders.py").write_text(
            "from fees import fee\n"
            "def quote(v, credit): return 'é', fee(v), fee(v - credit)\n"
            "def lookalike(fee): return fee(10)\n", encoding="utf-8")
        doc, _ = Project(self.root).refresh()
        self.app = Explorer(self.root, doc["project_id"])
        self.app.refresh()

    def key(self, name):
        return next(key for key, s in self.app.symbols.items() if s["name"] == name)

    def view(self, name="fees.fee"):
        return self.app.action("function", self.app.version, dict(symbol_id=self.key(name)))

    def test_origins_and_conditional_outputs(self):
        data = self.view()
        self.assertEqual(data["annotation"], "int")
        self.assertEqual([s["text"] for s in data["steps"]],
                         ["amount: int = 0", "amount >= 50", "0", "6"])
        self.assertEqual([s["branch"] for s in data["steps"]], [[], [], ["True"], ["False"]])
        self.assertEqual([s["line"] for s in data["steps"]], [1, 2, 2, 2])
        self.assertEqual([s["expression"] for s in data["callers"]], ["fee(v)", "fee(v - credit)"])
        quote = self.view("orders.quote")
        calls = [s for s in quote["steps"] if s["kind"] == "Call"]
        self.assertEqual([c["target"]["name"] for c in calls], ["fees.fee"] * 2)
        unknown = next(s for s in self.view("orders.lookalike")["steps"] if s["kind"] == "Call")
        self.assertEqual(unknown["status"], "unknown")
        self.assertIsNone(unknown["target"])

    def test_method_scopes_and_failure(self):
        self.path.write_text(
            "class Receipt:\n"
            "    async def run(self, items, /, *args, limit: int = 5, **kwargs):\n"
            "        'Compute a total.'\n"
            "        def hidden(): return never_called()\n"
            "        total = 0\n"
            "        for item in items:\n"
            "            if item < 0: raise ValueError(item)\n"
            "            total += item\n"
            "        self.total = total\n"
            "        return\n"
            "class Other:\n"
            "    def run(self): return 100\n")
        self.app.refresh()
        data = self.view("fees.Receipt.run")
        self.assertEqual(data["doc"], "Compute a total.")
        self.assertTrue(data["asynchronous"])
        self.assertNotIn("never_called", json.dumps(data["steps"]))
        self.assertNotIn("100", data["item"]["source"])
        self.assertEqual([s["text"] for s in data["steps"][:5]],
                         ["self", "items", "*args", "limit: int = 5", "**kwargs"])
        self.assertIn("Loop", [s["kind"] for s in data["steps"]])
        failure = next(s for s in data["steps"] if s["kind"] == "Raise")
        self.assertEqual((failure["branch"], failure["line"]), (["Each pass", "True"], 7))
        self.assertEqual(data["steps"][-2]["kind"], "Write")
        self.assertEqual(data["steps"][-1]["text"], "None")

    def test_nested_exception_paths_and_generator(self):
        self.path.write_text(
            "def read(v):\n"
            "    try:\n"
            "        match v:\n"
            "            case 1: yield v\n"
            "            case _: raise KeyError(v)\n"
            "    except KeyError: yield 0\n"
            "    finally: done()\n")
        self.app.refresh()
        data = self.view("fees.read")
        yields = [s for s in data["steps"] if s["kind"] == "Yield"]
        self.assertEqual([s["branch"] for s in yields], [["Try", "Case 1"], ["Except KeyError"]])
        self.assertEqual(data["steps"][-1]["branch"], ["Finally"])

    def test_freshness_limits_and_scope(self):
        with self.assertRaisesRegex(MapError, "invalid_scope"):
            self.view("fees")
        self.path.write_text("def fee(v):\n" + "    v += 1\n" * 300 + "    return v\n")
        with self.assertRaisesRegex(MapError, "stale_snapshot"):
            self.view()
        self.app.refresh()
        data = self.view()
        self.assertTrue(data["limited"] and data["item"]["truncated"])
        self.assertEqual(len(data["steps"]), 96)
        self.assertEqual(len(data["item"]["source"].splitlines()), 240)
        self.assertFalse(any(s["kind"] == "Fallthrough" for s in data["steps"]))

    def request(self, command, **args):
        return self.app.action("function_request", self.app.version, dict(command=command, **args))

    def test_scoped_suggestion_requires_approved_ticket_and_visible_lines(self):
        old = self.app.project.read()
        req = self.request("preview", symbol_id=self.key("fees.fee"))
        self.assertNotIn("quote", req["message"])
        ticket = req["ticket"]
        send = self.app.propose_function_summary
        with self.assertRaisesRegex(MapError, "expired_request"):
            send(ticket, "No approval", [1])
        self.assertEqual(self.request("authorize", ticket=ticket)["message"], req["message"])
        self.assertTrue(self.view()["waiting"])
        for bad in ([3], [True], [], "2", [1] * 9):
            with self.assertRaisesRegex(MapError, "invalid_citation"):
                send(ticket, "Unsupported", bad)
        send(ticket, "Possible fee", [2, 1, 2])
        self.assertEqual(self.view()["suggestion"], dict(text="Possible fee", lines=[1, 2]))
        self.assertIsNone(self.view("orders.quote")["suggestion"])
        self.assertEqual(old, self.app.project.read())
        with self.assertRaisesRegex(MapError, "expired_request"):
            send(ticket, "Second response", [1])
        self.path.write_text("def fee(v): return 3\n")
        self.app.refresh()
        self.assertIsNone(self.view()["suggestion"])

    def test_expiry_cancel_and_stale_request(self):
        preview = lambda: self.request("preview", symbol_id=self.key("fees.fee"))["ticket"]
        submit = self.app.propose_function_summary
        ticket = preview()
        self.request("discard", ticket=ticket)
        with self.assertRaisesRegex(MapError, "expired_request"):
            self.request("authorize", ticket=ticket)
        ticket = preview()
        self.request("authorize", ticket=ticket)
        self.app.function_ticket["expires"] = 0
        with self.assertRaisesRegex(MapError, "expired_request"):
            submit(ticket, "Late", [1])
        ticket = preview()
        self.request("authorize", ticket=ticket)
        self.path.write_text("def fee(v): return 3\n")
        with self.assertRaisesRegex(MapError, "source_changed"):
            submit(ticket, "Obsolete", [1])
        self.app.refresh()
        with self.assertRaisesRegex(MapError, "expired_request"):
            submit(ticket, "Obsolete", [1])

    def test_truncation_cannot_authorize_omitted_code(self):
        self.path.write_text("def fee(v):\n" + "    v += 1\n" * 70 + "    return v\n")
        self.app.refresh()
        req = self.request("preview", symbol_id=self.key("fees.fee"))
        self.assertNotIn("return v", req["message"])
        self.request("authorize", ticket=req["ticket"])
        with self.assertRaisesRegex(MapError, "invalid_citation"):
            self.app.propose_function_summary(req["ticket"], "Omitted evidence", [72])
