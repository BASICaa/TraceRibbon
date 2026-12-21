import unittest

from flowpilot_core.godot import GodotIndex
from flowpilot_core.store import MapError
from accuracy.fixtures import index


class StructureTests(unittest.TestCase):
    def test_packed(self):
        prefix = '[gd_scene format=3]\r\n; é\r\n'.encode()
        packed = b'data = PackedByteArray("'+b'A'*600000+b'")'
        raw = prefix+packed+b'\r\ntext = "a \\" b\n[connection signal=\\"fake\\"]\nend"\n[connection signal="go" to="."]'
        graph = index(GodotIndex, {'a.tscn':raw, 'bad.tscn':b'[gd_scene]\na="broken'})
        self.assertEqual(graph.errors, {'bad.tscn'})
        self.assertEqual([e['line'] for e in graph.links], [7])
        self.assertEqual(graph.skipped_ranges['a.tscn'], ((3,len(prefix),len(prefix)+len(packed)),))
        with self.assertRaisesRegex(MapError, 'cancelled'):
            GodotIndex({'a.tscn':raw}, cancelled=lambda: True)

    def test_quoted_and_cr(self):
        graph = index(GodotIndex, {'big.tscn':b'[gd_scene format=3]'+b'\r'*150002,
            's.tscn':b'[gd_scene format=3]\n[ext_resource path="res://a.gd" id="1"]\ntext="ExtResource(1)"\nreal=ExtResource("1")', 'a.gd':b'extends Node'})
        self.assertIn('big.tscn',graph.errors)
        self.assertEqual([e['line'] for e in graph.links if e['verb']=='uses'],[4])

class Signals(unittest.TestCase):
    def test_hub(self):
        from flowpilot_core.evidence import _signals
        files = {'project.godot':b'[autoload]\nBus="*res://bus.gd"',
                 'bus.gd':b'signal tick\nfunc load_scene(path):\n    pass',
                 'a.gd':b'func act():\n    Bus.connect("tick", act)\n    Bus.tick.emit()\n    Bus.load_scene(p)\n',
                 'x.tscn':b'[gd_scene format=3]\n[sub_resource type="GDScript" id="1"]\nscript/source = "func listen():\n    Bus.emit_signal(\\"tick\\")\n"\n[node name="Base" type="Node"]\nscript = SubResource("1")',
                 'child.tscn':b'[gd_scene format=3]\n[ext_resource path="res://x.tscn" id="1"]\n[node name="Child" instance=ExtResource("1")]\n[connection signal="go" to="." method="listen"]'}
        g = index(GodotIndex,files)
        _, rows, _ = _signals(files,'bus.gd',0)
        self.assertEqual(sorted((r['path'],r['line']) for r in rows), [('a.gd',2),('a.gd',3),('x.tscn',4)])
        self.assertTrue(any(e['verb']=='calls' and g.nodes[e['target']]['name']=='load_scene' for e in g.links))
        self.assertTrue(any(e['verb']=='connects' and e['path']=='child.tscn' and g.nodes[e['target']]['line']==3 for e in g.links))

    def test_encoded_and_shadow(self):
        files = {'project.godot':b'[autoload]\nBus="*res://bus.gd"', 'bus.gd':b'signal tick',
                 'a.gd':b'func act(Bus):\n    Bus.tick.emit()\nfunc another():\n    var Bus = fake\n    Bus.tick.emit()',
                 'x.tscn':b'[gd_scene format=3]\n[sub_resource type="GDScript" id="1"]\nscript/source = "extends Node\\nfunc go():\\n    Bus.tick.emit()\\n"'}
        g = index(GodotIndex,files)
        site, = [e for e in g.links if e['verb']=='emits']
        self.assertEqual((site['path'],site['line'],g.nodes[site['source']]['line']),('x.tscn',3,3))

