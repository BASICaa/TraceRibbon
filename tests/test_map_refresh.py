import ast
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flowpilot_core import analysis
from flowpilot_core.project import Project
from flowpilot_core.store import MapError

FIXTURES = Path(__file__).resolve().parents[1] / "study/fixtures"


def symbol(document, name):
    key, = [s["id"] for f in document["index"]["files"].values() for s in f["symbols"]
            if s["name"] == name]
    return key


class RefreshTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for path in FIXTURES.rglob("*.py"):
            shutil.copyfile(path, self.root / path.name)
        self.project = Project(self.root)
        self.rule = self.root / "parcel.py"

    def test_actual_parser_reuse(self):
        parse = ast.parse
        with patch.object(analysis.ast, "parse", wraps=parse) as spy:
            first, stats = self.project.refresh()
            self.assertEqual((stats["parsed"], spy.call_count), (6, 6))
            self.assertEqual(len(first["index"]["calls"]), 6)
            caller = symbol(first, "orders.checkout")
            second, note = self.project.save_reference(first, "note", symbol(first, "parking.fee"), "private")
            second, stop = self.project.save_reference(second, "stop", caller, "Free at 50")
            before = self.project.store.primary.stat()
            spy.reset_mock()
            again, stats = Project(self.root).refresh()
            self.assertEqual((stats["parsed"], spy.call_count, stats["reused"]), (0, 0, 6))
            self.assertEqual(again, second)
            self.assertTrue(os.path.samestat(before, self.project.store.primary.stat()))
            self.rule.write_bytes(self.rule.read_bytes().replace(b"50", b"60"))
            spy.reset_mock()
            changed, stats = Project(self.root).refresh()
            self.assertEqual((stats["parsed"], spy.call_count, stats["reused"]), (1, 1, 5))
            self.assertEqual(stats["changed"], ["parcel.py"])
            self.assertEqual(spy.call_args.kwargs["filename"], "parcel.py")
            self.assertEqual(changed["project_id"], first["project_id"])
            self.assertNotEqual(changed["index"]["snapshot_id"], first["index"]["snapshot_id"])
            self.assertEqual(symbol(changed, "orders.checkout"), caller)
            self.assertEqual(changed["work"][note], second["work"][note])
            self.assertEqual(changed["work"][stop]["text"], "Free at 50")
            self.assertEqual(changed["work"][stop]["status"], "needs_review")
            self.assertGreaterEqual(stats["revisited"], 2)

    def test_removed_and_invalid(self):
        old, _ = self.project.refresh()
        target = symbol(old, "parcel.fee")
        old, pinned = self.project.save_reference(old, "pin", target)
        old, note = self.project.save_reference(old, "note", target, "مهم")
        old, stop = self.project.save_reference(old, "stop", symbol(old, "orders.checkout"), "caption")
        saved = self.rule.read_bytes()
        self.rule.unlink()
        doc, changes = self.project.refresh()
        self.assertEqual(changes["removed"], ["parcel.py"])
        self.assertEqual(changes["parsed"], 0)
        self.assertEqual(doc["work"][pinned]["status"], "missing")
        self.assertEqual(doc["work"][note]["text"], "مهم")
        self.assertEqual(doc["work"][stop]["status"], "needs_review")
        self.assertFalse(any(c["target"] == target for c in doc["index"]["calls"]))
        self.rule.write_bytes(b"def fee(")
        partial, _ = self.project.refresh()
        failed = partial["index"]["files"]["parcel.py"]
        self.assertEqual(failed["diagnostic"]["reason"], "SyntaxError")
        self.assertEqual(failed["symbols"], [])
        self.assertEqual(self.project.refresh()[1]["parsed"], 0)
        self.rule.write_bytes(saved)
        restored, _ = self.project.refresh()
        self.assertEqual(restored["work"][pinned]["status"], "needs_review")
        self.assertEqual(restored["work"][note]["text"], "مهم")
        self.assertEqual(restored["work"][stop]["status"], "needs_review")
        reviewed, _ = self.project.save_reference(restored, "stop", symbol(old, "orders.checkout"),
                                                   "confirmed", key=stop)
        self.assertEqual(reviewed["work"][stop]["status"], "current")

    def test_shift_move_duplicate_and_review(self):
        old, _ = self.project.refresh()
        target = symbol(old, "parcel.fee")
        old, key = self.project.save_reference(old, "explanation", target, "Rule")
        body = self.rule.read_bytes()
        self.rule.write_bytes(b"\n\n" + body)
        shifted, _ = self.project.refresh()
        self.assertEqual(symbol(shifted, "parcel.fee"), target)
        self.assertEqual(shifted["work"][key]["status"], "current")
        self.rule.write_bytes(body + b"\n" + body)
        repeated, _ = self.project.refresh()
        self.assertEqual(repeated["work"][key]["status"], "ambiguous")
        self.assertEqual(sum(c["status"] == "ambiguous" for c in repeated["index"]["calls"]), 2)
        with self.assertRaisesRegex(MapError, "ambiguous_symbol"):
            self.project.save_reference(repeated, "pin", target)
        self.rule.write_bytes(body)
        self.rule.rename(self.root / "shipped.py")
        moved, _ = self.project.refresh()
        self.assertEqual(moved["work"][key]["anchors"], [target])
        self.assertIn(symbol(moved, "shipped.fee"), moved["work"][key]["suggestions"])
        self.assertEqual(moved["work"][key]["status"], "missing")

    def test_repair_keeps_edited_text_and_support(self):
        old, _ = self.project.refresh()
        target, caller = symbol(old, "parcel.fee"), symbol(old, "orders.checkout")
        old, key = self.project.save_reference(old, "stop", target, "My caption", supports=[caller])
        self.rule.rename(self.root / "shipped.py")
        moved, _ = self.project.refresh()
        new_id = symbol(moved, "shipped.fee")
        repaired, _ = self.project.save_reference(moved, "stop", new_id, key=key)
        self.assertEqual(repaired["work"][key]["text"], "My caption")
        self.assertEqual(repaired["work"][key]["anchors"], [new_id, caller])
        self.assertEqual(repaired["work"][key]["status"], "current")
        cleared, _ = self.project.save_reference(repaired, "stop", new_id, "", key=key)
        self.assertEqual(cleared["work"][key]["text"], "")

    def test_alias_change_and_analyzer_version(self):
        initial, _ = self.project.refresh()
        orders = self.root / "orders.py"
        orders.write_bytes(orders.read_bytes().replace(b"from parcel", b"from parking"))
        changed, stats = self.project.refresh()
        self.assertEqual(stats["parsed"], 1)
        self.assertEqual(sum(c["target"] == symbol(initial, "parking.fee")
                             for c in changed["index"]["calls"]), 2)
        with patch.object(analysis, "ANALYZER", "different"):
            rebuilt, stats = self.project.refresh()
            self.assertEqual(stats["parsed"], 6)
            self.assertEqual(self.project.refresh()[1]["parsed"], 0)
        self.assertNotEqual(rebuilt["index"]["snapshot_id"], changed["index"]["snapshot_id"])

    def test_no_execution_or_unrelated_writes(self):
        marker = self.root / "executed"
        sentinel = self.root / "debug" / "keep.txt"
        sentinel.parent.mkdir()
        sentinel.write_bytes(b"unchanged")
        for folder in [".flowpilot_vault", ".venv", "build", "__pycache__", "dist"]:
            path = self.root / folder
            path.mkdir()
            (path / "untouched.py").write_bytes(b"raise RuntimeError")
        (self.root / "entry.py").write_text(f"open({str(marker)!r},'w')\n", encoding="utf-8")
        doc, stats = self.project.refresh()
        self.assertEqual(len(doc["index"]["files"]), 7)
        self.assertFalse(marker.exists())
        self.assertEqual(sentinel.read_bytes(), b"unchanged")
        self.assertFalse((self.root / ".gitignore").exists())
        self.assertEqual(stats["parsed"], 7)
        self.assertNotIn(str(marker), self.project.store.primary.read_text())

    def test_publication_rechecks_source_and_revision(self):
        old, _ = self.project.refresh()
        old, _ = self.project.save_reference(old, "note", symbol(old, "parcel.fee"), "saved")
        self.rule.write_bytes(b"def fee(amount): return 9")
        with self.assertRaisesRegex(MapError, "source_changed"):
            self.project.save_reference(old, "pin", symbol(old, "parcel.fee"))
        resolve = analysis.resolve

        def edit_during_build(files, **options):
            self.rule.write_bytes(b"def fee(amount): return 11")
            return resolve(files, **options)

        with patch.object(analysis, "resolve", side_effect=edit_during_build):
            with self.assertRaisesRegex(MapError, "source_changed"):
                self.project.refresh()
        self.assertEqual(self.project.read(), old)
        new, _ = self.project.refresh()
        with self.assertRaisesRegex(MapError, "revision_conflict"):
            self.project.save_reference(old, "note", symbol(old, "parcel.fee"), "lost update")
        self.assertEqual(self.project.read(), new)

    def test_unsafe_or_incomplete_scans(self):
        extra = self.root / "linked.py"
        os.link(self.rule, extra)
        with patch("flowpilot_core.project.FILE_LIMIT", 56):
            partial, _ = self.project.refresh()
            self.assertIn("linked.py", partial["index"]["skipped"])
            self.assertIn("orders.py", partial["index"]["skipped"])
        extra.unlink()
        previous, _ = self.project.refresh()
        self.assertEqual(len(previous["index"]["files"]), 6)
        with patch("flowpilot_core.project.FILE_LIMIT", 12):
            with self.assertRaisesRegex(MapError, "incomplete_scan"):
                self.project.refresh()
        with patch("flowpilot_core.project.os.scandir", side_effect=PermissionError):
            with self.assertRaisesRegex(MapError, "incomplete_scan"):
                self.project.refresh()
        self.assertEqual(self.project.read(), previous)
