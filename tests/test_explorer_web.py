import json
from pathlib import Path
import tempfile
import unittest

from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project
from flowpilot_core.store import MapError
from flowpilot_core.web import WebIndex, snapshot


FILES = {
    "index.html": '<link rel="stylesheet" href="./cart.css"><script src="./start.js"></script>',
    "start.js": 'import Checkout from "./Checkout";\nthrow new Error("never run")',
    "Checkout.tsx": '''import {useState} from "react"
import Pay from "./Pay"
import {order as submit} from "./api"
import "./cart.css"
export default function Checkout(){
 const [total, setTotal] = useState(4)
 const confirm = () => submit(total)
 return <Pay className="cart" amount={total} onClick={confirm}/>
}''',
    "Pay.jsx": 'export default function Pay(props){return <button onClick={props.onClick}/>}',
    "api.ts": 'export function order(total: number){return fetch("/api/orders")}',
    "cart.css": '@import "./base.css";\n.cart { color: red }',
    "base.css": 'body{margin:0}',
}


class WebTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for path, code in FILES.items():
            (self.root / path).write_text(code)
        doc, _ = Project(self.root).refresh()
        self.app = Explorer(self.root, doc["project_id"])
        self.app.refresh()

    def test_syntax(self):
        _, sources, skipped = snapshot(self.app)
        web = WebIndex(sources)
        self.assertEqual((web.errors, skipped), ([], 0))
        self.assertEqual(set(web.files), set(FILES))
        self.assertIn("order", [s["name"] for s in web.nodes.values()])
        self.assertIn(".cart", [s["name"] for s in web.nodes.values()])
        self.assertIn(("handles", "binding", "confirm", "onClick"),
                      [r[2:] for r in web.refs if r[1] == 8])
        self.assertFalse(self.app.symbols)
        self.assertNotIn("/api/orders", json.dumps(self.app.project.read()))

    def test_omissions(self):
        old = snapshot(self.app)[0]
        for folder in ("node_modules", ".env", ".venv", "generated", "dist", "vendor"):
            (self.root / folder).mkdir()
            (self.root / folder / "test.js").write_text("PRIVATE")
        (self.root / "credentials.ts").write_text("PRIVATE")
        self.assertEqual(snapshot(self.app)[0], old)
        (self.root / "broken.js").write_text("const bad = (")
        (self.root / "bad.ts").write_bytes(b"\xff")
        (self.root / "big.css").write_bytes(b"x" * 530000)
        _, sources, skipped = snapshot(self.app)
        self.assertEqual(skipped, 2)
        self.assertEqual(WebIndex(sources).errors, ["broken.js"])

    def test_handler_to_request(self):
        def project(key=None, **args):
            return self.app.action("web", self.app.version, dict(key=key, **args))
        start = project()
        self.assertEqual(start["focus"]["name"], "index.html")
        area = self.app.browse("areas")
        self.assertTrue(area["web"])
        checkout = next(i for i in self.app.browse("areas", area["items"][0]["id"])["items"]
                        if i["name"] == "Checkout.tsx")
        def go(view, name):
            item = next(i for i in view["items"] if i["name"] == name)
            return project(item["id"], revision=start["revision"])
        view = go(project(checkout["id"]), "Checkout")
        self.assertTrue({"Pay", "total", ".cart", "confirm"} <= {i["name"] for i in view["items"]})
        sites = [s for edge in view["edges"] for s in edge["sites"]]
        self.assertTrue({"passes", "renders", "handles", "styles"} <= {s["verb"] for s in sites})
        self.assertEqual(next(s["line"] for s in sites if s["verb"] == "handles"), 8)
        handler = go(view, "confirm")
        self.assertIn("reads", {e["label"] for e in handler["edges"]})
        order = go(handler, "order")
        self.assertEqual(go(order, "/api/orders")["focus"]["type"], "request")
        (self.root / "api.ts").write_text("export function order(){ return fetch(url) }")
        with self.assertRaisesRegex(MapError, "web_changed"):
            go(order, "/api/orders")
        new = project(order["focus"]["id"])
        self.assertTrue(any(i.get("unresolved") for i in new["items"]))
        self.assertNotIn("/api/orders", json.dumps(new))

    def test_ambiguity_and_shadowing(self):
        (self.root / "api.js").write_text("export function order(){}")
        (self.root / "shadow.ts").write_text(
            "import {order} from './api.js'; function test(order, fetch){ order(); fetch('/hidden') }")
        _, sources, _ = snapshot(self.app)
        web = WebIndex(sources)
        web.resolve()
        sites = [s for s in web.links if s["verb"] in ("calls", "requests")
                 and s["path"] in ("Checkout.tsx", "shadow.ts")]
        self.assertEqual(len(sites), 3)
        self.assertTrue(all(not s["target"] for s in sites))
        with self.assertRaises(MapError):
            self.app.web("../api.js")

class ComponentEvidence(unittest.TestCase):
    def test_controls_and_design(self):
        files = {k:v.encode() for k,v in FILES.items()}
        files.update({'layout.tsx':b'import "./globals.css";import "./shell.css";function Shell(){return <button className="btn"/>}',
                      'globals.css':b'.btn{color:red}', 'shell.css':b'.btn{color:black} @font-face{src:url("./ui.woff2")}',
                      'ui.woff2':b'font','mark.png':b'bad',
                      'a.html':b'<script src="./click.js"></script><button onclick="save()"></button><img src="mark.png"><img src="mark.png">',
                      'click.js':b'function save(){}'})
        g=WebIndex(files)
        g.resolve()
        def outgoing(path,verb):
            return [e for e in g.links if e['path']==path and e['verb']==verb]
        self.assertEqual(len(outgoing('layout.tsx','imports')),2)
        edge,=outgoing('layout.tsx','styles')
        self.assertEqual(len(edge['candidates']),2)
        self.assertIsNone(edge['target'])
        self.assertEqual(g.nodes[outgoing('shell.css','shows')[0]['target']]['type'],'font')
        for path,name in [('a.html','save'),('Pay.jsx','confirm')]:
            edge,=outgoing(path,'handles')
            self.assertEqual(g.nodes[edge['source']]['type'],'control')
            self.assertEqual(g.nodes[edge['target']]['name'],name)
        behavior,design=[g.view(g.files['a.html'],'v',0,0,lens=l) for l in ('behavior','design')]
        self.assertFalse(any(e['verb']=='shows' for e in behavior['edges']))
        self.assertEqual([e['size'] for e in design['edges']],[2])
        for page in [behavior,design]:
            counts=page['counts']
            self.assertEqual(counts['groups'],page['total']+counts['filtered_groups'])
            self.assertEqual(counts['sites'],sum(e['size'] for e in page['edges'])+counts['filtered_sites'])
        self.assertEqual(behavior['counts']['filtered_sites'],2)
    def test_scoped_handlers(self):
        g=WebIndex({'a.jsx':b'function ping(x){} function save(){} function App(){return <Pay onClick={save}/>;} function Pay(props){ping(props);return <button onClick={props.onClick}/>;} function unrelated(){}',
                    'index.html':b'<script type="module" src="./app.js"></script><button onclick="save()"></button>',
                    'app.js':b'function save(){}'})
        g.resolve()
        self.assertIn('unrelated',[g.nodes[e['target']]['name'] for e in g.links if e['verb']=='defines'])
        self.assertEqual([bool(e['target']) for e in g.links if e['verb']=='handles'],[True,True,False])
