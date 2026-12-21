import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flowpilot_core.store import MapError, Store, _lock
from flowpilot_core.project import _sources


class StoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "example"
        self.root.mkdir()
        self.store = Store(self.root)

    def test_discovery_skips_payload_metadata_but_keeps_nested_sources(self):
        for folder in ("data", "artifacts"):
            directory = self.root / folder
            directory.mkdir()
            for name in ("rows.parquet", "weights.bin", "source.py", "page.tsx", "scene.tscn",
                         "Player.cs", "icon.PNG", "project.godot", "tsconfig.json", "hero.gd.uid"):
                (directory / name).write_bytes(b"")
        (self.root / "tsconfig.json").write_bytes(b"{}")
        original = Path.lstat
        def guarded(path):
            self.assertNotIn(path.suffix, (".parquet", ".bin"))
            return original(path)
        resources, sources, companions, stamps = {}, [], [], []
        with patch.object(Path, "lstat", guarded):
            full = _sources(self.store, lambda name, *_: sources.append(name), resources,
                            web=lambda name, *_: companions.append(name))
            self.assertEqual(full, _sources(self.store, None))
            _sources(self.store, None, stamps=stamps)
        self.assertEqual(sources, ["artifacts/source.py", "data/source.py"])
        self.assertEqual(len(resources), 10)
        self.assertEqual(set(companions), {*resources, "data/hero.gd.uid", "artifacts/hero.gd.uid", "tsconfig.json"})
        self.assertEqual(len(stamps), 14)

    def test_create_reopen_and_stale_writer(self):
        store = self.store
        self.assertIsNone(store.read())
        self.assertFalse(store.directory.exists())
        initial = store.commit(None, index={"files": {}})
        self.assertEqual(Store(self.root).read(), initial)
        saved = Store(self.root).commit(initial, work={"note": "مهم"})
        self.assertEqual(saved["project_id"], initial["project_id"])
        self.assertEqual(saved["revision"], 2)
        with self.assertRaisesRegex(MapError, "revision_conflict"):
            store.commit(initial, work={})
        self.assertEqual(store.read(), saved)

    def test_corrupt_recovery(self):
        store = self.store
        saved = store.commit(None, work={"note": "private"})
        store.primary.write_bytes(b'{"truncated"')
        with self.assertRaisesRegex(MapError, "damaged_map"):
            store.commit(saved, index={})
        self.assertEqual(store.read(recovery=True), saved)
        self.assertEqual(store.primary.read_bytes(), b'{"truncated"')
        store.primary.unlink()
        with self.assertRaisesRegex(MapError, "missing_map"):
            store.read()
        with self.assertRaises(MapError):
            store.commit(None)
        self.assertEqual(store.read(recovery=True), saved)

    def test_wrong_project_and_unknown_directory(self):
        store = self.store
        store.directory.mkdir()
        sentinel = store.directory / "important"
        sentinel.write_bytes(b"untouched")
        with self.assertRaisesRegex(MapError, "unknown_directory"):
            store.commit(None)
        self.assertEqual(sentinel.read_bytes(), b"untouched")
        original = self.root.parent / "other"
        original.mkdir()
        Store(original).commit(None)
        copy = self.root.parent / "copy"
        shutil.copytree(original, copy)
        with self.assertRaisesRegex(MapError, "wrong_project"):
            Store(copy).read()
        self.root.rename(self.root.parent / "moved")
        self.root.mkdir()
        with self.assertRaisesRegex(MapError, "wrong_project"):
            store.read()

    def test_unsupported_schema_and_checksum(self):
        store = self.store
        doc = store.commit(None)
        for key, value, reason in [("schema", 99, "unsupported_schema"),
                                   ("revision", 2, "damaged_map")]:
            raw = store.backup.read_bytes()
            wrapper = json.loads(raw)
            wrapper["data"][key] = value
            modified = json.dumps(wrapper).encode()
            store.primary.write_bytes(modified)
            with self.assertRaisesRegex(MapError, reason):
                store.commit(doc, work={"note": "never saved"})
            self.assertEqual(store.primary.read_bytes(), modified)
            self.assertEqual(store.backup.read_bytes(), raw)

    def test_reject_linked_primary(self):
        store = self.store
        old = store.commit(None)
        other = self.root / "shared"
        os.link(store.primary, other)
        before = other.read_bytes()
        with self.assertRaisesRegex(MapError, "unsafe_file"):
            store.commit(old, work={"note": "new"})
        self.assertEqual(other.read_bytes(), before)

    def test_lock_and_failed_replace(self):
        store = self.store
        old = store.commit(None, work={"private": "retained"})
        with _lock(store.marker):
            with self.assertRaisesRegex(MapError, "busy"):
                Store(self.root).commit(old, index={"files": {}})
        with patch("flowpilot_core.store.os.replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                store.commit(old, work={})
        self.assertEqual(store.read(), old)
        self.assertEqual(store.read(recovery=True), old)
        self.assertFalse(list(store.directory.glob(".pending-*")))
        self.assertEqual(store.commit(old, index={"new": True})["work"], old["work"])

    def test_committed_map_survives_backup_failure(self):
        store = self.store
        old = store.commit(None)
        replace = os.replace

        def fail_backup(src, dst):
            if dst == store.backup:
                raise PermissionError
            replace(src, dst)

        with patch("flowpilot_core.store.os.replace", side_effect=fail_backup):
            new = store.commit(old, work={"note": "mine"})
        self.assertEqual(store.warning, "recovery_copy_outdated")
        self.assertEqual(store.read(), new)
        self.assertEqual(store.read(recovery=True), old)

    def test_failed_first_write_allows_retry(self):
        store = self.store
        with patch("flowpilot_core.store.os.replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                store.commit(None, index={"first": True})
        self.assertIsNone(Store(self.root).read())
        self.assertEqual(store.commit(None)["revision"], 1)

    def test_failed_first_write_does_not_clean_unknown_data(self):
        store = self.store
        sentinel = store.directory / "keep.txt"

        def fail_with_foreign_file(*args):
            sentinel.write_bytes(b"untouched")
            raise OSError("interrupted")

        with patch("flowpilot_core.store.os.replace", side_effect=fail_with_foreign_file):
            with self.assertRaises(OSError):
                store.commit(None)
        self.assertEqual(sentinel.read_bytes(), b"untouched")
        with self.assertRaises(MapError):
            store.commit(None)
