import json
import unittest
from pathlib import Path

from flowpilot_core.analysis import parse_file, resolve

ROOT = Path(__file__).resolve().parents[1]


def analyze(sources):
    files = {path: parse_file(path, source.encode()) for path, source in sources.items()}
    for record in files.values():
        if "diagnostic" in record:
            raise AssertionError(record["diagnostic"])
    names = {s["id"]: s["name"] for record in files.values() for s in record["symbols"]}
    return names, resolve(files)


class AnalysisTests(unittest.TestCase):
    def test_qualified_calls(self):
        paths = list((ROOT / "study/fixtures").rglob("*.py")) + [ROOT / "plugin/fixture/demo.py"]
        names, calls = analyze({p.name: p.read_text(encoding="utf-8") for p in paths})
        targets = {(names[c["source"]], c["line"], names[c["target"]])
                   for c in calls if c["target"]}
        self.assertEqual(targets, {
            ("orders.estimate", 4, "parcel.fee"), ("orders.checkout", 7, "parcel.fee"),
            ("points.offer", 4, "loyalty.bonus"), ("points.receipt", 7, "loyalty.bonus"),
            ("demo.prepare", 10, "demo.Cleaner.run"), ("demo.prepare", 10, "demo.Cleaner"),
        })
        dynamic = [c for c in calls if c["expression"] == "rule"]
        self.assertEqual(len(dynamic), 2)
        for site in dynamic:
            self.assertEqual(site["status"], "unknown")
            self.assertEqual(site["evidence"], "parameter")
            self.assertEqual(site["candidates"], [])

    def test_aliases_relative_and_repeat_sites(self):
        names, calls = analyze({
            "pkg/__init__.py": "",
            "pkg/lib.py": "def f(): pass\nclass Task:\n    def run(self): pass",
            "pkg/main.py": """from .lib import f as go, Task as Job
import pkg.lib as lib
from . import lib as other
async def work():
    go(); go()
    lib.f()
    other.f()
    Job().run()
    lib.Task().run()
"""
        })
        self.assertEqual([names.get(c["target"]) for c in calls], [
            "pkg.lib.f", "pkg.lib.f", "pkg.lib.f", "pkg.lib.f",
            "pkg.lib.Task.run", "pkg.lib.Task", "pkg.lib.Task.run", "pkg.lib.Task"])
        self.assertEqual([c["column"] for c in calls[:2]], [4, 10])
        self.assertTrue(all(c["evidence"] == "explicit import" for c in calls))

    def test_duplicate_shadow_and_uncertain(self):
        names, calls = analyze({"x.py": """def same(): pass
def same(): pass
def go(): pass
def listen(go):
    same()
    go()
    unknown.run()
    (lambda go: go())(go)
@wrap
def decorated(): pass
decorated()
"""})
        duplicate = calls[0]
        self.assertEqual(duplicate["status"], "ambiguous")
        self.assertEqual([names[k] for k in duplicate["candidates"]], ["x.same", "x.same"])
        self.assertTrue(all(c["target"] is None for c in calls))
        self.assertEqual(calls[1]["evidence"], "parameter")

    def test_nested_owners_and_shift(self):
        source = b"def work():\n    def inner(): pass\n    return inner('PRIVATE_LITERAL')\n"
        first = parse_file("Folder/App.py", source)
        shifted = parse_file("Folder/App.py", b"\n\n" + source)
        self.assertEqual([s["id"] for s in first["symbols"]], [s["id"] for s in shifted["symbols"]])
        self.assertEqual(first["symbols"][-1]["name"], "Folder.App.work.inner")
        self.assertEqual(shifted["symbols"][-1]["line"], 4)
        self.assertNotIn("PRIVATE_LITERAL", json.dumps(first))
        site, = resolve({"Folder/App.py": first})
        self.assertEqual(site["source"], first["symbols"][1]["id"])
        self.assertEqual(site["target"], first["symbols"][2]["id"])

    def test_partial_and_conditional(self):
        broken = parse_file("x.py", b"def invalid(")
        self.assertEqual(broken["symbols"], [])
        self.assertEqual(broken["diagnostic"]["line"], 1)
        _, calls = analyze({
            "lib.py": "def f(): pass",
            "x.py": "if cond:\n    from lib import f\nf()\n",
            "y.py": "from lib import f\nf = callback\nf()",
            "z.py": "from missing import f\nf()",
        })
        self.assertTrue(all(c["status"] == "unknown" for c in calls))

    def test_execution_order_and_rebinding(self):
        names, calls = analyze({
            "late.py": "f()\ndef f(): pass\n",
            "late_import.py": "go()\nfrom lib import f as go\n",
            "lib.py": "def f(): pass",
            "changed.py": "def f(): pass\ndef change():\n    global f\n    f = other\nchange()\nf()",
            "deferred.py": "def use(): return f()\ndef f(): pass\n",
            "outer.py": "def f(): pass\ndef outer():\n    def inner():\n        nonlocal g\n        g = f\n    def g(): pass\n    g()",
        })
        actual = {(c["path"], c["expression"]): (c["status"], names.get(c["target"]))
                  for c in calls}
        for path, expr in [("late.py", "f"), ("late_import.py", "go"),
                           ("changed.py", "f"), ("outer.py", "g")]:
            self.assertEqual(actual[(path, expr)], ("unknown", None))
        self.assertEqual(actual[("deferred.py", "f")], ("resolved", "deferred.f"))

    def test_annotation_and_default_sites(self):
        names, calls = analyze({"example.py": "def create(): pass\ndef use(x: create() = create()) -> create(): pass"})
        self.assertEqual(len(calls), 3)
        self.assertTrue(all(names[c["source"]] == "example" for c in calls))
        self.assertTrue(all(names[c["target"]] == "example.create" for c in calls))
