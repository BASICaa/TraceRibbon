"""Independent interpreter checks. Only the test harness runs, never the source fixture."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from flowpilot_core.project import Project
from flowpilot_core.store import _lock

ROOT = Path(__file__).resolve().parents[1]


class ProcessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "two visits"
        shutil.copytree(ROOT / "study/fixtures/delivery", self.root)
        self.project = Project(self.root)
        self.rule = self.root / "parcel.py"

    def cli(self, command, *args, error=None):
        proc = subprocess.run([sys.executable, "-B", "-m", "flowpilot_core", command,
                               str(self.root), *args], cwd=ROOT, capture_output=True,
                              text=True, timeout=20)
        self.assertEqual(proc.returncode, 2 if error else 0, proc.stderr)
        self.assertNotIn("PRIVATE_MARKER", proc.stdout + proc.stderr)
        result = json.loads(proc.stderr if error else proc.stdout)
        if error:
            self.assertEqual(result["error"], error)
        return result

    def add_note(self):
        doc, _ = self.project.refresh()
        target, = [s for s in doc["index"]["files"]["parcel.py"]["symbols"]
                   if s["kind"] == "function"]
        return self.project.save_reference(doc, "note", target["id"], "PRIVATE_MARKER")

    def test_cli_two_visits(self):
        self.cli("show", error="not_indexed")
        self.assertFalse(self.project.store.directory.exists())
        first = self.cli("scan")
        second = self.cli("scan")
        self.assertEqual(first["parsed"], 3)
        self.assertEqual((second["parsed"], second["reused"]), (0, 3))
        self.assertEqual(second["snapshot_id"], first["snapshot_id"])
        self.assertEqual(second["revision"], first["revision"])
        self.rule.write_bytes(b"def fee(amount): return 12\n")
        edit = self.cli("scan")
        self.assertEqual(edit["parsed"], 1)
        self.assertEqual(edit["calls"], {"resolved": 2, "unknown": 1})
        self.assertEqual(edit["project_id"], first["project_id"])
        self.assertNotEqual(edit["snapshot_id"], first["snapshot_id"])
        self.rule.write_bytes(b"def fee(")
        partial = self.cli("scan", "--details")
        self.assertTrue(partial["partial"])
        self.assertIn("parcel.py", partial["diagnostics"])
        self.assertEqual(partial["calls"], {"unknown": 3})
        self.assertEqual(partial["definitions"]["parcel.py"], [])
        self.rule.unlink()
        removed = self.cli("scan")
        self.assertEqual(removed["removed"], ["parcel.py"])
        self.assertEqual(removed["parsed"], 0)

    def test_process_recovery(self):
        # Competing process cannot update while locked. Readers still see the old version.
        old, note = self.add_note()
        self.rule.write_bytes(b"def fee(amount): return 7\n")
        with _lock(self.project.store.marker):
            self.cli("scan", error="busy")
            self.assertEqual(self.cli("show")["revision"], old["revision"])
        # Exit the test child between flush and replacement without running finally.
        script = """
import os, sys
from unittest.mock import patch
from flowpilot_core.project import Project
with patch('flowpilot_core.store.os.replace', side_effect=lambda *args: os._exit(47)):
    Project(sys.argv[1]).refresh()
"""
        child = subprocess.run([sys.executable, "-B", "-c", script, str(self.root)],
                               cwd=ROOT, capture_output=True, timeout=20)
        self.assertEqual(child.returncode, 47, child.stderr)
        self.assertEqual(self.project.read(), old)
        self.assertEqual(self.project.read(recovery=True), old)
        self.assertEqual(self.cli("scan")["parsed"], 1)
        after = self.project.read()
        self.assertEqual(after["revision"], old["revision"] + 1)
        self.assertEqual(after["work"][note]["text"], "PRIVATE_MARKER")
        self.assertEqual(self.project.read(recovery=True), after)

    def test_corrupted_map_read_only_recovery(self):
        saved, note = self.add_note()
        self.project.store.primary.write_bytes(b"damaged")
        self.cli("scan", error="damaged_map")
        self.cli("show", error="damaged_map")
        fallback = self.cli("recovery", "--details")
        self.assertEqual(fallback["state"], "recovery_copy")
        self.assertEqual(fallback["revision"], saved["revision"])
        self.assertEqual(self.project.read(recovery=True)["work"][note]["text"], "PRIVATE_MARKER")
        self.assertEqual(self.project.store.primary.read_bytes(), b"damaged")
