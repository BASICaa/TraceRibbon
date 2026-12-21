import unittest
from accuracy.fixtures import ordering, index
from flowpilot_core.web import WebIndex
from flowpilot_core.godot import GodotIndex


class EvidenceTests(unittest.TestCase):
    def test_rank(self):
        for reverse in [False,True]:
            self.assertEqual(sum(p==1 for *_,p in ordering(reverse)),34)

    def test_boundary(self):
        code = b'export function GET(){ return fetch("/rates") }'
        files = {'app/api/data/route.ts':code,'main.ts':b'function load(){ fetch("/api/data") }'}
        g = index(WebIndex,files)
        requests = {n['name']:n for n in g.nodes.values() if n['type']=='request'}
        self.assertIn('server request',requests['/rates']['roles'])
        self.assertIn('request',requests['/api/data']['roles'])
        page = g.view(requests['/api/data']['id'],'a',0,0)
        self.assertEqual(page['evidence'],'static')
        self.assertEqual({e['status'] for e in page['edges']},{'candidate','resolved'})
        files['src/app/api/data/route.js']=code
        g = index(WebIndex,files)
        match, = [e for e in g.links if e.get('candidate')]
        self.assertEqual(match['status'],'ambiguous')
        self.assertIsNone(match['target'])
        files['main.ts']=b'function load(){fetch("/api/data",{method:"POST"})}'
        self.assertFalse(any(e.get('candidate') for e in index(WebIndex,files).links))

    def test_no_default_or_prefix_match(self):
        for name, suffix, export in [('data','','default '), ('a'*115,'other','')]:
            g = index(WebIndex,{
                f'app/api/{name}/route.ts':f'export {export}function GET(){{return fetch("/rates")}}'.encode(),
                'main.ts':f'fetch("/api/{name}{suffix}")'.encode()})
            self.assertFalse(any(e.get('candidate') for e in g.links))
            if export:
                self.assertFalse(any(n.get('handler') for n in g.nodes.values()))

    def test_local_fetch(self):
        for binding in ('const {fetch}=fake', 'const {get:fetch}=fake', 'const [fetch]=fake',
                        'import * as fetch from "./local"', 'const fetch=mock'):
            g = index(WebIndex, {'app/api/users/route.ts':b'export function GET(){}',
                                  'main.ts':(binding+'; fetch("/api/users")').encode()})
            self.assertFalse(any(e.get('candidate') or e['verb']=='requests' for e in g.links), binding)
            self.assertTrue(any(e['status']=='unresolved' and 'unverified' in e['detail'] for e in g.links))

    def test_fetch_binding_positions(self):
        for ext in (".js", ".ts"):
            for prefix, expected in (("import {fetch as alias} from './local';", True),
                                     ("import {alias as fetch} from './local';", False),
                                     ("const {fetch:other}=fake;", True),
                                     ("function run(fn=fetch){", True),
                                     ("function run(fetch=other){", False)):
                code = prefix+'fetch("/api/users")'+('}' if prefix.endswith('{') else '')
                graph = index(WebIndex, {'app/api/users/route.ts':b'export function GET(){}',
                                         'main'+ext:code.encode()})
                self.assertEqual(any(e.get('candidate') for e in graph.links), expected, code)

    def test_runtime_fetch_bindings(self):
        for ext in (".js", ".ts"):
            for prefix, expect in [('for(var fetch of list){}',False), ('for(var fetch in list){}',False),
                                   ('for(let fetch of list){}',True), ('for(const fetch in list){}',True),
                                   ('fetch=mock;',False), ('globalThis.fetch=mock;',False),
                                   ('const C=class fetch { run(){fetch("/api/users")} };',True)]:
                g = index(WebIndex, {'app/api/users/route.ts':b'export function GET(){}',
                                    'main'+ext:('function run(){'+prefix+'\nfetch("/api/users")}').encode()})
                self.assertEqual([e['line'] for e in g.links if e.get('candidate')], [2] if expect else [], prefix)
        for clause in ('type {fetch}', '{type fetch}', 'type {foo as fetch}', 'type fetch'):
            g = index(WebIndex, {'app/api/users/route.ts':b'export function GET(){}',
                                 'main.ts':('import '+clause+' from "./types"; fetch("/api/users")').encode()})
            self.assertTrue(any(e.get('candidate') for e in g.links), clause)

    def test_fetch_scopes(self):
        for code in ('class App { run(fetch){fetch("/api/users")} }',
                     '{const {fetch}=mock;fetch("/api/users")}',
                     'try {} catch(fetch){fetch("/api/users")}'):
            graph = index(WebIndex, {'app/api/users/route.ts':b'export function GET(){}',
                                    'main.ts':(code+'\nfetch("/api/users")').encode()})
            self.assertEqual([e['line'] for e in graph.links if e.get('candidate')], [2])
            self.assertEqual([e['line'] for e in graph.links if 'unverified' in e['detail']], [1])

    def test_signal(self):
        g = index(GodotIndex,{'game.gd':b'signal tick\nfunc send():\n    tick.emit()\nfunc setup():\n    tick.connect(send)\n',
            'bad.tscn':b'[gd_scene format=3]\n[node name="A" type="Node"]\n[connection signal="go" from="." to="." method="missing"]'})
        send, = [n for n in g.nodes.values() if n['name']=='send']
        self.assertEqual(set(send['roles']),{'emitter','listener'})
        self.assertEqual(send['type'],'function')
        self.assertEqual(send['roles']['listener']['line'],5)
        self.assertTrue(any(e['verb']=='signals' and e['status']=='unresolved' for e in g.links))

    def test_diagnostics(self):
        g = index(WebIndex,{'a.ts':b'function other(){}\nfunction run(){'+b'other();'*15+b'}'})
        key = next(n['id'] for n in g.nodes.values() if n['name']=='run')
        d = g.view(key,'v',0,2)['diagnostics']
        self.assertEqual((d['omitted'],d['truncated_sites']),(2,3))

