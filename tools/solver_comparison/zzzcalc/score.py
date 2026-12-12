import sys,json,glob,statistics as st
B={b['file']:b for b in json.load(open(sys.argv[1]))}
R={}
for f in sys.argv[2:]:
    for l in open(f): r=json.loads(l); R[r['file']]=r
print('boards scored',len(R),'of',len(B))
ape=lambda e,t: abs(e-t)/t
rows=[]
for f,r in R.items():
    b=B[f]; t=b['true']
    rows.append(dict(f=f,t=t,fork=b['fork']['ev'],fp10=b['fork']['p10'],fp90=b['fork']['p90'],gav=b['gavel']['ev'],gp10=b['gavel']['p10'],gp90=b['gavel']['p90'],
      site=r.get('mean'),sp10=r.get('p10'),sp90=r.get('p90'),oracle=(r.get('oracle') or {}).get('mean'),n=r.get('n'),nf=r.get('nFinal'),tn=b['trueN'],count=r.get('count'),
      lo=b['est_low'],man=r.get('manual'),err=r.get('err')))
def summ(name,key,lo=None,hi=None,subset=None):
    rs=[x for x in (subset or rows) if x[key]]
    if not rs: return print(name,'none')
    e=[ape(x[key],x['t']) for x in rs]; bias=[(x[key]-x['t'])/x['t'] for x in rs]
    cov='' if not lo else f" cov80 {sum(x[lo]<=x['t']<=x[hi] for x in rs)/len(rs):.0%}"
    print(f"{name:22s} n={len(rs):2d} MAPE {st.mean(e):.1%} median {st.median(e):.1%} bias {st.mean(bias):+.1%}{cov}")
summ('site (screen-share)','site','sp10','sp90')
ok=[x for x in rows if x['site']]
print('-- same boards where site produced an estimate:')
summ('  site',"site",'sp10','sp90',ok); summ('  fork','fork','fp10','fp90',ok); summ('  gavel','gav','gp10','gp90',ok)
summ('  site, true cell count','oracle',subset=ok)
print('-- all boards:'); summ('  fork','fork','fp10','fp90'); summ('  gavel','gav','gp10','gp90')
fail=[x for x in rows if not x['site']]
print('site no estimate:',len(fail), 'errors:', {x['err'][:20] if x['err'] else None for x in fail})
print('n est vs true: under',sum(x['n']<x['tn'] for x in rows if x['n']),'exact',sum(x['n']==x['tn'] for x in rows if x['n']),'over',sum(x['n']>x['tn'] for x in rows if x['n']), 'median gap',st.median([x['tn']-x['n'] for x in rows if x['n']]))
# manual: floor + scoped range
m=[x for x in rows if x['man'] and 'min' in x['man'] and x['lo']]
inr=sum(x['lo']+x['man']['min']<=x['t']<=x['lo']+x['man']['max'] for x in m)
print(f"manual tab (floor+clue-scoped range): {len(m)} boards, truth inside {inr}, median width {st.median([(x['man']['max']-x['man']['min'])/x['t'] for x in m]):.0%} of truth, midpoint MAPE {st.mean([ape(x['lo']+(x['man']['min']+x['man']['max'])/2,x['t']) for x in m]):.1%}")
print('manual no clues/none:',sum(1 for x in rows if not (x['man'] and 'min' in x['man'])))
# paired fork - site
if ok:
    import random; random.seed(1); d=[ape(x['fork'],x['t'])-ape(x['site'],x['t']) for x in ok]
    bs=sorted(st.mean(random.choices(d,k=len(d))) for _ in range(4000)); print(f"fork minus site APE: {st.mean(d):+.1%} CI [{bs[100]:+.1%},{bs[3900]:+.1%}]")
print('\nper board: file true fork site gavel  (site n est/true)')
for x in sorted(rows,key=lambda x:x['f']): print(x['f'][:6],x['t'],x['fork'],round(x['site']) if x['site'] else '-',x['gav'],f"{x['n']}/{x['tn']}")
