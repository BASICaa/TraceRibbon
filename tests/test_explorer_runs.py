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
        self.assertEqual(run['timeline']['snapshot'],run['snapshot'])
        self.assertEqual(run['timeline']['events'][0]['sequence'],1)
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
        self.assertEqual(len(clipped['events']), 499)
        self.assertEqual(len(clipped['timeline']['events']),500)
        self.assertEqual(clipped['timeline']['events'][-1]['reason'],'limit')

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

class RuntimeContract(unittest.TestCase):
    def test_boundaries(self):
        from flowpilot_core.runtime import Recording,LIMIT
        def add(t,seq=1,version='v',path='a.py'):
            t.append('r',version,seq,'python','call',path,1,visit=seq)
        t=Recording('r','v',{'a.py':1})
        add(t)
        self.assertFalse(t.events)
        t=Recording('r','v',{'a.py':1},consent=True)
        t.append('r','v',1,'python','call','a.py',99999)
        self.assertEqual(t.events[0]['reason'],'span')
        for args,reason in [((2,),'sequence'),((1,'other'),'revision'),((1,'v','secret'),'span')]:
            t=Recording('r','v',{'a.py':1},consent=True)
            add(t,*args)
            self.assertEqual(t.events[0]['reason'],reason)
            self.assertNotIn('secret',str(t.export()))
        t=Recording('r','v',{'a.py':1},consent=True)
        for i in range(LIMIT+10):
            add(t,i+1)
        self.assertEqual(len(t.events),LIMIT)
        self.assertEqual(t.events[-1]['reason'],'limit')
        t.forget()
        add(t)
        self.assertFalse(t.events)

    def test_replay_boundaries(self):
        import hashlib
        from flowpilot_core import runs, http_probe, godot_probe
        from pathlib import Path
        js=(Path(__file__).resolve().parents[1]/'explorer/runs.js').read_text(encoding='utf8')
        source=http_probe.SCRIPT.read_text(encoding='utf8')
        for script in (source,godot_probe.SCRIPT):
            self.assertIn(hashlib.sha256(script.encode()).hexdigest(),js)
            self.assertIn('e.line>'+str(len(script.splitlines())),js)
        run=dict(id='r',snapshot='s',events=[dict(path='a',line=99999,kind='call',invocation=1)],incomplete=False)
        runs.finalize_trace(run,{'a':dict(symbols=[],line_count=1)})
        self.assertFalse(run['events'])
        self.assertEqual(run['timeline']['events'][0]['reason'],'span')
        events=[dict(path='a',line=1,kind='call',invocation=i,parent=i-1 if i>1 else None,
                     symbol=None if i==1 else str(i)) for i in range(1,4)]
        runs.project_frames(events)
        run.update(events=events,incomplete=False)
        runs.finalize_trace(run,{'a':dict(symbols=[],line_count=1)})
        self.assertEqual([e['kind'] for e in run['timeline']['events']],['gap','gap','call'])
        self.assertNotIn('edge',events[2])
        self.assertIsNone(run['timeline']['events'][2]['parent'])
        rows=[dict(adapter='browser',kind=k,parent=p,correlation=1)
              for k,p in [('request',None),('response',1),('timeout',1)]]
        self.assertEqual(http_probe.normalize(rows,source)['events'][-1]['reason'],'identity')
        rows[1].update(kind='failure',caught=True)
        event=http_probe.normalize(rows[:2],source)['events'][1]
        self.assertIn('catch(e)',source.splitlines()[event['line']-1])

    def test_http_tracks(self):
        from flowpilot_core.runtime import Recording
        from flowpilot_core.http_probe import capture
        with self.assertRaises(PermissionError):
            capture()
        for correlation in (None,2):
            t=Recording('r','v',{'fixture':1},consent=True)
            t.append('r','v',1,'browser','request','fixture',1,correlation=1)
            t.append('r','v',2,'server','receive','fixture',1,parent=1,correlation=correlation)
            self.assertEqual(t.events[-1]['reason'],'identity')
        t=Recording('r','v',{'fixture':1},consent=True)
        t.append('r','v',1,'browser','request','fixture',1,correlation=1)
        t.stop()
        t.append('r','v',2,'server','receive','fixture',1,parent=1,correlation=1)
        self.assertEqual(len(t.events),1)
        for kind,track in [('response',None),('retry',1)]:
            t=Recording('r','v',{'fixture':1},consent=True)
            t.append('r','v',1,'browser','request','fixture',1,correlation=1)
            t.append('r','v',2,'browser',kind,'fixture',1,parent=1,correlation=track)
            self.assertEqual(t.events[-1]['reason'],'identity')
