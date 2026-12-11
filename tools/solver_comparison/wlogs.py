import os as _os
RES=_os.environ.get('RESULTS',_os.path.join(_os.path.dirname(_os.path.abspath(__file__)),'results'))
INP=_os.environ.get('INPUTS',_os.path.expanduser('~/.cache/solver_comparison'))
FORK=_os.environ.get('FORK',_os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)),'..','..')))

import json,sys,glob,statistics as st
rows=[]
for f in sorted(glob.glob(sys.argv[1]+'/**/*_log.json',recursive=True)):
    d=json.load(open(f))
    pre=d.get('pre_auction') or {}; sb=d.get('settled_board') or {}; p=d.get('prediction') or {}
    dc=p.get('dark_components') or {}
    rows.append(dict(f=f.split('/')[-1],tier=d.get('tier'),pt=p.get('tier'),strategy=p.get('strategy_id'),round=pre.get('round'),stage=pre.get('stage'),
        lo=pre.get('est_low'),hi=pre.get('est_high'),true=sb.get('box_value'),status=sb.get('status'),vs=sb.get('value_source'),
        ev=p.get('ev_total'),p10=dc.get('p10'),p90=dc.get('p90'),p50=dc.get('p50'),maxbid=p.get('max_bid'),ess=dc.get('ess'),policy=dc.get('policy'),known=p.get('known_pct')))
print(len(rows)); 
import collections
print(collections.Counter((r['status'],r['vs']) for r in rows)); print(collections.Counter(r['strategy'] for r in rows)); print(collections.Counter(r['policy'] for r in rows)); print(collections.Counter(r['tier'] for r in rows)); print(collections.Counter(r['stage'] for r in rows))
ok=[r for r in rows if r['true'] and r['status']=='complete']
inref=[r for r in ok if r['lo'] and r['hi']]
print('with ref',len(inref),'true within ref',sum(r['lo']<=r['true']<=r['hi'] for r in inref))
for r in inref:
    if not r['lo']<=r['true']<=r['hi']: print('  OUT',r['f'],r['lo'],r['hi'],r['true'])
e=[r for r in ok if r['ev']]
ape=[abs(r['ev']-r['true'])/r['true'] for r in e]; bias=[(r['ev']-r['true'])/r['true'] for r in e]
print('n ev',len(e),'MAPE',st.mean(ape),'median APE',st.median(ape),'mean bias',st.mean(bias))
c=[r for r in e if r['p10'] and r['p90']]
print('p10-p90 coverage',sum(r['p10']<=r['true']<=r['p90'] for r in c),'/',len(c))
w=[r for r in ok if r['lo'] and r['hi']]
print('ref midpoint MAPE', st.mean(abs((r['lo']+r['hi'])/2-r['true'])/r['true'] for r in w))
print('ref width/true median', st.median((r['hi']-r['lo'])/r['true'] for r in w))
print('true position in ref (0=lo,1=hi):', [round((r['true']-r['lo'])/(r['hi']-r['lo']),2) for r in w if r['hi']>r['lo']][:80])
json.dump(rows,open(RES+'/wrows.json','w'))
