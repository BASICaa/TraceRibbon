import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project
from flowpilot_core.store import MapError
from flowpilot_core.web import WebIndex


class MixedProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for folder in ('.cache', 'vendor', '.next', '.agents', 'playwright-report', 'src/app'):
            (self.root / folder).mkdir(parents=True)
            if folder != 'src/app':
                (self.root / folder / 'hidden.py').write_text('raise RuntimeError()')
                (self.root / folder / 'hidden.js').write_text('throw Error()')
        (self.root / 'entry.py').write_text('def main(): return 42')
        (self.root / 'src/app/page.tsx').write_text('import {compute} from "@/math"; export function Page(){return compute()}')
        (self.root / 'src/math.ts').write_text('export function compute(){return 42}')
        (self.root / 'tsconfig.json').write_text('{"compilerOptions":{"paths":{"@/*":["./src/*"]}}}')
        doc, _ = Project(self.root).refresh()
        self.app = Explorer(self.root, doc['project_id'])
        self.app.refresh()

    def test_application_files_and_alias(self):
        self.assertEqual(list(self.app.modules), ['entry.py'])
        self.assertEqual(self.app.runs.entries(self.app)['total'], 1)
        data = self.app.web()
        self.assertEqual(data['focus']['path'], 'src/app/page.tsx')
        self.assertEqual(len(data['files']), 2)
        graph = self.app._web
        calls = [e for e in graph.links if e['verb'] == 'calls']
        self.assertEqual(graph.nodes[calls[0]['target']]['name'], 'compute')
        (self.root / 'tsconfig.json').write_text('{}')
        with self.assertRaisesRegex(MapError, 'web_changed'):
            self.app.web(revision=data['revision'])
        self.app.web()
        self.assertFalse(any(e['target'] for e in self.app._web.links if e['verb'] == 'calls'))

    def test_dense_graph_and_degraded_mode(self):
        code = b'function go(){return 1}\n' + b'go();\n'*17000
        full = WebIndex({'main.js': code})
        self.assertGreater(len(full.refs), 16000)
        with patch('flowpilot_core.web.MAX_REFS', 2):
            data = self.app.web()
            self.assertTrue(data['partial'])
            self.assertTrue(data['files'])

    def test_modes(self):
        app=self.app
        node=app.search('entry.main')['items'][0]
        row=dict(id=node['id'],name=node['name'],path=node['path'],kind=node['kind'],fact='test')
        before=app.project.read()
        for mode in ('Architecture','Explanation','Investigation','Creative Review'):
            data=app.descriptions('preview',nodes=[row],review=mode)
            ticket=data['ticket']
            evidence=json.loads(data['message'].split('\n',1)[1])
            ref=evidence['nodes'][0]['citation']
            response=dict(ticket=ticket,captions=['['+ref+'] Test'],tour='',layout='group',hypothesis='idea')
            app.descriptions('authorize',ticket=ticket)
            app.descriptions('stage',ticket=ticket,response=response)
            app.descriptions('discard',ticket=ticket)
            with self.assertRaises(MapError):
                app.descriptions('apply',ticket=ticket)
        self.assertEqual(before,app.project.read())

    def test_reviewed_descriptions(self):
        app = self.app
        node = app.search('entry.main')['items'][0]
        row = dict(id=node['id'], name=node['name'], path=node['path'], kind=node['kind'], fact='test')
        def preview():
            data = app.descriptions('preview', nodes=[row], excerpts=True)
            self.ref=json.loads(data['message'][data['message'].index('{'):])['nodes'][0]['citation']
            self.assertIn('return 42', data['message'])
            return data['ticket']
        ticket = preview()
        with self.assertRaisesRegex(MapError, 'expired_request'):
            app.propose_node_descriptions(ticket, ['unauthorized'])
        app.descriptions('authorize', ticket=ticket)
        for bad in [[], ['x'*101], ['one', 'two'], ['']]:
            with self.assertRaisesRegex(MapError, 'invalid_text'):
                app.propose_node_descriptions(ticket, bad)
        app.propose_node_descriptions(ticket, [f'[{self.ref}] Returns 42'])
        self.assertEqual(app.descriptions('check', ticket=ticket)['descriptions'], [f'[{self.ref}] Returns 42'])
        self.assertNotIn('Returns 42', json.dumps(app.project.read()))
        with self.assertRaisesRegex(MapError, 'expired_request'):
            app.propose_node_descriptions(ticket, ['replay'])
        ticket = preview()
        (self.root / 'entry.py').write_text('def main(): return 41')
        with self.assertRaisesRegex(MapError, 'source_changed'):
            app.descriptions('authorize', ticket=ticket)

