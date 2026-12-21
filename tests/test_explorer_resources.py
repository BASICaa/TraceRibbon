import base64
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest

from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project
from flowpilot_core.store import MapError
from flowpilot_core.web import WebIndex, snapshot
from flowpilot_core.resources import preview


FILES = {
    "package.json": '{"dependencies":{"@ui/base":"^1.2.3","other":"https://PRIVATE@registry"}}',
    "tokens.css": ":root{--accent:#ddeeff}",
    "main.css": '@import "./tokens.css"; .card {color:var(--accent); background:url(./logo.svg)}',
    "main.tsx": '''import {Base} from "@ui/base"
import "./main.css"
import mark from "./logo.svg"
export class Card extends Base {
 render(){return <img className="card" src={mark}/>}
}
export class Special extends Card {}
export function mode(){return process.env.MODE || "PRIVATE"}
''',
    "service.js": 'const fallback=import.meta.env["MODE"] || "PRIVATE"; const query=process.env[key]',
    "index.html": '<img src="logo.svg"><img src="missing.png"><img src="https://PRIVATE/remote.svg">',
    "logo.svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4"/></svg>',
}


class ResourceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for name, value in FILES.items():
            (self.root / name).write_text(value)
        doc, _ = Project(self.root).refresh()
        self.app = Explorer(self.root, doc["project_id"])
        self.app.refresh()

    def test_graph(self):
        menu = self.app.web(catalog="")
        def get(name):
            item = next(i for i in menu["resources"] if i["name"] == name)
            return self.app.web(item["id"], menu["revision"])
        token = get("--accent")
        self.assertEqual(token["focus"]["uses"], 1)
        selector = next(i for i in token["items"] if i["name"] == ".card")
        self.assertIn("Card", [i["name"] for i in self.app.web(selector["id"])["items"]])
        self.assertEqual(get("logo.svg")["focus"]["uses"], 4)
        self.assertEqual(get("MODE")["focus"]["uses"], 2)
        self.assertEqual(get("@ui/base")["focus"]["version"], "^1.2.3")
        self.assertEqual(get("other")["focus"]["version"], "")
        self.assertIn("extends Base", [s["detail"] for e in get("@ui/base")["edges"] for s in e["sites"]])
        self.assertIn("Special", [i["name"] for i in get("Card")["items"]])
        self.assertIn("Image not found", [i["name"] for i in self.app.web()["items"]])
        self.assertEqual(self.app.web(catalog="environment")["total"], 1)
        with self.assertRaises(MapError):
            self.app.web(catalog=12)
        for key in self.app._web.nodes:
            self.assertNotIn("PRIVATE", json.dumps(self.app.web(key)))

    def test_scopes(self):
        web = WebIndex({"app/package.json": b'{"dependencies":{"base":"2"}}',
                        "package.json": b'{"dependencies":{"base":"1"}}',
                        "app/view.js": b'import {Base} from "base"; class View extends Base {}',
                        "theme.css": b':root{--x:red} .alt{--x:green} .title{color:var(--x)}',
                        "broken/package.json": b'{bad json'})
        web.resolve()
        self.assertEqual(web.errors, ["broken/package.json"])
        for edge in web.links:
            if edge["path"] == "app/view.js" and edge["verb"] != "defines":
                self.assertEqual(web.nodes[edge["target"]]["version"], "2")
        self.assertTrue(any(e["verb"] == "uses" and not e["target"] for e in web.links))
        revision = self.app.web()["revision"]
        (self.root / "logo.svg").write_bytes(b"changed")
        with self.assertRaisesRegex(MapError, "web_changed"):
            self.app.web(catalog="", revision=revision)

    def test_excluded_assets_and_names(self):
        before = snapshot(self.app)[0]
        for folder in (".env", ".venv", "vendor", "node_modules", "dist", "build", "generated", "out", "target"):
            (self.root / folder).mkdir()
            (self.root / folder / "PRIVATE.svg").write_text("PRIVATE")
            (self.root / folder / "package.json").write_text('{"dependencies":{"private":"1"}}')
        for path in (".env.local", "config.json", "credentials.ts", "secrets.svg", "app.generated.jsx"):
            (self.root / path).write_text("PRIVATE")
        self.assertEqual(snapshot(self.app)[0], before)
        self.assertNotIn("PRIVATE", json.dumps(self.app.web(catalog="")))
        self.assertNotIn("PRIVATE", json.dumps(self.app.web()))

    def test_pixels_only(self):
        from PIL import Image, PngImagePlugin
        meta = PngImagePlugin.PngInfo()
        meta.add_text("comment", "PRIVATE")
        for fmt in ("PNG", "JPEG", "WEBP"):
            buf = BytesIO()
            Image.new("RGB", (192, 96), "red").save(buf, fmt, pnginfo=meta)
            data = preview("image."+fmt.lower(), buf.getvalue())
            self.assertEqual((data["width"], data["height"]), (96, 48))
            self.assertEqual(len(base64.b64decode(data["pixels"])), 96*48*4)
            self.assertNotIn("PRIVATE", json.dumps(data))
        self.assertIn("error", preview("bad.png", b"not an image"))
        huge = BytesIO()
        Image.new("1", (8193, 1)).save(huge, "PNG")
        self.assertIn("error", preview("large.png", huge.getvalue()))

    def test_svg_subset(self):
        for shape in ('<script>PRIVATE</script>', '<foreignObject/>', '<image href="PRIVATE"/>',
                      '<circle r="2" fill="url(#PRIVATE)"/>', '<rect onclick="PRIVATE"/>',
                      '<circle cx="NaN" r="3"/>', '<path d="M0 0" style="fill:red"/>'):
            raw = ('<svg viewBox="0 0 20 20">'+shape+'</svg>').encode()
            self.assertIn("error", preview("x.svg", raw))
        self.assertIn("error", preview("x.svg", b'<!DOCTYPE svg><svg/>'))
        self.assertIn("error", preview("x.svg", b'<svg><circle r="1"/></svg>'))
        data = preview("x.svg", FILES["logo.svg"].encode())
        self.assertEqual(data["shapes"][0][0], "circle")
        self.assertNotIn("<svg", json.dumps(data))

    def test_catalog_bounds(self):
        (self.root / "many.css").write_text(":root{"+"".join("--test%d:red;" % i for i in range(45))+"}")
        page = self.app.web(catalog="--test")
        rest = self.app.web(catalog="--test", revision=page["revision"], offset=32)
        self.assertEqual((page["total"], len(rest["resources"])), (45, 13))
        self.assertEqual(len({i["id"] for i in page["resources"]+rest["resources"]}), 45)