class WrapperEvidence(unittest.TestCase):
    def test_scoped_http(self):
        files = {'a/api.ts':b'export function send(url:string,method="GET"){return fetch(url,{method})}',
                 'a/entry.tsx':b'import {send as go} from "./api"; async function run(){await go<T>("/api/users");go("/api/users");go("/api/users","POST");go(url);fetch("/api/users/1",{method:"POST"})}',
                 'a/src/app/api/users/route.ts':b'export function GET(){return fetch("/out")}',
                 'a/src/app/api/users/[id]/route.ts':b'export function POST(){}',
                 'b/app/api/users/route.ts':b'export function GET(){}',
                 'c/main.ts':b'fetch("/api/users");fetch("https://other/api/users")'}
        graph = index(WebIndex,files)
        self.assertEqual(graph.http_summary,dict(sites=3,endpoints=2,wrapper_sites=2,wrapper_endpoints=1))
        for edge in graph.links:
            if edge['verb']=='possible route':
                self.assertEqual(edge['status'],'candidate')
                self.assertTrue(graph.nodes[edge['target']]['path'].startswith('a/'))
        files['a/api.ts']=b'export function send(url,method){return fetch(url,{method, ...options})}'
        self.assertEqual(index(WebIndex,files).http_summary['wrapper_sites'],0)
    def test_shadow_and_precedence(self):
        for body in ('for(const url of paths){fetch(url)}','try{}catch(url){return fetch(url)}'):
            g = index(WebIndex,{'x.js':('function send(url){'+body+'}send("/api/users/new")').encode(),
                                'app/api/users/[id]/route.js':b'export function GET(){}'})
            self.assertEqual(g.http_summary['sites'],0)
        files = {'app/api/users/[id]/route.js':b'export function GET(){}',
                 'app/api/users/new/route.js':b'export function POST(){}',
                 'x.js':b'fetch("/api/users/new")'}
        self.assertEqual(index(WebIndex,files).http_summary['sites'],0)
        files['app/api/users/new/route.js']=b'export const POST = () => {}'
        self.assertEqual(index(WebIndex,files).http_summary['sites'],0)

