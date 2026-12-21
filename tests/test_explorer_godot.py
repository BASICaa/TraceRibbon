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

    def test_game_entry_over_tools_and_test_loaders(self):
        for folder in (".tools","tools"):
            self.write(folder+"/paint.py","def bake(): pass")
        for i in range(10):
            self.write("game/tests/smoke%d.gd"%i,
                       'func _run():\n    var s = load("res://Main.tscn")')
        main=self.root/"game/Main.tscn"
        # Packed vertex payload larger than the former whole-scene ceiling.
        head,tail=main.read_text().split("[node",1)
        main.write_text(head+'"vertex_data": PackedByteArray("'+"A"*(8<<20)+'")\n[node'+tail)
        choice=self.app.refresh()["launch"]["preferred"]
        self.assertEqual(choice["layer"],"godot")
        view=self.graph(key=choice["key"])
        self.assertEqual(view["focus"]["name"],"Main.tscn")
        self.assertEqual(view["omitted"],0)
        self.assertEqual(len(view["diagnostics"]["skipped_ranges"]),1)
        self.assertIn("player.gd",[n["name"] for n in view["items"]])
        self.assertIn("advance",[n["name"] for n in view["items"]])
        pages=[view,self.graph(key=choice["key"],offset=8)]
        self.assertEqual(sum(e["label"]=="loads" for p in pages for e in p["edges"]),10)
        self.write("main.py","def main(): pass")
        self.assertIsNone(self.app.refresh()["launch"]["preferred"])

    def test_large_scene_does_not_displace_smaller_sources(self):
        from flowpilot_core.web import snapshot, _godot_source
        for scene in ("A","B"):
            self.write("game/"+scene+".tscn",'[gd_scene]\ndata = PackedByteArray("'+"A"*(8<<20)+'")')
        excluded=[]
        _,sources,count=snapshot(self.app,_godot_source,excluded)
        self.assertEqual(count,1)
        self.assertEqual(excluded,["game/B.tscn"])
        self.assertIn("game/project.godot",sources)
        self.assertIn("game/player.gd",sources)

    def test_readable_registration(self):
        main=self.root/"game/Main.tscn"
        main.write_text(main.read_text().replace('method="advance"]',
            'binds=["PRIVATE_SENTINEL", "signal=55", {"from=123": 1}] method="advance" flags=1]'))
        view=self.graph()
        edge=next(e for e in view["edges"] if e["label"]=="connects")
        site=edge["sites"][0]
        self.assertEqual(site["connection"],dict(sender="Timer",receiver="Player",signal="timeout",method="advance"))
        self.assertNotIn("PRIVATE_SENTINEL",str(view))
        self.assertNotIn("…",site["code"])
        logic=self.graph(key=edge["target"],logic=True,revision=view["revision"])
        incoming=[e for e in logic["inbound"] if e["path"]=="game/Main.tscn"]
        self.assertEqual(len(incoming),1)
        self.assertEqual(incoming[0]["connection"],site["connection"])
        self.assertIn("self.update_pos()",logic["item"]["source"])
        main.write_text(main.read_text().split("binds=")[0]+'method="advance" binds=["method=99"]]')
        again=next(e for e in self.graph()["edges"] if e["label"]=="connects")
        self.assertEqual(again["sites"][0]["connection"],site["connection"])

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

class SignalProbe(unittest.TestCase):
    def test_delivery(self):
        from flowpilot_core.godot_probe import capture,parse
        with self.assertRaises(PermissionError):
            capture("unused")
        rows="enter 1,enter 2,connect 2,enter 3,connect 3,disconnect 3,emit 1,delivery 2,exit 2,exit 3,exit 1,transition 4".split(",")
        result=parse("\n".join("TR "+r for r in rows))["events"]
        self.assertEqual([(e['instance'],e['parent']) for e in result if e['kind']=='delivery'],[(2,7)])
        self.assertEqual(result[-1]['kind'],'transition')
        self.assertEqual(parse('TR enter 1')['events'][-1]['kind'],'gap')
        for wrong in ('TR enter 1\nTR emit 1\nTR transition 2','\n'.join('TR '+s.replace('delivery 2','delivery 3') for s in rows)):
            events=parse(wrong)['events']
            self.assertEqual(events[-1]['kind'],'gap')
            self.assertNotIn('delivery',[e['kind'] for e in events])