class JavaScript(unittest.TestCase):
    def test_scopes_and_barrels(self):
        from flowpilot_core.web import WebIndex
        g = index(WebIndex, {'lib.ts':b'export function save(){}',
            'api.ts':b'export {save as submit} from "./lib"',
            'main.ts':b'import {submit as send} from "./api";\nfunction act(){}\nfunction run(){act(); {const act=()=>1; act()} send(); obj[k]()}\nclass C { start(){this.end()} end(){} }'})
        calls = [e for e in g.links if e['verb']=='calls']
        self.assertEqual([(g.nodes[e['target']]['name'],g.nodes[e['target']]['line']) for e in calls if e['target']],
                         [('act',2),('act',3),('save',1),('end',4)])
        self.assertEqual(calls[3]['detail'],'Computed property')
        self.assertNotEqual(calls[0]['column'],calls[1]['column'])
        self.assertEqual(g.semantic['mode'],'syntax')

    def test_uncertain_bindings(self):
        from flowpilot_core.web import WebIndex
        for code in ('function f(){} function run(){ const {f}=obj; f() }',
                     'function f(x:string):string; function f(x:any){return x} f(1)'):
            g = index(WebIndex, {'a.ts':code.encode()})
            self.assertFalse(any(e['target'] for e in g.links if e['verb']=='calls'))
        g = index(WebIndex, {'a.ts':b'function f(){}\nfunction run(){ { var f=()=>0; } f(); }'})
        self.assertEqual([g.nodes[e['target']]['line'] for e in g.links if e['verb']=='calls'], [2])

    def test_scoped_methods(self):
        from flowpilot_core.web import WebIndex
        for block in ('for(const f of xs) f();','try{}catch({f}){f()}'):
            g = index(WebIndex, {'a.ts':('function f(){} function run(){'+block+' f()}').encode()})
            self.assertEqual([bool(e['target']) for e in g.links if e['verb']=='calls'],[False,True])
        for member in ('static f(){}','f(x:string):string; f(x:any){return x}'):
            g = index(WebIndex, {'a.ts':('class A {'+member+' run(){this.f(1)}}').encode()})
            self.assertFalse(any(e['target'] for e in g.links if e['verb']=='calls'))
        g = index(WebIndex, {'a.ts':b'function f(){} const x=function f(){f()};x()'})
        self.assertEqual([g.nodes[e['target']]['name'] for e in g.links if e['verb']=='calls'],['x','x'])

class Python(unittest.TestCase):
    def test_receivers(self):
        from flowpilot_core.analysis import parse_file, resolve
        body = b"""class A:
    def save(self): pass
    def go(self): self.save()
    @classmethod
    def again(cls): cls.save()
class B:
    def save(self): pass
class C(A):
    def call(self): self.save()
x=C()
x.save()
getattr(x,'save')()
"""
        def targets(raw):
            record = parse_file('x.py',raw)
            names = {s['id']:s['name'] for s in record['symbols']}
            return [names.get(c['target']) for c in resolve({'x.py':record}) if c['expression'].endswith('.save')]
        self.assertEqual(targets(body),['x.A.save']*4)
        self.assertEqual(targets(body+b'A.save = mock\n'),[None]*4)
        self.assertEqual(targets(body+b'setattr(A, "save", mock)\n'),[None]*4)
        files = {'lib.py':parse_file('lib.py', body),
                 'app.py':parse_file('app.py',b'from lib import A as Owner\nx=Owner()\nx.save()\n')}
        self.assertEqual(resolve(files)[-1]['target'],files['lib.py']['symbols'][2]['id'])
        files['patch.py'] = parse_file('patch.py',b'from lib import A\nA.save = stub')
        self.assertIsNone(next(c for c in resolve(files) if c['path']=='app.py' and c['expression']=='x.save')['target'])
        self.assertIsNone(targets(body+b'class D(A):\n    def save(self): pass\n')[0])
        self.assertIsNone(targets(body+b'class D:\n    def f(self): self.a=A(); self.a.save=stub\n')[0])
        for expr in (b'match x:\n            case {**self}: self.save()',
                     b'[(self:=x) for x in xs]\n        self.save()'):
            self.assertIsNone(targets(body.replace(b'go(self): self.save()',b'go(self):\n        '+expr))[0])

