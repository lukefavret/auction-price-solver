import os as _os
RES=_os.environ.get('RESULTS',_os.path.join(_os.path.dirname(_os.path.abspath(__file__)),'results'))
INP=_os.environ.get('INPUTS',_os.path.expanduser('~/.cache/solver_comparison'))
FORK=_os.environ.get('FORK',_os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)),'..','..')))

import json,statistics as st
rows=json.load(open(RES+'/wrows.json'))
ok=[r for r in rows if r['true'] and r['status']=='complete' and r['tier']=='mid']
v=[r['true'] for r in ok]
print('n',len(v),'mean',st.mean(v),'sd',st.pstdev(v),'min',min(v),'max',max(v))
loo=[abs((sum(v)-x)/(len(v)-1)-x)/x for x in v]
print('LOO tier-mean MAPE',st.mean(loo),'median',st.median(loo))
med=st.median(v); print('median predictor MAPE',st.mean(abs(med-x)/x for x in v))
e=[r for r in ok if r['ev']]
print('wuwang ev MAPE same set',st.mean(abs(r['ev']-r['true'])/r['true'] for r in e), len(e))
# known pct relation
for r in sorted(e,key=lambda r:r['known'] or 0)[:5]: print(r['known'],r['ev'],r['true'])
