"""F2/F3 end-to-end harness. P3 live sample_board, 16001 reveal on the S 180k tile. Modes: none | trunc | reject.
Run from the root of a PATCHED tree (see README.md), e.g.
    python3 docs/remediation/f2-f3/e2e.py <mode>
"""
import sys,numpy as np
from time import monotonic
sys.path.insert(0,'.')
import calculator_trials as CT, calculator_model as CM
from calculator_space import ITEMS
MODE=sys.argv[1]; SEED=int(sys.argv[2]) if len(sys.argv)>2 else 0
if MODE=='reject':
    CT.truncate_slots=lambda slots,allowed,w:(list(slots),1.)
import calculator_live as L
def mark(i,x,y,**k):
    a=ITEMS[i];return dict(x=x,y=y,w=a['w'],h=a['h'],q=a['q'],cat=a['cat'],id=a['id'],**k)
sel=() if MODE=='none' else ('最高价值',)
marks=[mark(326,1,1,selected_by=sel),mark(352,2,1)]
st=CM.state_for([{'key':'全部/件数','lo':6,'hi':6}] if 0 else [],marks,3,entry=0)
print(MODE,st.facts)
job=L.BoardSearch(None,monotonic()+20)
L.sample_board(st,job,monotonic()+18)
d=job.result.distribution
r=job.result
print(MODE,'source',getattr(r,'source',None),'mean',getattr(d,'mean',None),'layouts',getattr(r,'layouts',None))