class DotNet(unittest.TestCase):
    def test_partial_overloads(self):
        from flowpilot_core.dotnet import DotNetIndex
        files = {'app.csproj':b'<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFrameworks>net8.0;net9.0</TargetFrameworks><OutputType>Exe</OutputType></PropertyGroup></Project>',
                 'a.cs':b'namespace App; partial class A { void Save(int n){} void Save(string n){} }',
                 'b.cs':b'namespace App; partial class A { void Run(int x){Save(1); this.Save("a"); Save(x);} }',
                 'c.cs':b'namespace Other; class A { void Save(int n){} }'}
        g = index(DotNetIndex,files)
        project = g.nodes[g.files['app.csproj']]
        self.assertTrue(project['startup'])
        self.assertEqual(project['frameworks'],('net8.0','net9.0'))
        calls = [e for e in g.links if e['verb']=='calls']
        self.assertEqual([g.nodes[e['target']]['signature'] for e in calls[:2]],['Save(int)','Save(string)'])
        self.assertIsNone(calls[2]['target'])
        self.assertEqual(set(calls[2]['candidates']),{e['target'] for e in calls[:2]})
        self.assertIn('syntax only',g.semantic['reason'])
        files['a.cs']=b'#if FEATURE\n'+files['a.cs']+b'\n#endif'
        g = index(DotNetIndex,files)
        self.assertTrue(all(not e['target'] and 'conditional' in e['detail'] for e in g.links if e['verb']=='calls'))
    def test_unsupported_dispatch(self):
        from flowpilot_core.dotnet import DotNetIndex
        for src in (
            b'\xef\xbb\xbf#if X\nclass A {void Run(){Save(1);} void Save(int n){}}\n#endif',
            b'class A { void Save(int n){} void Run(){System.Action<System.Action<int>> call=Save=>Save(1);} }',
            b'interface I{void Save(int n);} class Base{public void Save(int n){}} class A:Base,I{void I.Save(int n){} void Run(){Save(1);} }'):
            graph = index(DotNetIndex,{'a.cs':src})
            self.assertEqual([e['target'] for e in graph.links if e['verb']=='calls'],[None])
        graph = index(DotNetIndex,{'a.cs':b'class X{} namespace N { class X{} namespace M { class A { X Run()=>null; } } }'})
        target = next(e['target'] for e in graph.links if e['verb']=='returns')
        self.assertEqual(graph.nodes[target]['namespace'],'N')

