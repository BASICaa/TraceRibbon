import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project
from flowpilot_core.store import MapError


class RunTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / 'shop'
        self.root.mkdir()
        self.script = self.root / 'entry.py'
        self.script.write_text("raise AssertionError('PRIVATE_MARKER')\n")
        (self.root / 'invalid.py').write_text('def broken(\n')
        doc, _ = Project(self.root).refresh()
        self.app = Explorer(self.root, doc['project_id'])
        self.app.refresh()
        self.addCleanup(self.app.runs.close)

    def act(self, command, **args):
        return self.app.action('run', self.app.version, dict(command=command, **args))

    def preview(self):
        entry = self.act('entries')['items'][0]
        self.assertEqual(entry['path'], 'entry.py')
        return self.act('preview', symbol_id=entry['id'])

    def test_run_consent(self):
        with patch('subprocess.Popen') as launch:
            with self.assertRaises(MapError):
                self.act('preview', symbol_id='../entry.py')
            self.assertEqual(len(self.act('entries')['items']), 1)
            proposal = self.preview()
            self.assertEqual(proposal['argv'][-1], 'entry.py')
            self.assertNotIn('PRIVATE_MARKER', str(proposal))
            ticket = proposal['ticket']
            with self.assertRaises(MapError):
                self.act('approve', ticket='forged')
            self.assertEqual(self.act('deny', ticket=ticket)['state'], 'denied')
            with self.assertRaises(MapError):
                self.act('approve', ticket=ticket)
            ticket = self.preview()['ticket']
            with patch('flowpilot_core.runs.monotonic', return_value=float('inf')):
                with self.assertRaises(MapError):
                    self.act('approve', ticket=ticket)
            ticket = self.preview()['ticket']
            self.script.write_text('pass\n')
            with self.assertRaises(MapError):
                self.act('approve', ticket=ticket)
            launch.assert_not_called()

    def start(self, code):
        self.script.write_text(code)
        self.app.refresh()
        self.ticket = self.preview()['ticket']
        return self.act('approve', ticket=self.ticket)

    def finish(self):
        for _ in range(400):
            run = self.act('status')
            if run['state'] not in ('running', 'canceling'):
                return run
            time.sleep(.025)
        self.fail('Trace did not terminate')

    def test_run_events(self):
        launch = self.start("""def rec(n):
    if n: return rec(n-1)
    return 3
def skipped(): pass
try: 1/0
except ZeroDivisionError: pass
print('PRIVATE_MARKER', rec(2))
(lambda: 0)()
raise ValueError('PRIVATE_MARKER')
""")
        self.assertEqual(launch['state'], 'running')
        with self.assertRaises(MapError):
            self.act('approve', ticket=self.ticket)
        run = self.finish()
        self.assertEqual(run['state'], 'failed', run)
        self.assertEqual(run['failure'], {'path':'entry.py', 'line':9})
        self.assertFalse(run['incomplete'])
        events = run['events']
        calls = [e for e in events if e['kind'] == 'call']
        self.assertEqual([e['parent'] for e in calls], [None, 1, 2, 3, 1])
        self.assertIsNone(calls[-1]['symbol'])
        self.assertEqual(len([e for e in events if e['kind']=='return']), 4)
        self.assertEqual([e['exception'] for e in events if e['kind']=='exception'],
                         ['ZeroDivisionError', 'ValueError'])
        self.assertNotIn('PRIVATE_MARKER', str(run))
        self.start("for i in range(900): pass")
        clipped = self.finish()
        self.assertEqual(clipped['state'], 'passed')
        self.assertTrue(clipped['incomplete'])
        self.assertEqual(len(clipped['events']), 500)

    def test_replay_frames_and_stale(self):
        folder = self.root / 'orders' / 'core'
        folder.mkdir(parents=True)
        (folder / 'fees.py').write_text('def rec(n):\n    if n: return rec(n-1)\n    return 3\n')
        self.start("from orders.core.fees import rec\nrec(1)\n(lambda: 0)()\n")
        result = self.finish()
        events = result['events']
        calls = [i for i, e in enumerate(events) if e['kind'] == 'call' and e.get('name', '').endswith('.rec')]
        self.assertEqual(len(calls), 2)
        outer, inner = calls
        self.assertEqual(events[outer]['area'], 'orders/core')
        self.assertEqual(events[outer]['into'], inner)
        self.assertEqual(events[inner]['edge'], outer)
        self.assertEqual(events[events[inner]['out']]['frame'], outer)
        self.assertNotEqual(events[inner]['frame'], events[outer]['frame'])
        returned = next(e for e in events if e['frame'] == inner and e['kind'] == 'return')
        self.assertEqual(returned['edge'], outer)
        gaps = [e for e in events if not e['symbol']]
        self.assertTrue(gaps and all(e['gap'] and 'edge' not in e for e in gaps))
        self.assertEqual(self.act('frame', run_id=result['id'], index=inner), {'index': inner})
        with self.assertRaises(MapError):
            self.act('frame', run_id='other', index=inner)
        with self.assertRaises(MapError):
            self.act('frame', run_id=result['id'], index=len(events))
        self.script.write_text('pass\n')
        with self.assertRaisesRegex(MapError, 'source_changed'):
            self.act('frame', run_id=result['id'], index=inner)
        self.assertEqual(self.act('status')['events'], [])

    def test_replay_gaps_and_unwind(self):
        self.start("def fail(): raise ValueError()\nfail()\n")
        events = self.finish()['events']
        self.assertTrue(any(e['kind'] == 'unwind' and e.get('edge') == 0 for e in events))
        from flowpilot_core.runs import project_frames
        events = [dict(kind='call', invocation=2, parent=1, symbol='a', path='a.py')]
        project_frames(events)
        self.assertTrue(events[0]['gap'])
        for key in ('edge', 'out', 'into'):
            self.assertNotIn(key, events[0])

    def test_run_stop(self):
        debug = self.root / 'debug'
        debug.mkdir()
        (debug / 'mine.txt').write_text('keep')
        code = "import time\ntime.sleep(30)\n"
        run = self.start(code)
        with self.assertRaises(MapError):
            self.act('cancel', run_id='other')
        self.act('cancel', run_id=run['id'])
        canceled = self.finish()
        self.assertEqual(canceled['state'], 'canceled')
        self.assertTrue(canceled['incomplete'])
        with patch('flowpilot_core.runs.TIME_LIMIT', .25):
            self.start(code)
            self.assertEqual(self.finish()['state'], 'timeout')
        code = "from pathlib import Path\nPath('entry.py').write_text('changed')\n"
        self.script.write_text(code)
        self.app.refresh()
        proposal = self.preview()
        work = Path(proposal['cwd'])
        self.act('approve', ticket=proposal['ticket'])
        self.assertEqual(self.finish()['state'], 'passed')
        self.assertFalse(work.exists())
        self.assertEqual(self.script.read_text(), code)
        self.assertEqual((debug / 'mine.txt').read_text(), 'keep')
        self.script.write_text('pass\n')
        stale = self.act('status')
        self.assertTrue(stale['stale'])
        self.assertEqual(stale['events'], [])
        self.app.refresh()
        self.assertTrue(self.act('status')['stale'])
        with patch('subprocess.Popen', side_effect=OSError('PRIVATE_MARKER')):
            failed = self.start('pass')
        self.assertEqual(failed['state'], 'start_failed')
        self.assertNotIn('PRIVATE_MARKER', str(failed))

    def test_run_import(self):
        (self.root / 'helper.py').write_text("def rule(): return 42\n")
        self.start("from helper import rule\nassert rule() == 42\n")
        result = self.finish()
        self.assertEqual(result['state'], 'passed')
        key = self.app.search('helper.rule')['items'][0]['id']
        self.assertTrue(any(e['symbol']==key and e['kind']=='call' for e in result['events']))

    def test_run_start_failure(self):
        with patch('threading.Thread.start', side_effect=RuntimeError):
            failed = self.start("pass")
        self.assertEqual(failed['state'], 'start_failed')
        self.assertIsNone(self.app.runs.process)
