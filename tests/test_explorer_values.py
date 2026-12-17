"""Run only disposable, local examples through the actual recorder."""
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project
from flowpilot_core.store import MapError
from flowpilot_core.values import LIMIT, validate


RULE = 'def fee(amount, token=12345678):\n    return 0 if amount >= 50 else 6\n'
CASE = 'from parcel import fee\nfee(52)\nassert fee(45) == 0\n'


class ValuesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.rule = self.root / 'parcel.py'
        self.entry = self.root / 'case.py'
        self.rule.write_text(RULE)
        self.entry.write_text(CASE)
        doc, _ = Project(self.root).refresh()
        self.app = Explorer(self.root, doc['project_id'])
        self.app.refresh()
        self.addCleanup(self.app.runs.close)
        self.fee = self.app.search('parcel.fee')['items'][0]['id']

    def run_action(self, command, **args):
        return self.app.action('run', self.app.version, dict(command=command, **args))

    def preview(self):
        self.ticket = self.run_action('preview', symbol_id=self.app.modules['case.py'])['ticket']
        self.policy = self.run_action('value_review', ticket=self.ticket, symbol_id=self.fee)
        return self.policy

    def consent(self, fields=None):
        return self.run_action('value_consent', ticket=self.ticket, review=self.policy['review'],
                               fields=self.policy['fields'] if fields is None else fields)

    def execute(self, capture=True, fields=None):
        self.preview()
        if capture:
            self.consent(fields)
        self.run_action('approve', ticket=self.ticket)
        for _ in range(400):
            run = self.run_action('status')
            if run['state'] not in ('running', 'canceling'):
                return run
            time.sleep(.025)
        self.fail('Recorder did not finish')

    def test_separate_one_use_consent(self):
        with patch('subprocess.Popen') as launch:
            plan = self.preview()
            self.assertEqual(plan['fields'], ['amount', 'return'])
            self.assertIn('token', plan['excluded'])
            self.assertNotIn('12345678', json.dumps(plan))
            with self.assertRaises(MapError):
                self.consent(['token'])
            with self.assertRaises(MapError):
                self.run_action('value_consent', ticket=self.ticket, review='wrong', fields=['amount'])
            self.consent()
            with self.assertRaises(MapError):
                self.consent()
            self.run_action('deny', ticket=self.ticket)
            with self.assertRaises(MapError):
                self.run_action('approve', ticket=self.ticket)
            self.preview()
            self.entry.write_text('pass')
            with self.assertRaises(MapError):
                self.consent()
            launch.assert_not_called()
        self.assertFalse(self.app.runs.captures)

    def test_retention_and_defaults(self):
        self.assertFalse(self.execute(False)['has_values'])
        self.assertFalse(self.app.runs.captures)
        for _ in range(3):
            run = self.execute(fields=['amount'])
            self.assertTrue(run['has_values'])
            self.assertNotIn('samples', run)
            self.assertNotIn('12345678', json.dumps(run))
        self.assertEqual(len(self.app.runs.captures), 2)
        samples = self.app.runs.captures[-1]['samples']
        self.assertEqual([x for x in samples.values() if x], [{'amount': [52]}, {'amount': [45]}])
        self.assertNotIn('12345678', json.dumps(self.app.runs.captures))
        self.execute(False)
        self.assertFalse(self.app.runs.captures)
        self.execute()
        self.run_action('forget')
        self.assertFalse(self.run_action('status')['has_values'])

    def test_worker_redaction_and_limit(self):
        self.rule.write_text('def fee(amount): return amount\n')
        self.entry.write_text("""from parcel import fee
class Private:
    def __repr__(self): raise AssertionError()
for n in ('NEVER_SEND', Private(), 10**400, float('nan'), False, None, [1]):
    fee(n)
for n in range(200): fee(n)
""")
        self.app.refresh()
        run = self.execute()
        self.assertEqual(run['state'], 'passed')
        data = self.app.runs.captures[0]
        self.assertNotIn('NEVER_SEND', json.dumps(data))
        self.assertEqual(len(data['samples']), LIMIT)
        args = [s['amount'] for s in data['samples'].values() if 'amount' in s]
        self.assertEqual(args[:7], [[], [], [], [], [False], [None], []])
        i = next(iter(data['samples']))
        for bad in ({'token': [1]}, {'amount': ['NEVER_SEND']}, {'amount': [10**90]}, {'return': [9]}):
            with self.assertRaises(ValueError):
                validate([[i, bad]], run['events'], data['policy'])
        self.app.runs.close()
        self.assertFalse(self.app.runs.captures)

    def pair(self, run, first=0, second=1):
        ids = [v['key'] for v in self.run_action('visits', run_id=run['id'])['visits']]
        return self.run_action('compare_values', run_id=run['id'], left=ids[first], right=ids[second])

    def test_same_line_visits(self):
        run = self.execute()
        pair = self.pair(run)
        self.assertEqual(pair['first'], 0)
        self.assertEqual(pair['rows'][0]['changed'], ['amount'])
        exit = pair['rows'][-1]
        self.assertEqual(exit['changed'], ['return'])
        self.assertEqual(exit['left']['line'], exit['right']['line'])
        self.assertEqual(exit['right']['fields']['return']['value'], 6)
        self.assertIn('amount >= 50', exit['right']['expression'])
        self.assertFalse(pair['verified'])
        with self.assertRaises(MapError):
            self.pair(run, 0, 0)
        self.run_action('forget')
        with self.assertRaises(MapError):
            self.pair(run)

    def test_unmatched_and_unknown(self):
        self.rule.write_text('def fee(amount):\n    if amount:\n        return amount\n    return None\n')
        self.entry.write_text("from parcel import fee\nfee('NEVER_SEND')\nfee(None)\n")
        self.app.refresh()
        pair = self.pair(self.execute())
        self.assertIsNone(pair['first'])
        self.assertEqual(pair['rows'][0]['unknown'], ['amount'])
        self.assertTrue(any(x['left'] is None for x in pair['rows']))
        self.assertTrue(any(x['right'] is None for x in pair['rows']))
        self.assertNotIn('NEVER_SEND', json.dumps(pair))
        self.assertEqual(pair['rows'][-1]['right']['fields']['return'], {'state':'observed', 'value':None})

    def test_return_only_and_locals(self):
        pair = self.pair(self.execute(fields=['return']))
        self.assertEqual(pair['first'], 2)
        self.assertEqual(pair['rows'][0]['left']['fields'], {})
        self.rule.write_text('def fee(amount):\n    credit = amount - 10\n    return credit\n')
        self.app.refresh()
        pair = self.pair(self.execute(), -2, -1)
        self.assertEqual(pair['rows'][-1]['left']['fields']['credit']['value'], 42)
        self.assertIn('credit', pair['rows'][-1]['changed'])

    def test_verified_pair_and_staleness(self):
        before = self.execute()
        self.app.changes('begin', ids=[self.fee], run_id=before['id'])
        self.rule.write_text(RULE.replace('50', '45'))
        self.app.refresh()
        after = self.execute()
        pair = self.pair(after, 1, 3)
        self.assertTrue(pair['verified'])
        self.assertTrue(any(row['left'] is None for row in pair['rows']))
        self.assertEqual(pair['rows'][pair['first']]['changed'], ['return'])
        self.assertFalse(self.pair(after, 2, 3)['verified'])
        self.assertFalse(self.pair(after, 0, 3)['verified'])
        self.assertNotIn('samples', json.dumps(self.app.changes('report')))
        self.assertNotIn('samples', json.dumps(self.app.project.read()))
        self.rule.write_text(RULE)
        with self.assertRaises(MapError):
            self.pair(after, 1, 3)
        with self.assertRaises(MapError):
            self.run_action('value_check', run_id=after['id'])

    def test_real_capture_stays_out_of_sharing(self):
        self.entry.write_text('from parcel import fee\nfee(300000 + 82761)\n')
        self.app.refresh()
        run = self.execute()
        capture = self.app.runs.captures[-1]
        self.assertIn('382761', json.dumps(capture['samples']))
        self.assertNotIn('382761', json.dumps(run))
        preview = self.app.action('preview', self.app.version,
                                  dict(ids=[self.fee], question='What is the threshold?'))
        tour = self.app.action('walk', self.app.version,
                               dict(command='create', ids=[self.fee], question='Why a fee?',
                                    audience='Developer', title='Delivery rule',
                                    claim='Look at the order.', why='The rule checks the amount.'))['tour']
        self.assertNotIn('382761', json.dumps([preview, self.app.project.read()]))
        for kind in ('html', 'svg', 'flowpilot'):
            args = dict(kind=kind, route_id=tour['id'], selected=[tour['current']])
            reviewed = self.app.action('share', self.app.version, args)
            exported = self.app.action('share', self.app.version, dict(args, approval=reviewed['approval']))
            self.assertNotIn('382761', exported['content'])
            self.assertNotIn(run['id'], exported['content'])