class FrameworkReview(unittest.TestCase):
    def test_scoped_layout(self):
        files={'src/app/layout.tsx':b'import "./globals.css"',
               'src/app/globals.css':b'@import "./nested.css";.both{}',
               'src/app/nested.css':b'@import "./globals.css";.both{}.unique{}',
               'src/widget.tsx':b'function Widget(){return <button className="both unique"/>}',
               'b/src/app/page.tsx':b'function Page(){return <button className="unique"/>}'}
        g=index(WebIndex,files)
        links=[e for e in g.links if e['verb']=='styles']
        self.assertEqual([e['status'] for e in links],['ambiguous','candidate','unresolved'])
        self.assertEqual(len(links[0]['candidates']),2)

    def test_prop_identity(self):
        for pay,props,status in [
            ('props','onClick={save} {...overrides}','unresolved'),
            ('props','onClick={()=>save()}','candidate'),
            ('{onClick}','onClick={save}','candidate')]:
            callback = 'props.onClick' if pay=='props' else 'onClick'
            raw = 'function save(){} function Pay('+pay+'){return <button onClick={'+callback+'}/>} function Page(){return <Pay '+props+'/>}'
            g=index(WebIndex,{'a.jsx':raw.encode()})
            self.assertEqual(next(e['status'] for e in g.links if g.nodes[e['source']]['name']=='button'),status)
        for raw in (b'function Page(){return <button onClick={save} {...{onClick:cancel}}/>} function save(){}',
                    b'function save(){} function Pay(){const props={onClick:cancel};return <button onClick={props.onClick}/>} function Page(){return <Pay onClick={save}/>}'):
            g=index(WebIndex,{'a.jsx':raw})
            self.assertFalse(any(e['target'] for e in g.links if g.nodes[e['source']]['name']=='button'))

    def test_http_and_server(self):
        g=index(WebIndex,{'client.js':b'function send(url){function url(){};return fetch(url)}send("/api/x")',
                          'app/api/x/route.js':b'import {helper} from "./worker";export function GET(){return helper()}',
                          'app/api/x/worker.js':b'export function helper(){return fetch("https://example.test/")}'})
        self.assertEqual(g.http_summary['sites'],0)
        self.assertIn('server request',next(n['roles'] for n in g.nodes.values() if n['type']=='request'))

    def test_shared_client_helper(self):
        for caller in ('helper()', 'export function App(){return helper()}'):
            files={'app/api/x/route.js':b'import {helper} from "./worker";export function GET(){return helper()}',
                   'app/api/x/worker.js':b'export function helper(){return fetch("https://example.test/")}',
                   'app/api/x/client.jsx':('/* comment */ "use strict"; "use client";import {helper} from "./worker";'+caller).encode()}
            g=index(WebIndex,files)
            self.assertNotIn('server request',next(n['roles'] for n in g.nodes.values() if n['type']=='request'))

    def test_private_defaults(self):
        from flowpilot_core.evidence import _routes
        for fn in ('()=>fetch("/safe")','function(){return fetch("/safe")}'):
            files={'a.js':('const {token="PRIVATE_CONFIG"} = '+fn).encode()}
            g=index(WebIndex,files)
            self.assertNotIn('PRIVATE_CONFIG',str(g.nodes))
            self.assertNotIn('PRIVATE_CONFIG',str(list(_routes(files,'a.js',0)[1])))

    def test_scope_and_mixed_writes(self):
        g=index(WebIndex,{'a.js':b'import {useMemo as useState} from "react";function A(process){const [x,f]=useState(()=>[1,console.log],[]);f(1);return process.env.MODE}'})
        self.assertFalse(any(e['verb'] in ('writes','references') and e['target'] for e in g.links))
        g=index(WebIndex,{'a.js':b'function save(){if(flag)localStorage.setItem("a",1);localStorage.setItem("a",2)}'})
        key=next(k for k,n in g.nodes.items() if n['name']=='save')
        write=next(e for e in g.view(key,'v',0,0)['edges'] if e['verb']=='writes')
        self.assertEqual((write['guarded'],write['size']),(1,2))

class RankReview(unittest.TestCase):
    def test_control_and_paging(self):
        from flowpilot_core.web import catalog_hits
        scene = b'[gd_scene format=3]\n[node name="StartGame" type="Node"]\n[node name="StartGame" type="Button" parent="."]'
        g=index(GodotIndex,{'menu.tscn':scene})
        self.assertEqual(catalog_hits(g.resources,'Start Game')[0]['type'],'Button')
        files={str(i)+'.png':b'' for i in range(25)}
        files['index.html']=(''.join(f'<img src="./{p}">' for p in files)+'<script src="./go.js"></script>').encode()
        files['go.js']=b''
        def pages(files):
            g=index(WebIndex,files)
            return [n['name'] for start in range(0,26,8) for n in g.view(g.files['index.html'],1,start,0)['items'] if not n.get('anchor')]
        self.assertEqual(pages(files),pages(dict(reversed(files.items()))))
        self.assertCountEqual(pages(files),set(files)-{'index.html'})

class ActionReview(unittest.TestCase):
    def test_choice_status(self):
        from flowpilot_core.web import action_choices
        g=index(WebIndex,{'client.js':b'function a(){a();fetch("/api/status");missing()}',
                          'app/api/status/route.js':b'export function GET(){}'})
        a=next(n for n in g.nodes.values() if n['name']=='a')
        steps=action_choices(g,a['id'],0)['steps']
        self.assertIn(a['id'],[s['target'] for s in steps])
        request=next(s['target'] for s in steps if s['verb']=='requests')
        self.assertEqual(action_choices(g,request,0)['steps'][0]['status'],'candidate')
        self.assertTrue(any(not s['target'] for s in steps))

