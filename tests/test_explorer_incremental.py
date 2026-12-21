"""Warm maps must agree with independent cold graphs, including missing targets."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from flowpilot_core import analysis, web
from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project
from flowpilot_core.store import MapError


class IncrementalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = Project(self.root)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def python(self):
        doc, stats = self.project.refresh()
        files = {path: analysis.parse_file(path, (self.root/path).read_bytes())
                 for path in doc["index"]["files"]}
        self.assertEqual(doc["index"]["files"], files)
        self.assertEqual(doc["index"]["calls"], analysis.resolve(files))
        return stats["revisited"]

    def test_importers_and_owners(self):
        self.write("consumer.py", "import pkg\npkg.x.f()")
        self.write("local.py", "def f(): pass\nf()")
        self.assertEqual(self.python(), 2)
        provider = self.write("src/pkg/x.py", "def f(): pass")
        self.assertEqual(self.python(), 1)
        provider.touch()
        self.assertEqual(self.python(), 0)
        self.write("src/pkg/x.py", "def g(): pass")
        self.assertEqual(self.python(), 1)
        self.write("src/pkg/x.py", "def f(): pass")
        duplicate = self.write("pkg/x.py", "def f(): pass")
        self.assertEqual(self.python(), 1)
        duplicate.unlink()
        self.assertEqual(self.python(), 1)
        provider.rename(provider.with_name("y.py"))
        self.assertEqual(self.python(), 1)
        with patch.object(analysis, "ANALYZER", "upgrade"):
            self.assertEqual(self.python(), 2)

    def open(self):
        doc, _ = self.project.refresh()
        app = Explorer(self.root, doc["project_id"])
        app.refresh()
        return app

    def compare(self, app, layer="web"):
        cold = self.open()
        for host in (app, cold):
            host.web(layer=layer)
        warm, rebuilt = (getattr(host, "_"+layer) for host in (app, cold))
        for field in ("version", "files", "nodes", "links", "errors"):
            self.assertEqual(getattr(warm, field), getattr(rebuilt, field))
        return warm.reused

    def test_config_rename_upgrade_and_damage(self):
        self.write("entry.ts", 'import {f} from "@/lib"\nf()')
        lib = self.write("src/lib.ts", "export function f() {}")
        self.write("note.py", "def keep(): pass")
        doc, _ = self.project.refresh()
        key = doc["index"]["files"]["note.py"]["symbols"][1]["id"]
        saved, _ = self.project.save_reference(doc, "note", key, "keep me")
        app = self.open()
        self.compare(app)
        self.write("tsconfig.json", '{"compilerOptions":{"paths":{"@/*":["src/*"]}}}')
        self.assertEqual(self.compare(app), 2)
        lib.write_text("export function g() {}")
        self.assertEqual(self.compare(app), 1)
        moved = lib.rename(lib.with_name("other.ts"))
        self.compare(app)
        moved.unlink()
        self.compare(app)
        app._web.parsed["entry.ts"] = (app._web.parsed["entry.ts"][0], None)
        self.assertEqual(self.compare(app), 0)
        tree = app._web.parsed["entry.ts"][1]
        tree.edit(0, 0, 1, (0, 0), (0, 0), (0, 1))
        self.assertEqual(self.compare(app), 0)
        self.assertEqual(self.project.read(), saved)
        with patch.object(web, "INDEX_VERSION", 900):
            old = app._web.version
            self.assertEqual(self.compare(app), 0)
            self.assertNotEqual(old, app._web.version)

    def test_manifest_changes(self):
        self.write("project.godot", '[application]\nrun/main_scene="res://main.tscn"')
        self.write("main.tscn", '[gd_scene format=3]\n[node name="Main" type="Node"]')
        self.write("Lib.csproj", '<Project Sdk="Microsoft.NET.Sdk"/>')
        self.write("Thing.cs", "public class Thing {}")
        app = self.open()
        for layer in ("godot", "dotnet"):
            self.compare(app, layer)
        self.write("project.godot", '[application]\nrun/main_scene="res://lost.tscn"')
        self.write("Lib.csproj", '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
                   '<OutputType>Exe</OutputType></PropertyGroup></Project>')
        for layer in ("godot", "dotnet"):
            self.assertGreater(self.compare(app, layer), 0)

    def test_edit_during_binding(self):
        entry = self.write("app.ts", "export const x = 1")
        app = self.open()
        app.web()
        original = app._web
        entry.write_text("export const x = 2")
        resolve = web.WebIndex.resolve

        def race(graph):
            resolve(graph)
            entry.write_text("export const x = 3")

        with patch.object(web.WebIndex, "resolve", race):
            with self.assertRaisesRegex(MapError, "web_changed"):
                app.web()
        self.assertIs(app._web, original)
        self.compare(app)
