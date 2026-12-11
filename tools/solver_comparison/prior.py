import os as _os
RES=_os.environ.get('RESULTS',_os.path.join(_os.path.dirname(_os.path.abspath(__file__)),'results'))
INP=_os.environ.get('INPUTS',_os.path.expanduser('~/.cache/solver_comparison'))
FORK=_os.environ.get('FORK',_os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)),'..','..')))

import sys,json,glob,collections,statistics as st
sys.path.insert(0,FORK)
import numpy as np
import calculator_model as cm
from calculator_space import ITEMS
w=np.asarray(cm.catalog_weights(50000),float)
sys.path.insert(0,INP+'/zzz-gavel/catalog')
from engine import Catalog
cat=Catalog.load(INP+'/zzz-gavel/catalog/catalog.json')
# empirical
emp=collections.defaultdict(list); cnt=collections.defaultdict(list); cells=collections.defaultdict(list)
for f in glob.glob(INP+'/zzz-auction/backtest_data/**/*_log.json',recursive=True):
    d=json.load(open(f)); sb=d.get('settled_board') or {}
    if sb.get('status')!='complete' or d.get('tier')!='mid': continue
    c=collections.Counter()
    for it in sb['items']: emp[it['rarity']].append(it['exact_value']); c[it['rarity']]+=1
    for q in 'CBASZ': cnt[q].append(c[q])
    cells['all'].append(sb['occupied_cells'])
print('occupied cells: mean',st.mean(cells['all']),'min',min(cells['all']),'max',max(cells['all']))
print('grade | empirical items/board, mean value | fork prior mean value | gavel value^-0.7 mean value | gavel prior items/board')
gp={'C':10.171,'B':11.238,'A':5.646,'S':7,'Z':2.5}
for q in 'CBASZ':
    ix=[i for i,it in enumerate(ITEMS) if it['q']==q]
    fv=np.average([ITEMS[i]['price'] for i in ix],weights=w[ix])
    m=cat.qual==['C','B','A','S','Z'].index(q); v=cat.value[m]; p=v**-0.7
    gv=float((v*p).sum()/p.sum())
    print(q, round(st.mean(cnt[q]),2), round(st.mean(emp[q])), '|', round(fv), '|', round(gv), '|', gp[q], ' share boards with>=1:', round(sum(x>0 for x in cnt[q])/len(cnt[q]),2))