class ResolutionReview(unittest.TestCase):
    def test_dictionary_payload(self):
        raw = (b'[gd_scene format=3]\n[node name="A" type="Node"]\nmetadata/bytes = {\n"blob": PackedByteArray('
               + b'1, '*20000+b'1)\n}\n[connection signal="ready" from="." to="." method="queue_free"]')
        graph = index(GodotIndex,{'a.tscn':raw})
        self.assertFalse(graph.errors)
        self.assertIn(6,[e['line'] for e in graph.links if e['verb']=='signals'])

    def test_signal_scope_and_ports(self):
        from flowpilot_core.web import WebIndex
        raw = (b'signal hit\nfunc done(): pass\nfunc go(hit: Signal):\n    hit.emit()\n'
               b'func start(done: Callable):\n    hit.connect(done)\nfunc setup(): self.connect("hit",done)\n'
               b'func send(): hit.emit()\n'+b'    hit.emit()\n'*18)
        g = index(GodotIndex,{'a.gd':raw})
        self.assertFalse(any(e['target'] for e in g.links if e['line'] in (4,6)))
        multi = index(GodotIndex,{'a.gd':raw.replace(b'(hit: Signal)',b'(\n hit: Signal\n)').replace(b'(done: Callable)',b'(\n done: Callable\n)')})
        self.assertFalse(any(e['target'] for e in multi.links if e['line'] in (6,10)))
        key = next(k for k,n in g.nodes.items() if n['type']=='signal')
        self.assertEqual(g.view(key,'v',0,0)['ports'],{'connects':2,'emits':19})
        self.assertTrue(any(e['target'] and e['line']==7 for e in g.links))
        self.assertEqual([len(WebIndex.view(g,key,'v',i,0,'emits')['edges']) for i in (0,8,16)],[8,8,3])

    def test_removed_script(self):
        files = {'base.gd':b'func go(): pass',
                 'base.tscn':b'[gd_scene format=3]\n[ext_resource type="Script" path="res://base.gd" id="1"]\n[node name="A" type="Node"]\nscript = ExtResource("1")',
                 'child.tscn':b'[gd_scene format=3]\n[ext_resource type="PackedScene" path="res://base.tscn" id="1"]\n[node name="A" instance=ExtResource("1")]\nscript = null\n[connection signal="ready" from="." to="." method="go"]'}
        g = index(GodotIndex, files)
        self.assertIsNone(g.receiver('child.tscn','.'))

    def test_lexical_and_same_line(self):
        from flowpilot_core.web import WebIndex
        for raw in (b'function f(){} function g(){} [f]=[g]; f()', b'function f(){} function g(){} for(f of [g]){}f()',
                    b'function f(){} function* run(f){f()}',b'function f(){} function g(){} f=g; f()',
                    b'class A { f(){} run(){return function(this:B){this.f()}} } class B {f(){}}'):
            g = index(WebIndex,{'a.ts':raw})
            self.assertEqual([e['target'] for e in g.links if e['verb']=='calls'],[None])
        self.assertEqual(len({tuple(n['name_span']) for n in g.nodes.values() if n['name']=='f'}),2)

    def test_dynamic_python(self):
        from flowpilot_core.analysis import parse_file,resolve
        base = b'class A:\n    def save(self): pass\n'
        for raw,expected in [(base+b'with patch("a.A.save"):\n    A().save()',False),
                             (b'class B:\n    def __new__(cls):return Other()\nclass A(B):\n    def save(self):pass\nA().save()',False),
                             (base+b"with patch.object(A,'save'):\n    A().save()",False),
                             (base+b'    def __new__(cls): return B()\nA().save()',False),
                             (base+b'x=A()\nx.__class__=B\nx.save()',False),
                             (base+b'def apply(obj,k,v): setattr(obj,k,v)\nA().save()',True)]:
            calls = resolve({'a.py':parse_file('a.py',raw)})
            self.assertEqual([bool(e['target']) for e in calls if e['expression'].endswith('.save')],[expected])

    def test_inherited_overload(self):
        from flowpilot_core.dotnet import DotNetIndex
        raw = b'class B {protected void Save(int n){}} class A:B {void Save(string n){} void Run(int x){Save(x);}}'
        g = index(DotNetIndex,{'a.cs':raw})
        self.assertEqual([e['target'] for e in g.links if e['verb']=='calls'],[None])

    def test_budget_isolation(self):
        from unittest.mock import patch
        from flowpilot_core.evidence import _routes
        from flowpilot_core.web import bounded_web
        files = {'a/large.ts':b'function f(){} '*10,'z/main.ts':b'fetch("/api/status")'}
        with patch('flowpilot_core.web.MAX_NODES',5):
            g,active = bounded_web(files)
            self.assertTrue(g.clipped)
            self.assertIn('z/main.ts',active)
            _,rows,partial = _routes(files,'z/main.ts',0)
            self.assertTrue(partial)
            self.assertEqual(next(rows)['relation'],'requests')
        with patch('flowpilot_core.web.MAX_REFS',5):
            files['a/large.ts'] = b'f();'*10
            _,rows,partial = _routes(files,'z/main.ts',0)
            self.assertEqual(next(rows)['relation'],'requests')
