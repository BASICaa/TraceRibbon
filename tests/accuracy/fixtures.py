"""Synthetic source only. Run via unittest discovery or checks/accuracy.py."""
import json
from pathlib import Path
from accuracy_scoring import score
from flowpilot_core.analysis import parse_file, resolve
from flowpilot_core.web import WebIndex
from flowpilot_core.dotnet import DotNetIndex
from flowpilot_core.godot import GodotIndex

PROJECT = b'<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType></PropertyGroup></Project>'
CASES = {
 'web': (WebIndex,'main.ts',b'function act(){}\nfunction run(){\n act(); {\n const act=()=>1;\n "\xc3\xa9"; act(); act(); }\r\n other.act();}\nfunction requestJson(url){return fetch(url)}\nrequestJson("/api/tasks")', 'calls'),
 'godot':(GodotIndex,'game.gd',b'func act():\n    pass\nfunc run():\n    act()\n    self.act()\n    other.act()\n','calls'),
 'python':(None,'main.py',b'def act(): pass\ndef run():\n    act()\nclass C:\n    def save(self): pass\n    def call(self,other):\n        self.save()\n        other.save()\n','calls'),
 'dotnet':(DotNetIndex,'Main.cs',b'class Helper{}\nclass Program : Helper {}\nclass Child : Helper {}\nclass Lost : External.Helper {}\n','inherits')
}


def index(cls, files):
    g = cls(files)
    g.resolve()
    return g


def ordering(reverse=False):
    for n in range(17):
        for family in ('web','dotnet'):
            if family == 'web':
                files = {f'{i}.png':b'' for i in range(n)}
                html = ''.join(f'<img src="./{p}">' for p in files)
                files.update({'index.html':(html+'<script src="./go.js"></script>').encode(),'go.js':b''})
                g, path, target = index(WebIndex,dict(reversed(files.items())) if reverse else files),'index.html','go.js'
            else:
                code = ''.join(f'class A{i}{{}}\n' for i in range(n))+'class Program{static void Main(){}}'
                sources = {'App.csproj':PROJECT,'P.cs':code.encode()}
                g = index(DotNetIndex,dict(reversed(sources.items())) if reverse else sources)
                path, target = 'P.cs','Program'
            page = g.view(g.files[path],1,0,0)
            names = [g.nodes[e['target']]['name'] for e in g.links if e['source']==g.files[path] and e['target']]
            pages = [g.view(g.files[path],1,i,0) for i in range(0,page['total'],8)]
            pos = next((i for i,p in enumerate(pages,1) if any(a['name']==target for a in p['items'])),None)
            yield [family,n,target in names,pos]


def on_first_page(graph, edge):
    page = graph.view(edge['source'], 'fixture', 0, 0)
    return any(site['occurrence'] == edge['occurrence']
               for group in page['edges'] for site in group['sites'])


def report(expected=None):
    if expected is None:
        expected = json.loads(Path(__file__).with_name('expected.json').read_text())
    labels, rows, stable = [], [], {}
    for family,(cls,path,body,verb) in CASES.items():
        def read(raw):
            if cls is None:
                file = parse_file(path,raw)
                return {s['id']:s for s in file['symbols']},resolve({path:file}),None
            files = {path:raw}
            if cls == DotNetIndex:
                files['App.csproj']=PROJECT
            if cls == WebIndex:
                files['api/tasks/route.ts']=b'export function GET(){}'
            graph = index(cls,files)
            return graph.nodes,graph.links,graph
        nodes, links, graph = read(body)
        shifted,_,_ = read(b'\n'+body)
        stable[family] = set(nodes)==set(shifted)
        # The independent ledger locates literal occurrences in source order.
        # Missing edges must not shift later labels onto the wrong calls.
        lines = body.splitlines(True)
        offsets, cursor = {}, {}
        start = 0
        for line, raw in enumerate(lines, 1):
            offsets[line] = start
            start += len(raw)
        sites = {}
        for line, token, truth in expected[family]:
            literal = token.encode()
            column = lines[line-1].index(literal, cursor.get(line, 0))
            cursor[line] = column + len(literal)
            start = offsets[line] + column
            site = [family,path,path,start,start+len(literal),verb]
            labels.append(site+[truth,1])
            sites[line,column] = site
        for e in links:
            if e['path'] != path or e.get('verb','calls') not in (verb,'base type'):
                continue
            if e['line'] not in cursor:
                continue
            site = sites[e['line'],e['column']]
            target = nodes.get(e['target'])
            name = f"{target['name']}@{target['line']}" if target else None
            visible = on_first_page(graph,e) if graph else None
            rows.append((site,name,visible,e.get('evidence','')))
    scores = score(labels,rows)
    # No graph.view for Python. Do not conflate an unmeasured surface with zero.
    scores['python/calls']['visible'] = None
    return dict(reversed_order=list(ordering(True)),discovery=discovery(),scores=scores, stable=stable, ordering=list(ordering()))


def discovery(times=None):
    from time import perf_counter
    from tempfile import TemporaryDirectory
    from flowpilot_core.explorer import Explorer
    from flowpilot_core.project import Project
    scene = b'[gd_scene format=3]\n[node name="Root" type="Node"]\n[connection signal="pressed" from="." to="." method="go"]'
    files = {'project.godot': b'[application]\nrun/main_scene="res://Main.tscn"\nrun/main_scene.demo="res://Demo.tscn"\n[autoload]\nBus="*res://Bus.gd"',
             'Main.tscn':scene,'Demo.tscn':scene,'Bus.gd':b'signal ready\n',
             'Embedded.tscn':b'[gd_scene format=3]\n[sub_resource type="GDScript" id="1"]\nscript/source = "func go():\\n    Bus.ready.emit()"\n'+scene.split(b'\n',1)[1].replace(b'[connection', b'script = SubResource("1")\n[connection'),
             'Large.tscn':scene.replace(b'[node',b'payload="'+b'x'*32769+b'"\n[node'),
             'Over.tscn':scene+b'\n;'+b'x'*524288}
    with TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        for name, raw in files.items():
            (root/name).write_bytes(raw)
        (root/'build.py').write_text('raise AssertionError()')
        doc,_ = Project(root).refresh()
        app = Explorer(root,doc['project_id'])
        summary = app.refresh()
        choice = summary['launch']['preferred']
        initial = app.web(key=choice['key'], layer=choice['layer']) if choice else app.search()
        web = index(WebIndex, {'main.ts':CASES['web'][2], 'api/tasks/route.ts':b'export function GET(){}'})
        view = app.web(layer='godot')
        started = perf_counter()
        app.refresh()
        again = app.web(layer='godot')
        if times is not None:
            times.append(round((perf_counter()-started)*1000,2))
        graph = app._godot
        def hits(g,path,verb):
            return sorted({e['line'] for e in g.links if e['path']==path and e['verb']==verb and e['target']})
        return dict(default_items=[x['name'] for x in initial['items']], launch=summary.get('launch'),
                    callback=hits(graph,'Embedded.tscn','connects'), bus=hits(graph,'Embedded.tscn','emits'),
                    routes=[e['line'] for e in web.links if e['path']=='main.ts' and
                            web.nodes.get(e['target'],{}).get('path')=='api/tasks/route.ts'],
                    focus=view['focus']['path'],omitted=view['omitted'], invalid=view['invalid'],
                    repeat=view['focus']==again['focus'],python=len(doc['index']['files']))