class DataFlowTests(unittest.TestCase):
    def test_click_to_state(self):
        from flowpilot_core.web import WebIndex
        from flowpilot_core.evidence import _routes
        raw = b"""export function App(){
 const [result,setResult]=useState(null)
 async function save(){
   let prior=localStorage.getItem("PRIVATE_KEY")
   if(prior){
     localStorage.setItem("PRIVATE_KEY","PRIVATE_VALUE")
     setResult(await fetch("/api/data?token=PRIVATE_QUERY",{body:"PRIVATE_ROW"}))
   }else{prior=process.env.MODE || "PRIVATE_CONFIG"}
   db.query(sql)
   return prior
 }
 return <button onClick={save}>{result}</button>
}"""
        files={"app.tsx":raw}
        g=WebIndex(files)
        g.resolve()
        sites = {(g.nodes[e["source"]]["name"],e["verb"],g.nodes.get(e["target"],{}).get("name")):e for e in g.links}
        for path in [('button','handles','save'),('save','writes','result'),('App','displays','result'),
                     ('save','requests','/api/data'),('save','reads','localStorage'),('save','returns','prior'),
                     ('save','references','MODE'),('save','queries',None)]:
            self.assertIn(path,sites)
        self.assertEqual(sites['save','writes','localStorage']['guard'],'then L5')
        self.assertEqual(sites['save','writes','prior']['guard'],'else L5')
        for key in g.nodes:
            self.assertNotIn("PRIVATE",json.dumps(g.view(key,"test",0,0)))
        self.assertNotIn("PRIVATE",json.dumps(list(_routes(files,"app.tsx",0)[1])))

    def test_shadow(self):
        from flowpilot_core.web import WebIndex
        g=WebIndex({'a.jsx':b'function A(localStorage){return <button onClick={()=>localStorage.clear()}/> }'})
        g.resolve()
        self.assertEqual([e['target'] for e in g.links if e['verb']=='clears'],[None])
        self.assertTrue(any(e['target'] for e in g.links if e['verb']=='handles'))
    def test_computed_privacy_and_guards(self):
        from flowpilot_core.web import WebIndex
        from flowpilot_core.evidence import _routes
        files={'app.js':b"""const a = {[process.env.NAME || "PRIVATE_CONFIG"](){fetch("/safe?token=PRIVATE_QUERY")}}
function A(useState){const [r,setR]=useState(null);setR(1)}
function f(ok){
 let x; x ??= "PRIVATE_X"
 ok ||= localStorage.setItem("key","value")
 while(ok){localStorage.clear()}
 if(!ok)return; localStorage.clear()
}"""}
        g=WebIndex(files)
        g.resolve()
        self.assertNotIn("PRIVATE",json.dumps(list(_routes(files,'app.js',0)[1])))
        self.assertNotIn("PRIVATE",json.dumps(g.nodes))
        self.assertFalse(any(n['type']=='state binding' for n in g.nodes.values()))
        self.assertEqual([e.get('guard') for e in g.links if e['verb'] in ('writes','clears')],
                         ['??= L4','||= L5','loop L6','after guard L7'])
