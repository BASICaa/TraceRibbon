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
        self.assertEqual(names('renders'), ['ReceiptCard'])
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
