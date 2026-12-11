"""F2/F3 end-to-end harness. P6 non-conditional partial_trials via simulate_board(state, False). Modes: none | trunc | reject.
Run from the root of a PATCHED tree (see README.md), e.g.
    python3 docs/remediation/f2-f3/e2e_nc.py <mode>
"""
import sys,numpy as np
sys.path.insert(0,'.')
import calculator_trials as CT, calculator_model as CM
from calculator_space import ITEMS
MODE=sys.argv[1]
if MODE=='reject':CT.truncate_slots=lambda s,a,w:(list(s),1.)
def mark(i,x,y,**k):
    a=ITEMS[i];return dict(x=x,y=y,w=a['w'],h=a['h'],q=a['q'],cat=a['cat'],id=a['id'],**k)
sel=() if MODE=='none' else ('最高价值',)
st=CM.state_for([],[mark(326,1,1,selected_by=sel),mark(352,2,1)],3)
st=st._replace(turn=2)
out=CM.simulate_board(st,False)
if out is None:print(MODE,'None');sys.exit()
v,w=out[0],np.asarray(out[1],float)
print(MODE,'mean',round(float(v@(w/w.sum()))),'n',len(v))
