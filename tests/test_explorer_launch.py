from pathlib import Path
import tempfile
import unittest
from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project
from flowpilot_core.store import MapError


class LaunchTests(unittest.TestCase):
    def open(self, files):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        for name, body in files.items():
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body)
        doc, _ = Project(self.root).refresh()
        self.app = Explorer(self.root,doc['project_id'])
        return self.app.refresh()['launch']

    def test_profiles(self):
        opts = self.open({'demo/build_web.py':'raise SystemExit()', 'exports/game/index.html':'',
                          'game/project.godot':'[application]\nrun/main_scene="res://main.tscn"\nrun/main_scene.web="res://demo.tscn"',
                          'game/main.tscn':'[gd_scene format=3]', 'game/demo.tscn':'[gd_scene format=3]'})
        self.assertEqual(opts['preferred']['profile'],'run/main_scene')
        def focus(choice):
            return self.app.web(layer=choice['layer'],key=choice['key'])['focus']['path']
        self.assertEqual(list(map(focus,opts['options'])),['exports/game/index.html','game/main.tscn','game/demo.tscn'])
        (self.root/'game/demo.tscn').unlink()
        with self.assertRaises(MapError):
            focus(opts['options'][2])

    def test_select(self):
        self.assertFalse(self.open({'main.py':'pass'})['options'])
        self.assertIsNone(self.open({'one/index.html':'','two/index.html':''})['preferred'])
        opts = self.open({'scripts/tool.py':'pass','src/app/page.tsx':'export default function Page(){}',
                          'index.html':'','.cache/demo/index.html':''})
        self.assertEqual(opts['preferred']['path'],'src/app/page.tsx')
        opts = self.open({'A.csproj':'<Project Sdk="Microsoft.NET.Sdk"/>',
                          'Z.csproj':'<Project><PropertyGroup><OutputType>Exe</OutputType></PropertyGroup></Project>'})
        self.assertEqual(opts['preferred']['path'],'Z.csproj')
        self.assertIsNone(self.open({'main.py':'pass','index.html':''})['preferred'])
