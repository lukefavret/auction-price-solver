"""F2/F3 end-to-end harness. P3 live sample_board, 8401 witness. Args: old|new VALUE [entry]. "old" restores the indicator likelihood.
Run from the root of a PATCHED tree (see README.md), e.g.
    python3 docs/remediation/f2-f3/e2e_w.py <mode>
"""
import sys,numpy as np
from time import monotonic
sys.path.insert(0,'.')
import calculator_trials as CT, calculator_model as CM
from calculator_space import ITEMS
MODE=sys.argv[1]; V=int(sys.argv[2])
if MODE=='old':
    one=lambda picks,facts:np.ones(picks.shape[1])
    CT.selection_weights=one; CM.selection_weights=one
import calculator_live as L
def mark(i,x,y,**k):
    a=ITEMS[i];return dict(x=x,y=y,w=a['w'],h=a['h'],q=a['q'],cat=a['cat'],id=a['id'],**k)
st=CM.state_for([],[mark(352,1,1)],4,entry=int(sys.argv[3]) if len(sys.argv)>3 else 0)
st=st._replace(facts=(*st.facts,('全部/最高品质单价',V,V)))
job=L.BoardSearch(None,monotonic()+25)
L.sample_board(st,job,monotonic()+22)
d=job.result.distribution
print(MODE,V,'mean',d.mean,'layouts',job.result.layouts)
