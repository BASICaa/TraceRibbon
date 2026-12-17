"""Disposable, explicitly approved Python entry points for the change review."""
from pathlib import Path
import tempfile
import time
import unittest

from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project
from flowpilot_core.store import MapError

BEFORE = "def fee(n):\n    return n + 1\n\ndef other(): return 9\n"
AFTER = BEFORE.replace('n + 1', 'n')
CASE = "from rule import fee\nassert fee(3) == 3, 'PRIVATE_EXCEPTION'\n"


class ChangeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / 'shop'
        self.root.mkdir()
        self.rule = self.root / 'rule.py'
        self.rule.write_text(BEFORE)
        self.script = self.root / 'case.py'
        self.script.write_text(CASE)
        doc, _ = Project(self.root).refresh()
        self.app = Explorer(self.root, doc['project_id'])
        self.app.refresh()
        self.addCleanup(self.app.runs.close)
        self.fee = self.app.search('rule.fee')['items'][0]['id']
        self.other = self.app.search('rule.other')['items'][0]['id']

    def act(self, command='report', **args):
        return self.app.action('changes', self.app.version, dict(command=command, **args))

    def execute(self, path='case.py'):
        def run(command, **args):
            return self.app.action('run', self.app.version, dict(command=command, **args))
        preview = run('preview', symbol_id=self.app.modules[path])
        run('approve', ticket=preview['ticket'])
        for _ in range(400):
            run_result = run('status')
            if run_result['state'] not in ('running', 'canceling'):
                return run_result
            time.sleep(.025)
        self.fail('worker did not exit')

    def baseline(self):
        failed = self.execute()
        self.assertEqual(failed['state'], 'failed')
        return self.act('begin', ids=[self.fee], run_id=failed['id'])

    def edit(self, code=AFTER):
        self.rule.write_text(code)
        self.app.refresh()
        return self.act()

    def test_change_scope(self):
        baseline = self.baseline()
        self.assertEqual(baseline['files'], [])
        self.app.pin(self.other)
        result = self.edit(AFTER.replace('return n', 'x = n\n    return x'))
        self.assertEqual(result['targets'][0]['id'], self.fee)
        self.assertEqual(result['targets'][0]['status'], 'modified')
        self.assertEqual(result['targets'][0]['after']['end'], 3)
        self.assertEqual(result['files'], [dict(path='rule.py', kind='modified', outside=False)])
        self.assertEqual(result['before']['entry'], 'case.py')
        self.assertNotEqual(result['before']['snapshot'], result['snapshot'])
        self.assertEqual(self.app.runs.last['state'], 'failed')
        self.assertNotIn('PRIVATE_EXCEPTION', str(result))
        self.assertEqual(self.act('clear'), {})
        self.assertEqual(self.act(), {})

    def test_change_outside(self):
        self.baseline()
        result = self.edit(AFTER.replace('return 9', 'return 8'))
        self.assertTrue(result['files'][0]['outside'])
        result = self.edit('# changed comment\n'+AFTER)
        self.assertTrue(result['files'][0]['outside'])
        (self.root / 'renamed.py').write_text(AFTER)
        self.rule.unlink()
        self.app.refresh()
        result = self.act()
        self.assertEqual([(f['kind'], f['outside']) for f in result['files']],
                         [('added', True), ('removed', True)])
        self.assertEqual(result['targets'][0]['status'], 'missing')
        self.assertTrue(self.edit('def broken(\n')['files'][-1]['outside'])
        self.assertEqual(self.edit(BEFORE+BEFORE)['targets'][0]['status'], 'ambiguous')

    def test_baseline_requires_a_current_failure(self):
        with self.assertRaises(MapError):
            self.act('begin', ids=[self.fee], run_id='invented')
        failed = self.execute()
        self.rule.write_text(AFTER)
        with self.assertRaises(MapError):
            self.act('begin', ids=[self.fee], run_id=failed['id'])
        self.app.refresh()
        passed = self.execute()
        with self.assertRaises(MapError):
            self.act('begin', ids=[self.fee], run_id=passed['id'])
        self.assertEqual(self.act(), {})

    def test_change_rerun(self):
        before = self.baseline()
        report = self.edit()
        self.assertEqual(report['verdict'], 'needs_run')
        self.assertEqual(report['entry_id'], self.app.modules['case.py'])
        rerun = self.execute()
        report = self.act()
        self.assertEqual(report['verdict'], 'passed')
        self.assertEqual(report['after']['snapshot'], rerun['snapshot'])
        self.assertNotEqual(before['snapshot'], rerun['snapshot'])
        self.assertNotEqual(before['before']['id'], report['after']['id'])
        self.assertNotIn('events', str(report))
        self.edit(BEFORE.replace('+ 1', '+ 2'))
        self.execute()
        self.assertEqual(self.act()['verdict'], 'failed')

    def test_change_stale(self):
        (self.root / 'elsewhere.py').write_text('pass')
        self.app.refresh()
        self.baseline()
        self.edit()
        self.execute('elsewhere.py')
        self.assertEqual(self.act()['verdict'], 'different_case')
        self.execute()
        self.assertEqual(self.act()['verdict'], 'passed')
        self.rule.write_text(AFTER + '# further edit\n')
        with self.assertRaises(MapError):
            self.act()
        self.app.refresh()
        self.assertEqual(self.act()['verdict'], 'outside')
        self.execute()
        self.assertEqual(self.act()['verdict'], 'outside')
        self.edit(AFTER.replace('return n', 'return n + 0'))
        self.assertEqual(self.act()['verdict'], 'stale')
        self.script.write_text('assert True\n')
        self.app.refresh()
        self.execute()
        self.assertEqual(self.act()['verdict'], 'case_changed')
        self.assertIsNone(self.act()['entry_id'])

    def test_no_proof_for_an_unobserved_or_incomplete_change(self):
        # The test claims success without calling the scoped function.
        self.script.write_text('import rule\nif not getattr(rule.fee, "__doc__", None): assert rule.fee(3)==3\n')
        self.app.refresh()
        self.baseline()
        self.edit(AFTER.replace('    return n', '    "skip"\n    return n'))
        self.assertEqual(self.execute()['state'], 'passed')
        self.assertEqual(self.act()['verdict'], 'unobserved')
        self.edit(AFTER.replace('    return n', '    for _ in range(600): pass\n    return n'))
        self.assertTrue(self.execute()['incomplete'])
        self.assertEqual(self.act()['verdict'], 'incomplete')

    def test_change_attachment(self):
        self.baseline()
        self.edit()
        self.execute()
        walk = self.app.walk
        words = dict(title='Threshold', claim='The amount qualifies.', why='Check the result.')
        tour = walk('create', ids=[self.fee], question='Is delivery free?',
                    audience='Reader', note='PRIVATE_NOTE', **words)['tour']
        route, stop = tour['id'], tour['current']
        args = dict(route_id=route, selected=[stop])
        review = walk('review_result', route)
        with self.assertRaises(MapError):
            walk('attach_result', route, ticket='invented', outcome='Passed')
        # A newer execution invalidates a prior preview even when its exit status matches.
        self.execute()
        with self.assertRaises(MapError):
            walk('attach_result', route, ticket=review['ticket'])
        review = walk('review_result', route)
        outcome = review['outcome']
        self.assertIn('Failed at test line 2. After · Passed.', outcome)
        walk('attach_result', route, ticket=review['ticket'])
        with self.assertRaises(MapError):
            walk('attach_result', route, ticket=review['ticket'])
        saved = self.app.project.read()['work'][route]['stops'][0]['comparison']
        self.assertNotIn('case.py', str(saved))
        self.assertNotIn('events', str(saved))
        self.assertNotIn('PRIVATE', str(saved))
        self.assertNotIn('outcome', walk('remove_result', route)['tour']['stops'][0])
        self.assertEqual(walk('undo', route)['tour']['stops'][0]['outcome'], outcome)
        self.assertNotIn('outcome', walk('split', route)['tour']['stops'][1])
        walk('undo', route)
        added = walk('add', route, ids=[self.other], **words)['tour']
        with self.assertRaisesRegex(MapError, 'unrelated_stop'):
            walk('review_result', route)
        with self.assertRaises(MapError):
            self.app.share(**args, results=[added['current']])
        for kind in ('html', 'svg', 'flowpilot'):
            token = self.app.share(**args, kind=kind)['approval']
            with self.assertRaises(MapError):
                self.app.share(**args, kind=kind, results=[stop], approval=token)
            self.assertNotIn('Failed at test line', self.app.share(**args, kind=kind, approval=token)['content'])
        # A saved reviewed summary survives restart. Live comparisons do not.
        self.app = Explorer(self.root, self.app.expected)
        self.app.refresh()
        self.assertEqual(self.act(), {})
        token = self.app.share(**args, results=[stop])['approval']
        html = self.app.share(**args, results=[stop], approval=token)['content']
        self.assertIn('Failed at test line 2', html)
        for marker in ('PRIVATE', 'case.py', 'rule.py', self.app.expected, saved['after'], saved['before'], stop):
            self.assertNotIn(marker, html)
        # Even an unrelated source change invalidates the run without erasing the story.
        (self.root / 'new.py').write_text('pass')
        self.app.refresh()
        item = self.app.walk('open', route)['tour']['stops'][0]
        self.assertTrue(item['old_result'])
        self.assertEqual(item['note'], 'PRIVATE_NOTE')
        self.assertNotIn('outcome', self.app.walk('reader', route)['tour']['stops'][0])
        with self.assertRaises(MapError):
            self.app.share(**args, results=[stop])
        self.assertNotIn('outcome', self.app.share(**args)['inventory']['stops'][0])
