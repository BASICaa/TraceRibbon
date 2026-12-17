from pathlib import Path
import tempfile
import unittest

from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project
from flowpilot_core.store import MapError, digest


class GodotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.write("game/project.godot", '[application]\nrun/main_scene="uid://main"\n[autoload]\nClock="*uid://clock"')
        self.write("game/Clock.gd.uid", "uid://clock\n")
        self.write("game/Clock.gd", "extends Node\nclass_name TimerClock")
        self.write("game/Main.tscn", """[gd_scene format=3 uid="uid://main"]
[ext_resource type="Script" path="res://player.gd" id="1"]
[node name="Player" type="Node"]
script = ExtResource("1")
[node name="Timer" type="Timer" parent="."]
[connection signal="timeout" from="Timer" to="." method="advance"]""")
        self.write("game/style.tres", '[gd_resource type="Theme" format=3]\n[resource]')
        self.write("game/player.gd", '''extends Node
signal moved
var style = preload("res://style.tres")
func _ready():
    moved.connect(advance)
func advance():
    self.update_pos()
    moved.emit()
    # update_pos()
    obj.update_pos()
    print("update_pos()")
    var msg = """
    update_pos()
    """
func update_pos():
    pass
''')
        self.write("game/.godot/cache.gd", "func hidden(): pass")
        self.write("game/.godot/cache.py", "raise SystemExit()")
        doc, _ = Project(self.root).refresh()
        self.app = Explorer(self.root, doc["project_id"])
        self.app.refresh()

    def write(self, name, data):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(data, encoding="utf-8")

    def graph(self, **args):
        return self.app.web(layer="godot", **args)

    def test_uid_project_and_script(self):
        initial = self.graph()
        self.assertEqual(self.app.modules, {})
        self.assertEqual(initial["focus"]["path"], "game/Main.tscn")
        self.assertEqual(len(initial["files"]), 5)
        project = self.graph(key="resource:"+digest(b"game/project.godot"))
        self.assertEqual({e["label"] for e in project["edges"]}, {"starts", "autoloads"})
        self.assertTrue(all(e["kind"] == "web" for e in project["edges"]))
        self.assertEqual(self.graph(catalog="TimerClock")["total"], 1)
        self.assertEqual(self.graph(catalog="hidden")["total"], 0)

    def test_file_command_uses_only_indexed_names(self):
        result = self.graph(key="godot-file:game/player.gd")
        self.assertEqual(result["focus"]["name"], "player.gd")
        for path in ("game/../outside.gd", "game/.godot/cache.gd", "missing.gd"):
            with self.assertRaisesRegex(MapError, "unknown_godot_file"):
                self.graph(key="godot-file:"+path)

    def test_lines_and_calls(self):
        main = self.graph()
        edge = next(e for e in main["edges"] if e["label"] == "connects")
        self.assertEqual(edge["sites"][0]["line"], 6)
        function = self.graph(key=edge["target"])
        self.assertEqual(function["focus"]["name"], "advance")
        self.assertEqual([s["line"] for e in function["edges"] for s in e["sites"] if s["verb"] == "calls"], [7])
        self.assertIn("emits", [e["label"] for e in function["edges"]])
        style = self.graph(key="resource:"+digest(b"game/style.tres"))
        self.assertEqual(style["edges"][0]["label"], "loads")

    def test_stale_and_missing(self):
        version = self.graph()["revision"]
        self.write("game/Clock.gd.uid", "uid://new")
        with self.assertRaisesRegex(MapError, "godot_changed"):
            self.graph(revision=version)
        self.write("outside.gd", "func hit(): pass")
        self.write("game/other.gd", 'extends Node\nvar a = preload("../outside.gd")\nvar b = load("user://other.gd")')
        self.write("game/broken.tscn", "invalid")
        result = self.graph(key="resource:"+digest(b"game/other.gd"))
        self.assertEqual(result["invalid"], 1)
        self.assertEqual([e["kind"] for e in result["edges"]], ["unresolved", "unresolved"])
        self.assertGreater(result["reused"], 0)
