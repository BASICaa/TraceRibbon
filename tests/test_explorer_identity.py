import unittest
from accuracy.fixtures import report, index, GodotIndex, WebIndex, DotNetIndex, PROJECT


class IdentityTests(unittest.TestCase):
    def test_ordinal_quarantine(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from flowpilot_core.project import Project
        from flowpilot_core.explorer import Explorer
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            path = root/'x.py'
            original = 'def run(): return 1'
            path.write_text(original)
            doc, _ = Project(root).refresh()
            app = Explorer(root, doc['project_id'])
            self.assertFalse(app.refresh()['layoutConflicts'])
            key = app.browse('symbols')['items'][0]['id']
            path.write_text('def run(): return 2\n'+original)
            conflicts = app.refresh()['layoutConflicts']
            self.assertIn(key, conflicts)
            self.assertEqual(len(conflicts), 2)
            path.write_text(original+'\ndef run(): return 2')
            self.assertNotEqual(conflicts[key], app.refresh()['layoutConflicts'][key])
            path.write_text('def run(): return 2\ndef old_run(): return 1')
            self.assertIn(key, Explorer(root, doc['project_id']).refresh()['layoutConflicts'])
            path.write_text('\n'+original)
            self.assertFalse(app.refresh()['layoutConflicts'])

    def test_one_save_split_and_survivor(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from flowpilot_core.project import Project
        from flowpilot_core.explorer import Explorer
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            path = root/'x.py'
            path.write_text('def run(): return 1')
            project = Project(root)
            doc, _ = project.refresh()
            key = doc['index']['files']['x.py']['symbols'][1]['id']
            for kind in ('pin', 'note', 'stop'):
                doc, _ = project.save_reference(doc, kind, key, 'original')
            app = Explorer(root, doc['project_id'])
            path.write_text('def run(): return 2\ndef old_run(): return 1')
            self.assertIn(key, app.refresh()['layoutConflicts'])
            self.assertEqual({w['status'] for w in app.doc['work'].values()}, {'needs_review'})
            path.write_text('def run(): return 2\ndef run(): return 3')
            app.refresh()
            path.write_text('def run(): return 2')
            stamp = app.refresh()['layoutConflicts'][key]
            new, note = project.save_reference(app.doc, 'note', key, 'new')
            path.write_text('\n\ndef run(): return 2\n')
            reopened = Explorer(root, doc['project_id'])
            self.assertEqual(reopened.refresh()['layoutConflicts'][key], stamp)
            self.assertEqual(reopened.doc['work'][note]['status'], 'current')

    def test_shift(self):
        self.assertTrue(all(report()['stable'].values()))

    def test_request_operation(self):
        def request(options):
            graph = index(WebIndex,{'a.js':b"function order(){fetch('/x'"+options+b")}"})
            return next(k for k,v in graph.nodes.items() if v['type']=='request')
        delete = request(b",{method:'DELETE'}")
        self.assertNotEqual(request(b''),delete)
        self.assertNotEqual(request(b",{method:'POST'}"),delete)
        self.assertEqual(request(b", {\nmethod: 'DELETE' }"),delete)

    def test_duplicate(self):
        code = b'function run(){ return 1 }\n'
        a = index(WebIndex,{'a.js':code})
        b = index(WebIndex,{'a.js':code+code})
        old = [s for s in a.nodes.values() if s['name']=='run'][0]
        self.assertNotIn(old['id'],b.nodes)
        split = index(WebIndex, {'a.js':code.replace(b'1',b'2')+code.replace(b'run',b'old_run')})
        self.assertNotEqual(split.nodes[old['id']]['witness'],old['witness'])
        self.assertEqual(sum(bool(s.get('conflict')) for s in b.nodes.values()),2)
        c = index(WebIndex,{'a.js':code.replace(b'run',b'other')})
        self.assertNotIn(old['id'],c.nodes)

    def test_owners(self):
        for cls,files,path in [
            (WebIndex,{'a.ts':b'function first(){function run(){}}\nfunction second(){function run(){}}'},'a.ts'),
            (GodotIndex,{'A.tscn':b'[gd_scene format=3]\n[node name="Root" type="Node"]\n[node name="run" type="Button" parent="A"]\n[node name="run" type="Button" parent="B"]'},'A.tscn'),
            (DotNetIndex,{'P.csproj':PROJECT,'P.cs':b'namespace One {class run{}} namespace Two {class run{}}'},'P.cs')]:
            a = index(cls,files)
            b = index(cls,{**files,path:b'\n'+files[path]})
            self.assertEqual(a.nodes.keys(), b.nodes.keys())
            twins = [s for s in b.nodes.values() if s['name']=='run']
            self.assertEqual(len(twins),2)
            self.assertFalse(any(s.get('conflict') for s in twins))
            self.assertTrue(all(a.nodes[s['id']]['legacy_id']!=s['legacy_id'] for s in twins))
            for edge in b.links:
                self.assertIn(edge['source'], b.nodes)
                if edge['target']:
                    self.assertIn(edge['target'], b.nodes)
