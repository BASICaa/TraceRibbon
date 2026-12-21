import unittest
from accuracy_scoring import score


class Oracle(unittest.TestCase):
    def test_counts(self):
        labels = [['py', 'f', 'a.py', i, i+1, 'call', t, 1]
                  for i,t in enumerate(['a','b','c',None])]
        a,b,_,d = [r[:6] for r in labels]
        rows = [(a,'a',True,''),(b,'wrong',False,''),(d,None,False,'unsupported')]
        get = lambda x: score(labels,x)['py/call']
        self.assertEqual(get(rows),get(rows[::-1]+rows))
        self.assertEqual(get(rows),dict(sites=4,extracted=3,visible=1,explained=3,
                         correct=1,asserted=2,eligible=3,precision=.5,recall=1/3))
        self.assertEqual(get(rows+[(d,'guess',False,'')])['precision'],1/3)
        self.assertIsNone(get([])['precision'])
        for bad in (labels*2,[a[:3]+[-1,1,'call','a',1]]):
            self.assertRaises(ValueError,score,bad,[])
        self.assertRaises(ValueError,score,labels,[],2)
        self.assertEqual(len('é\r\n'.encode()),4)


class Matrix(unittest.TestCase):
    def test_two_occurrences(self):
        from flowpilot_core.analysis import parse_file, resolve
        raw = 'def f(): pass\r\n"é"; f(); f()'.encode()
        sites = resolve({'a.py':parse_file('a.py',raw)})
        offset = raw.index(b'\n')+1
        labels = [['py','a','a.py',i,i+3,'calls','f',1] for i in [raw.index(b'f()',offset),raw.rindex(b'f()')]]
        rows = [(['py','a','a.py',offset+s['column'],offset+s['end_column'],'calls'],'f',True,'') for s in sites]
        self.assertEqual(score(labels,rows)['py/calls']['correct'],2)
        rows[1] = (rows[1][0],'wrong',True,'')
        self.assertEqual(score(labels,rows)['py/calls']['correct'],1)

    def test_page(self):
        from accuracy.fixtures import index, WebIndex, on_first_page
        repeated = index(WebIndex, {'a.js':b'function a(){} function b(){'+b'a();'*14+b'}'})
        calls = [e for e in repeated.links if e['verb']=='calls']
        self.assertEqual(sum(on_first_page(repeated,e) for e in calls),12)
        for n in (1, 10):
            g = index(WebIndex, {'a.js':('function go(){'+''.join(f'fetch("/{i}");' for i in range(n))+'}').encode()})
            last = [e for e in g.links if e['verb']=='requests'][-1]
            self.assertEqual(on_first_page(g,last), n==1)

    def test_families(self):
        from accuracy.fixtures import report
        a = report()
        self.assertEqual(a, report())
        self.assertEqual(len(a['ordering']),34)
        self.assertEqual(len(a['scores']),4)
        self.assertEqual(sorted(v['sites'] for v in a['scores'].values()), [3,3,3,4])
        import json
        from pathlib import Path
        expected = json.loads((Path(__file__).parent/'accuracy/expected.json').read_text())
        expected['web'][1][2] = 'wrong'
        before = a['scores']['web/calls']
        after = report(expected)['scores']['web/calls']
        self.assertEqual(before['sites'],4)
        self.assertEqual(before['correct'],after['correct']+1)
        self.assertEqual(before['visible'],after['visible'])
        self.assertTrue(a['discovery']['repeat'])
        self.assertTrue(all(raw for _,_,raw,_ in a['ordering']))
        self.assertEqual(len(a['reversed_order']),34)
        self.assertEqual(a['discovery']['default_items'][0], 'Main.tscn')
        self.assertGreater(a['scores']['web/calls']['visible'],0)
        self.assertIsNone(a['scores']['python/calls']['visible'])
        self.assertIn('routes',a['discovery'])
