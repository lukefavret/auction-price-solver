"""F2/F3 end-to-end harness. P5 grouped_price_draws fallback (partial_trials disabled). Args: nosel | sel | <8401 value>.
Run from the root of a PATCHED tree (see README.md), e.g.
    python3 docs/remediation/f2-f3/e2e_g.py <mode>
"""
import sys,numpy as np
from time import monotonic
sys.path.insert(0,'.')
import calculator_trials as CT, calculator_model as CM
from calculator_space import ITEMS
import calculator_live as L
L.partial_trials=lambda *a,**k:None
case=sys.argv[1]
def mark(i,x,y,**k):
    a=ITEMS[i];return dict(x=x,y=y,w=a['w'],h=a['h'],q=a['q'],cat=a['cat'],id=a['id'],**k)
if case=='sel':
    st=CM.state_for([],[mark(326,1,1,selected_by=('最高价值',)),mark(352,2,1)],3)
elif case=='nosel':
    st=CM.state_for([],[mark(326,1,1),mark(352,2,1)],3)
else:
    st=CM.state_for([],[mark(352,1,1)],4); st=st._replace(facts=(*st.facts,('全部/最高品质单价',int(case),int(case))))
job=L.BoardSearch(None,monotonic()+30)
L.sample_board(st,job,monotonic()+25)
r=job.result
print(case,'mean',r.distribution.mean if r.distribution else None,'scenarios',r.layouts)
