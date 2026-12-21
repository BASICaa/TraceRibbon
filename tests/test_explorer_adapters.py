import json
from pathlib import Path
import tempfile
import unittest

from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project
from flowpilot_core.store import MapError
from flowpilot_core.dotnet import DotNetIndex


PROJECT = '<Project Sdk="Microsoft.NET.Sdk"/>'
DOTNET = {
    'Shop.sln': 'Project("{a}") = "App", "App\\App.csproj", "{b}"\nEndProject\n',
    'App/App.csproj': '''<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup><OutputType>Exe</OutputType><Private>PRIVATE</Private></PropertyGroup>
  <ItemGroup><ProjectReference Include="../Domain/Domain.csproj" /></ItemGroup>
</Project>''',
    'App/Start.cs': 'using Domain; namespace Shop; public class Startup { public IQuote Quote {get;set;} }',
    'Domain/Domain.csproj': PROJECT,
    'Domain/Quote.cs': '''namespace Domain;
public record Order(decimal Price);
public interface IQuote { int Get(Order o); }
public class Base {}
public class Quote : Base, IQuote {
    public int Get(Order o) => 0;
    private const string Ignored = "PRIVATE";
}''',
    'Other/Other.csproj': PROJECT,
    'Other/Other.cs': 'namespace Domain; public class Order {}',
    'Domain/obj/Generated.cs': 'class PRIVATE {}',
    'Domain/skip.g.cs': 'class PRIVATE {}',
    'app.py': 'def hello(): return 1',
}


class AdapterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for path, value in DOTNET.items():
            file = self.root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(value)
        doc, _ = Project(self.root).refresh()
        self.app = Explorer(self.root, doc['project_id'])
        self.app.refresh()

    def net(self, **args):
        return self.app.action('web', self.app.version, dict(layer='dotnet', **args))

    def test_solution(self):
        page = self.net()
        self.assertEqual(page['focus']['type'], 'solution')
        self.assertTrue(self.app.browse('areas')['dotnet'])
        rev = page['revision']
        for name in ['App.csproj', 'Domain.csproj', 'Quote.cs', 'Quote']:
            item = next(i for i in page['items'] if i['name'] == name)
            page = self.net(key=item['id'], revision=rev)
            if name == 'Domain.csproj':
                self.assertEqual(page['focus']['type'], 'class library')
        edges = {e['label']:e for e in page['edges']}
        self.assertTrue({'inherits','implements','accepts'} <= edges.keys())
        self.assertEqual(edges['implements']['sites'][0]['line'], 5)
        self.assertEqual(self.app._dotnet.nodes[edges['accepts']['target']]['type'], 'record')
        self.assertEqual(self.net(catalog='interface')['total'], 1)
        startup = self.net(catalog='Startup')['resources'][0]
        self.assertIn('IQuote', [i['name'] for i in self.net(key=startup['id'])['items']])
        for key in self.app._dotnet.nodes:
            self.assertNotIn('PRIVATE', json.dumps(self.net(key=key)))
        self.assertNotIn('Quote.cs', json.dumps(self.app.project.read()))

    def test_duplicate_and_incremental_removal(self):
        page = self.net()
        old = self.app._dotnet
        previous = self.app.version.copy()
        path = self.root / 'Domain/Other.cs'
        path.write_text('namespace Domain; public class Order {}')
        with self.assertRaisesRegex(MapError, 'dotnet_changed'):
            self.net(revision=page['revision'])
        new = self.net()
        self.assertEqual(new['reused'], len(old.parsed))
        edges = [e for e in self.app._dotnet.links if e['verb']=='accepts']
        self.assertEqual(len(edges), 2)
        self.assertTrue(all(not e['target'] and e['detail']=='Ambiguous · Order' for e in edges))
        path.write_text('namespace Domain; public class Another {}')
        self.assertEqual(self.net()['reused'], len(old.parsed))
        self.assertTrue(all(e['target'] for e in self.app._dotnet.links if e['verb']=='accepts'))
        path.unlink()
        self.assertEqual(self.net()['revision'], page['revision'])
        self.assertEqual(self.app.version, previous)

    def test_boundaries(self):
        graph = DotNetIndex({
            'bad.csproj': b'<!DOCTYPE Project><Project/>',
            'wrong.cs': b'class Broken {',
            'src/X.csproj': b'<Project Sdk="sdk"><ItemGroup><ProjectReference Condition="maybe" Include="../Y.csproj"/><ProjectReference Include="../../PRIVATE.csproj"/></ItemGroup></Project>',
            'src/B.csproj': PROJECT.encode(),
            'src/Test.cs': b'class Test {}',
            'Y.csproj': PROJECT.encode(),
        })
        graph.resolve()
        self.assertCountEqual(graph.errors, ['bad.csproj', 'wrong.cs'])
        self.assertTrue(all(e['target'] is None for e in graph.links if e['verb']=='references'))
        self.assertIn('Ambiguous project', [e['detail'] for e in graph.links])
        self.assertNotIn('PRIVATE', json.dumps(graph.links))
        with self.assertRaises(MapError):
            self.app.web(layer='other')

    def test_generic_and_conditional_declarations(self):
        graph = DotNetIndex({
            'Api/Api.csproj': b'<Project Sdk="Microsoft.NET.Sdk.Web"><Target Name="OnlyOnBuild"><ItemGroup><ProjectReference Include="../Other.csproj"/></ItemGroup></Target></Project>',
            'Api/Types.cs': b'class Rule {} interface Rule<T> {} record Order(); class Example : Rule<Order> {}',
            'Other.csproj': b'<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup Condition="maybe"><OutputType>Exe</OutputType></PropertyGroup></Project>',
        })
        graph.resolve()
        for project in ('Api/Api.csproj', 'Other.csproj'):
            self.assertEqual(graph.nodes[graph.files[project]]['type'], 'project')
        links = {e['verb']: e['target'] for e in graph.links}
        self.assertIsNone(links['references'])
        self.assertEqual(graph.nodes[links['implements']]['type'], 'interface')
        self.assertEqual(graph.nodes[links['uses']]['name'], 'Order')

    def test_vue_and_shared_assets(self):
        cart = self.root / 'Cart.vue'
        cart.write_text("""<template>
 <receipt-card class="price" @click.stop="save()"/>
 <img :src="logo"/>
 <component :is="PRIVATE"/>
</template>
<script setup lang="ts">
import ReceiptCard from './ReceiptCard.vue'
import logo from './icon.svg'
const save = () => fetch('/api/orders')
const mode = import.meta.env.MODE || 'PRIVATE'
</script>
<style scoped>.price{color:var(--brand)} :root{--brand:red}</style>""")
        child = self.root / 'ReceiptCard.vue'
        child.write_text('<template><button>{{ label }}</button></template>')
        (self.root / 'icon.svg').write_text('<svg width="4" height="4"><circle r="2"/></svg>')
        dot = self.net()
        page = self.app.web()
        graph = self.app._web
        self.assertEqual(graph.errors, [])
        def names(verb):
            return [graph.nodes[e['target']]['name'] for e in graph.links if e['verb']==verb and e['target']]
        self.assertEqual(names('renders'), ['ReceiptCard','button'])
        self.assertEqual(names('shows'), ['icon.svg'])
        self.assertEqual(names('handles'), ['save'])
        self.assertEqual(names('requests'), ['/api/orders'])
        self.assertEqual(names('styles'), ['.price'])
        self.assertEqual(names('uses'), ['--brand'])
        self.assertEqual(names('references'), ['MODE'])
        self.assertEqual(next(e['line'] for e in graph.links if e['verb']=='handles'), 2)
        self.assertEqual(next(e['line'] for e in graph.links if e['verb']=='requests'), 9)
        self.assertTrue(any(e['detail']=='Dynamic component' and not e['target'] for e in graph.links))
        for key in graph.nodes:
            self.assertNotIn('PRIVATE', json.dumps(self.app.web(key)))
        child.write_text('<template><button>Broken</template>')
        with self.assertRaisesRegex(MapError, 'web_changed'):
            self.app.web(revision=page['revision'])
        newer = self.app.web()
        self.assertEqual(newer['reused'], 1)
        self.assertEqual(self.app._web.errors, ['ReceiptCard.vue'])
        self.assertFalse(any(e['target'] for e in self.app._web.links if e['verb']=='renders'))
        self.assertEqual(self.net()['revision'], dot['revision'])
        self.assertNotIn('Cart.vue', json.dumps(self.app.project.read()))
    def test_isolated_coverage(self):
        from unittest.mock import patch
        from flowpilot_core import web, evidence
        from flowpilot_core.capabilities import ADAPTERS
        for spec in ADAPTERS.values():
            self.assertTrue(all(spec[field] for field in ('supports','context','version','cost','invalidate','fallback','suffixes')))
        for path,content in {
            'broken/package.json':'{',
            'broken/style.css':'.card {}',
            'good/package.json':'{}',
            'good/app.ts':'function save(){}; save();\n'+'missing();\n'*30
        }.items():
            f = self.root/path
            f.parent.mkdir(exist_ok=True)
            f.write_text(content)
        load = web._parsers
        def without_css(dotnet=False):
            return {k:v for k,v in load(dotnet).items() if k!='.css'}
        with patch.object(web,'_parsers',without_css):
            page = self.app.web()
            report = page['coverage']
            self.assertEqual([(i['path'],i['reason']) for i in report['issues'][:2]],
                             [('broken/package.json','Invalid manifest'),('broken/style.css','.css parser unavailable')])
            self.assertEqual(report['total'],32)
            self.assertEqual(len(self.app.web(revision=page['revision'],coverage_offset=24)['coverage']['issues']),8)
            self.assertTrue(any(e['verb']=='calls' and e['target'] for e in self.app._web.links))
            routes = json.loads(evidence.query(self.app,dict(question='routes',target='good/app.ts')))
            self.assertEqual(routes['coverage']['unavailable'],['.css parser unavailable'])
            self.assertTrue(routes['partial'])
            callers = json.loads(evidence.query(self.app,dict(question='callers',target='app.hello')))
            self.assertEqual(callers['definition']['name'],'app.hello')
            self.assertEqual(self.net()['focus']['type'],'solution')
        (self.root/'broken/package.json').write_text('{}')
        self.assertEqual(self.app.web()['invalid'],0)
    def test_bad_manifests_and_partial_scene(self):
        from flowpilot_core import evidence
        (self.root/'bad.csproj').write_bytes(b'<?xml version="1.0" encoding="XYZ"?><Project />')
        (self.root/'project.godot').write_text('{')
        (self.root/'tsconfig.json').write_text('{')
        (self.root/'app.ts').write_text('function save(){}')
        (self.root/'scene.tscn').write_bytes(b'[gd_scene format=3]\ndata = PackedByteArray("'+b'A'*600000+b'")')
        self.app.refresh()
        self.assertTrue(self.app.summary()['launch'])
        for layer,path in [('web','tsconfig.json'),('dotnet','bad.csproj'),('godot','project.godot')]:
            page = self.app.web(layer=layer)
            first = page['coverage']['issues'][0]
            self.assertEqual((first['path'],first['reason']),(path,'Invalid manifest'))
        self.assertEqual(page['coverage']['issues'][1]['line'],2)
        host = json.loads(evidence.query(self.app,dict(question='signals',target='scene.tscn')))
        self.assertTrue(host['partial'])
        self.assertEqual(host['coverage']['skipped_ranges'],1)
    def test_subsystems(self):
        for name in ('one','two'):
            folder=self.root/name
            folder.mkdir()
            (folder/'package.json').write_text('{}')
            (folder/'client.ts').write_text('fetch("/api/status");fetch("/api/status",{method:"POST"})')
            (folder/'server.py').write_text('from fastapi import FastAPI\napp=FastAPI()\n@app.get("/api/status")\ndef status(): pass')
        self.app.refresh()
        def view(**options):
            return self.app.action('architecture',self.app.version,options)
        before=self.app.project.read()
        page=view()
        self.assertEqual(page['total'],2)
        for row in page['sites']:
            self.assertEqual(row['path'].split('/')[0],row['destination']['path'].split('/')[0])
            self.assertEqual((row['line'],row['destination']['line'],row['destination']['definition']),(1,3,4))
        self.assertEqual(before,self.app.project.read())
        self.assertEqual(view(revision=page['revision']),page)
        (self.root/'one/client.ts').write_text('fetch(other)')
        with self.assertRaisesRegex(MapError,'stale_snapshot'):
            view(revision=page['revision'])
        self.assertEqual(view()['total'],1)
    def test_static_connections(self):
        (self.root/'a.py').write_text('from b import go\ndef call(): return go()')
        (self.root/'b.py').write_text('def go(): pass')
        (self.root/'start.gd').write_text('func start():\n load("res://next.gd")')
        (self.root/'next.gd').write_text('extends Node')
        self.app.refresh()
        view=self.app.action('architecture',self.app.version,{})
        pairs=set(map(tuple,view['connections']))
        self.assertIn(('start.gd','next.gd'),pairs)
        self.assertIn(('a.py','b.py'),pairs)

    def test_crossings_across_pages(self):
        (self.root/'server.py').write_text('from fastapi import FastAPI\napp=FastAPI()\n@app.get("/api/status")\ndef status(): pass')
        (self.root/'app.ts').write_text('fetch("/api/status");'*32)
        (self.root/'extra.ts').write_text('fetch("/api/status")')
        self.app.refresh()
        view=self.app.action('architecture',self.app.version,{})
        self.assertEqual(len(view['sites']),32)
        self.assertEqual([list(pair) for pair in view['crossings']],[['app.ts','server.py'],['extra.ts','server.py']])

    def test_handler_rebinding(self):
        from flowpilot_core.subsystems import python_routes
        for binding in ('from other import app','def app():pass','del app','if flag: app=other','app: object = other'):
            source = f'from fastapi import FastAPI\napp=FastAPI()\n{binding}\n@app.get("/api/status")\ndef status(): pass'
            self.assertEqual(list(python_routes(source.encode())),[])
        flask = b'from flask import Flask\napp=Flask(__name__)\n@app.route("/api/item",methods=["POST"])\ndef save():pass'
        self.assertEqual(list(python_routes(flask)),[("POST","/api/item","save",3,4)])
    def test_nested_apps(self):
        (self.root/'package.json').write_text('{}')
        for name in ('one','two'):
            folder=self.root/'apps'/name
            folder.mkdir(parents=True)
            (folder/'client.ts').write_text('fetch("/api/status")')
            (folder/'server.py').write_text('from fastapi import FastAPI\napp=FastAPI()\n@app.get("/api/status")\ndef status(): pass')
        self.app.refresh()
        view=self.app.action('architecture',self.app.version,{})
        self.assertEqual(view['total'],2)
        for row in view['sites']:
            self.assertEqual(row['path'].split('/')[1],row['destination']['path'].split('/')[1])
