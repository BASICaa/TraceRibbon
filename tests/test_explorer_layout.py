"""Cross-session layout writes stay separate from the source map."""
import os
from pathlib import Path
import tempfile
import unittest

from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project
from flowpilot_core.store import MapError

SCOPE = 'abc-123'
NODE = 'nabc-123_0'
VIEW = dict(mode='free', base='vertical', snap=True, places={NODE: [80, 120]},
            colors={NODE: 'blue', 'eabc-12': 'red'}, locks=[NODE])


class LayoutTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.a = self.open('Shop')
        self.file = self.root / 'Shop/.flowpilot/layouts.json'

    def open(self, name):
        folder = self.root / name
        if not folder.exists():
            folder.mkdir()
            (folder / 'sample.py').write_text('def example(): return 10\n')
        doc, _ = Project(folder).refresh()
        app = Explorer(folder, doc['project_id'])
        app.refresh()
        self.addCleanup(app.runs.close)
        return app

    def save(self, app, revision=None, layout=VIEW, scope=SCOPE):
        return app.action('save_layout', app.version, dict(scope=scope, revision=revision, layout=layout))

    def test_conflict_and_reopen(self):
        b = self.open('Shop')
        self.assertFalse(self.file.exists())
        source = self.a.project.store.primary.read_bytes()
        first = self.save(self.a)
        self.assertEqual(source, self.a.project.store.primary.read_bytes())
        self.assertEqual(self.open('Shop').summary()['layouts'][SCOPE], first)
        with self.assertRaisesRegex(MapError, 'layout_conflict'):
            self.save(b)
        other = self.save(b, scope='second-123')
        new = self.save(b, first['revision'], dict(VIEW, snap=False))
        with self.assertRaisesRegex(MapError, 'layout_conflict'):
            self.save(self.a, first['revision'])
        (self.root / 'Shop/sample.py').write_text('def example(): return 12\n')
        self.assertEqual(self.a.refresh()['layouts'], {SCOPE: new, 'second-123': other})
        self.assertNotIn('sample.py', self.file.read_text())

    def test_authored_marks_and_legacy_view(self):
        self.save(self.a)
        edge = 'eabc-12'
        entry = dict(label='After credit', note='Line 7\n<example>')
        annotated = dict(VIEW, annotations={NODE: entry, edge: dict(label='', note='Reason')},
                         weights={edge: 'bold'})
        self.save(self.a, layout=annotated, scope='new-123')
        saved = self.open('Shop').summary()['layouts']
        self.assertEqual(saved[SCOPE]['layout'], VIEW)
        self.assertEqual(saved['new-123']['layout'], annotated)

    def test_groups_reference_only_distinct_edges(self):
        group = dict(name='After credit', edges=['eabc-12', 'eabc-34'])
        for groups in [None, {}, [None], [dict(group, name=' ')], [dict(group, name='x'*49)],
                       [dict(group, name='a\nb')], [dict(group, edges=[])], [dict(group, edges=[NODE])],
                       [dict(group, edges=['eabc-12']*2)], [dict(group, source='data')],
                       [group, dict(group, name='AFTER CREDIT')],
                       [dict(group, name=str(i)) for i in range(33)]]:
            with self.subTest(groups=groups), self.assertRaisesRegex(MapError, 'invalid_layout'):
                self.save(self.a, layout=dict(VIEW, groups=groups))
        self.assertFalse(self.file.exists())
        original = self.a.project.store.primary.read_bytes()
        saved = self.save(self.a, layout=dict(VIEW, groups=[group]))
        self.assertEqual(self.open('Shop').summary()['layouts'][SCOPE], saved)
        self.assertEqual(self.a.project.store.primary.read_bytes(), original)

    def test_named_views_are_flat_and_separate_from_analysis(self):
        source = self.a.project.store.primary.read_bytes()
        group = dict(name='Delivery', edges=['eabc-12'])
        shot = dict(name='Checkout', graph='abc-12', layout=dict(VIEW, groups=[group]),
                    focus=dict(name='Delivery', only=True), camera=dict(scale=1.5, left=20, top=0))
        for invalid in [None, {}, [dict(shot, name='  ')], [dict(shot, graph='source.py')],
                        [shot, dict(shot, name='CHECKOUT')], [dict(shot, code='private')],
                        [dict(shot, layout=dict(VIEW, views=[shot]))],
                        [dict(shot, focus=dict(name='Gone', only=False))],
                        [dict(shot, focus=dict(name='Delivery', only=True, camera={'left': 0}))],
                        [dict(shot, camera=dict(scale=False, left=1, top=1))],
                        [dict(shot, camera=dict(scale=3, left=1, top=1))],
                        [dict(shot, name=str(i)) for i in range(13)]]:
            with self.subTest(invalid=invalid), self.assertRaisesRegex(MapError, 'invalid_layout'):
                self.save(self.a, layout=dict(VIEW, views=invalid))
        saved = self.save(self.a, layout=dict(VIEW, views=[shot]))
        self.assertEqual(self.open('Shop').summary()['layouts'][SCOPE], saved)
        self.assertEqual(self.a.project.store.primary.read_bytes(), source)

    def test_invalid_layout_refused(self):
        for entry in [None, {}, dict(label=' ', note=''), dict(label='a\nb', note=''),
                      dict(label='x'*41, note=''), dict(label='', note='x'*501),
                      dict(label=False, note='ok'), dict(label='ok', note='\0'),
                      dict(label='ok', note='ok', extra=True)]:
            with self.subTest(entry=entry), self.assertRaisesRegex(MapError, 'invalid_layout'):
                self.save(self.a, layout=dict(VIEW, annotations={NODE: entry}))
        for weights in [[], {NODE: 'bold'}, {'eabc-12': '7px'}]:
            with self.assertRaisesRegex(MapError, 'invalid_layout'):
                self.save(self.a, layout=dict(VIEW, weights=weights))
        for fields in [dict(colors={NODE: 'url(file)'}), dict(places={NODE: [True, 1]}),
                       dict(places={NODE: [float('nan'), 60]}), dict(locks=['missing']),
                       dict(places={NODE: [1, 200000]}), dict(text='PRIVATE'), dict(snap=1)]:
            with self.subTest(fields=fields), self.assertRaisesRegex(MapError, 'invalid_layout'):
                self.save(self.a, layout=dict(VIEW, **fields))
        with self.assertRaisesRegex(MapError, 'invalid_layout'):
            self.save(self.a, scope='../project.json')
        self.assertFalse(self.file.exists())

    def test_foreign_damaged_and_linked_data(self):
        self.save(self.open('Elsewhere'))
        foreign = self.root / 'Elsewhere/.flowpilot/layouts.json'
        self.assertEqual(self.a.summary()['layouts'], {})
        os.link(foreign, self.file)
        self.assertIsNone(self.a.summary()['layouts'])
        with self.assertRaisesRegex(MapError, 'unsafe_file'):
            self.save(self.a)
        self.file.unlink()
        for content in [foreign.read_bytes(), b'not JSON']:
            self.file.write_bytes(content)
            self.assertIsNone(self.a.refresh()['layouts'])
            self.assertTrue(self.a.search()['items'])
            with self.assertRaises(MapError):
                self.save(self.a)
            self.assertEqual(self.file.read_bytes(), content)
