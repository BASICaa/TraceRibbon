"""Score frozen M59 examples. No fixture code is executed."""
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'tests'),str(ROOT)]
from accuracy.fixtures import (index, parse_file, resolve, WebIndex, DotNetIndex, GodotIndex,
                               PROJECT, ordering, discovery, on_first_page)

def observe(case, shift):
    path=case['path']
    body=case['source']
    raw=(('\n'+body).replace('\n','\r\n') if shift else body).encode()
    if case['language']=='python':
        parsed=parse_file(path,raw)
        return {s['id']:dict(s,path=path) for s in parsed['symbols']},resolve({path:parsed}),None
    adapter={'godot':GodotIndex,'csharp':DotNetIndex}.get(case['language'],WebIndex)
    files={path:raw}
    if adapter==DotNetIndex:
        files['App.csproj']=PROJECT
    graph=index(adapter,dict(reversed(files.items())) if shift else files)
    return graph.nodes,graph.links,graph

def locked():
    data=(ROOT/'tests/accuracy/holdout.json').read_bytes().replace(b'\r\n',b'\n')
    if sha256(data).hexdigest()!='8b720b464ddafcc1bfe4b26bab4769efee2cc19676f32ef4f8da11f785568900':
        raise ValueError('Changed labels')
    return json.loads(data)

def evaluate(case,shift):
    nodes,links,graph=observe(case,shift)
    path=case['path']
    sites=[(case[k+'Line' if k else 'line']+shift,case[k+'Column' if k else 'column']-1)
           for k in ('','negative')]
    for line,col in sites:
        assert case['source'].splitlines()[line-shift-1][col:].startswith(case['target'])
    relation='inherits' if case['language']=='csharp' else 'calls'
    choices=[e for e in links if e['path']==path and
             e.get('verb','calls') in (('base type','inherits') if relation=='inherits' else ('calls',))]
    def position(e):
        return e['line'],e['column']
    def confirmed(e):
        return e['status']=='resolved' and e['target'] is not None
    def matches(e):
        src,dest=nodes[e['source']],nodes[e['target']]
        return (position(e)==sites[0] and src['path']==dest['path']==path
                and src['name'].split('.')[-1]==case['owner']
                and dest['name'].split('.')[-1]==case['target']
                and dest['line']==case['declaration']+shift)
    good=[e for e in choices if confirmed(e) and matches(e)]
    negative=[e for e in choices if position(e)==sites[1]]
    eligible=1+int(case['negative']=='parameter')
    counts=dict(sites=eligible,extracted=sum(any(position(e)==s for e in choices) for s in sites[:eligible]),
                bindable=1,correct=int(bool(good)),asserted=sum(confirmed(e) for e in choices),
                false_confirmations=sum(confirmed(e) and not matches(e) for e in choices),
                non_site_edges=len(negative) if eligible==1 else 0)
    return dict(language=case['language'],relation=relation,counts=counts,
                first_page=on_first_page(graph,good[0]) if graph and good else None,
                negative=case['negative'],observations=[
                    dict(line=e['line'],column=e['column']+1,status=e['status'],
                         target=nodes[e['target']]['name'] if e['target'] else None,
                         evidence=e.get('evidence')) for e in choices])

def summarize(rows):
    counts=[r['counts'] for r in rows]
    metrics={}
    for name,num,den in [('extraction','extracted','sites'),('precision','correct','asserted'),
                         ('recall','correct','bindable')]:
        values=[r[num]/r[den] for r in counts if r[den]]
        total=sum(r[den] for r in counts)
        metrics[name]=dict(micro=sum(r[num] for r in counts)/total if total else None,
                           macro=sum(values)/len(values) if values else None,scored=len(values))
    return dict(rows=rows,metrics=metrics)

def main():
    cases=locked()
    data={name:summarize([evaluate(c,i) for c in cases])
          for i,name in enumerate(('original','shifted_crlf'))}
    pages=list(ordering())
    discovery_result=discovery()
    data.update(ordering=pages,reversed_equal=pages==list(ordering(True)),
                entry=dict(focus=discovery_result['focus'],initial=discovery_result['default_items']))
    print(json.dumps(data,indent=2,ensure_ascii=False))
    if (len(pages)!=34 or not all(found and page==1 for _,_,found,page in pages)
            or not data['reversed_equal'] or discovery_result['focus']!='Main.tscn'):
        return 1
    for name in ('original','shifted_crlf'):
        for row in data[name]['rows']:
            c=row['counts']
            if (c['correct']!=1 or c['false_confirmations'] or c['non_site_edges']
                    or c['extracted']!=c['sites'] or row['first_page'] is False):
                return 1
    return 0

if __name__=='__main__':
    sys.exit(main())
