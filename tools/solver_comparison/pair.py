import os as _os
RES=_os.environ.get('RESULTS',_os.path.join(_os.path.dirname(_os.path.abspath(__file__)),'results'))
INP=_os.environ.get('INPUTS',_os.path.expanduser('~/.cache/solver_comparison'))
FORK=_os.environ.get('FORK',_os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)),'..','..')))

import json,sys,statistics as st,random
def load(p): return {r['file']:r for r in map(json.loads,open(p))}
kind=sys.argv[1]
B={k:load(f'{RES}/{kind}_{k}.jsonl') for k in ('w','nerou2','luke')}
if kind=='real':
    B['luke_noref']=load(RES+'/real_luke_noref.jsonl')
    g={r['file']:dict(r,ev=r['ev']) for r in json.load(open(RES+'/gavel.json'))}
else:
    g={r['file']:r for r in json.load(open(RES+'/gavel_synth.json'))}
B['gavel']=g
common=[f for f in B['w'] if all(B[k].get(f,{}).get('ev') for k in B)]
print('common',len(common))
def ape(k,f): r=B[k][f]; return abs(r['ev']-r['true'])/r['true']
scen=lambda f: f.split('_')[1] if kind=='syn' else 'real'
for s in sorted(set(map(scen,common))):
    fs=[f for f in common if scen(f)==s]
    print('==',s,len(fs))
    for k in B:
        a=[ape(k,f) for f in fs]; bias=[(B[k][f]['ev']-B[k][f]['true'])/B[k][f]['true'] for f in fs]
        cov=sum(B[k][f]['p10']<=B[k][f]['true']<=B[k][f]['p90'] for f in fs)
        print(f'  {k:11s} MAPE {st.mean(a):.3f} med {st.median(a):.3f} bias {st.mean(bias):+.3f} cov80 {cov}/{len(fs)} w10 {sum(x<=.1 for x in a)}')
    rnd=random.Random(0)
    for a,b in (('luke','w'),('luke','gavel'),('w','gavel'),('luke','nerou2')):
        d=[ape(a,f)-ape(b,f) for f in fs]
        boots=sorted(st.mean(rnd.choices(d,k=len(d))) for _ in range(2000))
        print(f'  {a}-{b}: mean dAPE {st.mean(d):+.3f} 95%CI [{boots[50]:+.3f},{boots[1950]:+.3f}] wins {sum(x<0 for x in d)}/{len(d)}')
