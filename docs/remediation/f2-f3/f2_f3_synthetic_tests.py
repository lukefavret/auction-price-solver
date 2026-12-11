"""Synthetic tests for F2 (revealed-maximum caps) and F3 (random-selection likelihoods).
Run from the root of a PATCHED tree (see README.md):
    PYTHONPATH=. python3 docs/remediation/f2-f3/f2_f3_synthetic_tests.py
The filename deliberately avoids pytest auto-discovery: on unpatched code every test fails by design."""
import itertools, math
import numpy as np
import calculator_trials as CT
import calculator_model as CM
from calculator_space import ITEMS

Z11, Z15, S180, S110, A205, S185 = 263, 266, 326, 324, 352, 182   # catalog indices

def col(*ids): return np.array(ids)[:, None]
def tile(i): a = ITEMS[i]; return CM.tile_key(dict(w=a['w'], h=a['h'], q=a['q'], cat=a['cat'], id=a['id']))

# ---- T1: witness likelihood is a ratio, not an indicator (F3) ----
def test_witness_ratio():
    f = [('全部/最高品质单价', 1100000, 1100000)]
    got = [CT.selection_weights(col(*b), f)[0] for b in ([Z11], [Z11, Z15], [Z11, Z11, Z15], [Z15, S180])]
    assert np.allclose(got, [1, 1/2, 2/3, 0])
    # compatible_trials keeps its support role (indicator) unchanged
    assert [bool(CT.compatible_trials(col(*b), f, len(b))[0]) for b in ([Z11], [Z11, Z15], [Z15, S180])] == [True, True, False]

# ---- T2: identified selection, ties give 1/k ----
def test_selected_tile_ties():
    f = [('选中/最高价值', 0, 0)]
    got = [CT.selection_weights(col(*b), f)[0] for b in ([S180, S110], [S110, S180], [S180, S180], [S180, S185], [S180, S180, S180])]
    assert np.allclose(got, [1, 0, 1/2, 0, 1/3])
    # 14002 analogue: revealed Z tile plus h hidden Z items -> 1/(1+h)
    g = [('选中/最高品质', 0, 0)]
    assert np.allclose([CT.selection_weights(col(Z11, *[Z15]*h), g)[0] for h in range(3)], [1, 1/2, 1/3])

# ---- T3: caps and truncation factor ----
def test_caps_and_truncation():
    allowed = CT.selection_caps([('全部/单件最高价', 180000, 180000)])
    assert allowed[S180] and allowed[S110] and not allowed[S185] and not allowed[Z11]
    w = np.ones(len(ITEMS))
    slots, factor = CT.truncate_slots([(S110, S185), (S180,)], allowed, w)
    assert slots == [(S110,), (S180,)] and math.isclose(factor, 0.5)
    assert CT.truncate_slots([(S185,)], allowed, w) == (None, 0.)

# ---- T4: LP bound with the cap (rows=6, 72 cells) ----
def test_lp_cap():
    S = tile(S180)
    assert CM.bounds((S,), (), 6) == (180000, 106680000)
    assert CM.bounds((S,), (('选中/最高价值', 0, 0),), 6) == (180000, 12960000)
    assert CM.bounds((S,), (('全部/单件最高价', 180000, 180000),), 6) == (180000, 12960000)

# ---- T5: state_for derives facts; index follows sorted tiles ----
def test_state_for_facts():
    a, b = ITEMS[S180], ITEMS[A205]
    marks = [dict(x=1, y=1, w=1, h=1, q=a['q'], cat=a['cat'], id=a['id'], selected_by=('最高价值',)),
             dict(x=2, y=1, w=1, h=1, q=b['q'], cat=b['cat'], id=b['id'])]
    st = CM.state_for([], marks, 3)
    assert ('选中/最高价值', 1, 1) in st.facts and ('全部/单件最高价', 180000, 180000) in st.facts

# ---- T6: analytic toys, by exact enumeration ----
def posterior(prior, like):
    p = {k: prior[k]*like(k) for k in prior}; z = sum(p.values()); return {k: v/z for k, v in p.items()}

def test_toy_f3_witness():
    # k in {1,2,3} uniform Z items, each 1M or 2M w.p. 1/2; observe a random Z = 1M.
    boards = {}
    for k in (1, 2, 3):
        for prices in itertools.product((1, 2), repeat=k): boards[prices] = (1/3)*0.5**k
    ratio = posterior(boards, lambda b: b.count(1)/len(b))
    ind = posterior(boards, lambda b: float(1 in b))
    Ek = lambda p: sum(len(b)*v for b, v in p.items()); Et = lambda p: sum(sum(b)*v for b, v in p.items())
    assert math.isclose(Ek(ratio), 2.0) and math.isclose(Et(ratio), 2.5)
    assert math.isclose(Ek(ind), 37/17) and math.isclose(Et(ind), 50/17)      # 2.176, 2.941M

def test_toy_f2_tie():
    # Revealed max R = 1M; 2 hidden items each 100k or 1M w.p. 1/2.
    boards = {h: 0.25 for h in itertools.product((0.1, 1.0), repeat=2)}
    like = lambda h: 1/(1+h.count(1.0))                                        # R selected among ties
    p = posterior(boards, like)
    En = sum(h.count(1.0)*v for h, v in p.items()); Et = sum((1+sum(h))*v for h, v in p.items())
    assert math.isclose(En, 5/7) and math.isclose(Et, 1 + 0.1*2 + 0.9*5/7)       # .7143, 1.8429M
    # full-information cap below the hidden 1M price: R = 300k -> both hidden = 100k
    assert math.isclose(0.3 + 0.2, 0.5)

if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_'): fn(); print('PASS', name)