class OutlineReview(unittest.TestCase):
    def test_scoped_methods(self):
        from flowpilot_core.outline import describe
        from accuracy.fixtures import DotNetIndex,PROJECT
        for cls,files in [
            (WebIndex,{'a.ts':b'class A{ run(x:number){return x?1:2} go(){this.run(1)}} class B{run(y:string){throw "PRIVATE"} stop(){this.run("PRIVATE")}}'}),
            (DotNetIndex,{'a.csproj':PROJECT,'a.cs':b'class A{ int Run(int x){return x>0?1:2;} int Go(){return Run(1);} } class B{void Run(string y){throw new Exception("PRIVATE");} void Stop(){Run("PRIVATE");}}'})]:
            g=index(cls,files)
            a,b=sorted([describe(g,k) for k,n in g.nodes.items() if n['name'].lower()=='run'],key=lambda d:d['item']['name'])
            self.assertNotEqual(a['steps'][0]['text'],b['steps'][0]['text'])
            self.assertEqual([s['text'] for s in a['steps'] if s['kind']=='Outcome'],['1','2'])
            self.assertNotIn('PRIVATE',str(b))
            self.assertEqual([d['inbound'][0]['name'].lower() for d in (a,b)],['go','stop'])
    def test_signal(self):
        from flowpilot_core.outline import describe
        g=index(GodotIndex,{'a.gd':b'signal fire(x)\nfunc go():\n fire.connect(stop)\nfunc stop():\n pass'})
        d=describe(g,next(k for k,n in g.nodes.items() if n['name']=='fire'))
        self.assertIn('unknown',d['steps'][0]['text'])
        self.assertEqual(d['outbound'][0]['name'],'stop')

    def test_masked_outlines(self):
        from flowpilot_core.outline import describe
        g=index(WebIndex,{'A.vue':b'<template><button @click="save">PRIVATE_HTML</button></template>\n<script setup>\nconst save=()=>localStorage.setItem("PRIVATE_KEY","PRIVATE_VALUE")\n</script>'})
        for k,n in g.nodes.items():
            if n["type"] in ("component","function"):
                self.assertNotIn("PRIVATE",str(describe(g,k)))
        for src in (b'func run(\n    x: int,\n    y: int\n) -> int:\n    return 1 if x else 2',
                    b'func run(x: int) -> int: return 1 if x else 2',
                    b'func run(x: int):\n    return "PRIVATE" if x else "PRIVATE2"'):
            g=index(GodotIndex,{'a.gd':src})
            d=describe(g,next(k for k,n in g.nodes.items() if n['name']=='run'))
            self.assertNotIn("PRIVATE",str(d))
            self.assertEqual(d['steps'][0]['text'],'x · int')
            self.assertEqual(sum(s['kind']=='Outcome' for s in d['steps']),2)
            if b'->' in src:
                self.assertEqual(d['annotation'],'int')

class CanvasReview(unittest.TestCase):
    def test_mask_and_members(self):
        from flowpilot_core.outline import describe
        for path in ('A.Vue','A.VUE'):
            g=index(WebIndex,{path:b'<template>PRIVATE</template><script setup>const a="PRIVATE"</script>'})
            k=next(k for k,n in g.nodes.items() if n['type']=='component')
            self.assertNotIn('PRIVATE',str(describe(g,k)))
        g=index(GodotIndex,{'a.gd':b'func act():\n save("PRIVATE") # PRIVATE\nfunc save(v):\n pass'})
        k=next(k for k,n in g.nodes.items() if n['name']=='act')
        self.assertNotIn('PRIVATE',str(g.view(k,'v',0,0)['edges']))
        g=index(WebIndex,{'a.ts':b'class A {} class B extends A{run(x:number){return ~x}}'})
        d=describe(g,next(k for k,n in g.nodes.items() if n['name']=='B'))
        self.assertEqual([x['name'] for x in d['declared']],['run'])
        self.assertIn('extends',[x['verb'] for x in d['outbound']])
        self.assertIn('return ~x',describe(g,d['declared'][0]['id'])['item']['source'])

    def test_guards(self):
        from accuracy.fixtures import DotNetIndex,PROJECT
        from flowpilot_core.outline import describe
        from flowpilot_core.web import action_choices
        for cls,files in [(WebIndex,{'a.ts':b'function yes(){} function no(){} function run(ok:boolean){if(ok){yes();return 1}else{no();return 2}}'}),
                          (DotNetIndex,{'a.csproj':PROJECT,'a.cs':b'class A{void Yes(){} void No(){} int Run(bool ok){if(ok){Yes();return 1;}else{No();return 2;}}}'}),
                          (GodotIndex,{'a.gd':b'func yes():\n pass\nfunc no():\n pass\nfunc run(ok):\n if ok:\n  yes()\n  return 1\n else:\n  no()\n  return 2'})]:
            g=index(cls,files)
            k=next(k for k,n in g.nodes.items() if n['name'].lower()=='run')
            for sites in (action_choices(g,k,0)['steps'],[s for s in describe(g,k)['steps'] if s['kind']=='Return']):
                self.assertEqual([s['guard'].split()[0] for s in sites],['then','else'])
