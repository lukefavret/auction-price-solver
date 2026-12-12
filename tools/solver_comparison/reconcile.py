"""Re-score the real-board benchmark after the 2026-12-11 review (see RECONCILIATION.md).

usage: python -I reconcile.py
Reads results/real_{w,nerou2,luke}.jsonl + gavel.json (room as logged, "mid")
and results/real_{w,nerou2,luke}_vip.jsonl + gavel_vip.json (room forced to Tycoon),
plus the input logs, and prints:
  - per-board room indicators and data-quality exclusions
  - MAPE / bias / 80% coverage per engine, both room assumptions, on the clean set
  - coverage counting only probabilistic outputs (bounds-only fallbacks separated)
  - paired fork-minus-gavel bootstrap CI
  - reference-range checks on the clean set
"""
import glob, json, os, random, statistics as st
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.environ.get('RESULTS', os.path.join(HERE, 'results'))
INP = os.environ.get('INPUTS', os.path.expanduser('~/.cache/solver_comparison'))

# ---- inputs and data quality -------------------------------------------------
logs = {}
for f in sorted(glob.glob(os.path.join(INP, 'zzz-auction', 'backtest_data', '**', '*_log.json'), recursive=True)):
    d = json.load(open(f))
    if (d.get('settled_board') or {}).get('status') == 'complete':
        logs[os.path.basename(f)] = d


def room_signals(d):
    st_ = [t.get('state') or {} for t in d.get('valuation_trace') or []]
    prices = [c['price'] for s in st_ for c in (s.get('clues') or []) if isinstance(c, dict) and c.get('price')]
    bids = [b for s in st_ for b in (s.get('bids') or []) if b]
    return dict(step500=any(s.get('bid_step') == 500000 for s in st_), step250=any(s.get('bid_step') == 250000 for s in st_),
                price_hi=any(p >= 5500 for p in prices), price_lo=any(1500 <= p <= 4500 for p in prices),
                off_grid_bid=any(b % 250000 for b in bids))


def settlement_consistent(d):
    pre = d['pre_auction']['board']['items']; sb = d['settled_board']['items']
    pc = sum(i['cells'] for i in pre if not i.get('dashed')); sc = sum(i['cells'] for i in sb)
    pg = Counter(i['rarity'] for i in pre if i['rarity'] in 'CBASZ'); sg = Counter(i['rarity'] for i in sb)
    return sc >= pc and all(sg[g] >= n for g, n in pg.items())


print('== room signals (tier label, signals) over', len(logs), 'settled logs')
sig = Counter((d['tier'],) + tuple(k for k, v in room_signals(d).items() if v) for d in logs.values())
for k, v in sig.items(): print('  ', k, v)

excl = {}
for f, d in logs.items():
    p = d['pre_auction']
    if p.get('round') != 5 or p.get('stage') != 'final_bid':
        excl[f] = f"pre-auction snapshot is round {p.get('round')} {p.get('stage')}, not the final bid"
    if not settlement_consistent(d):
        excl[f] = 'settled board contradicts the pre-auction board (fewer cells or grades than were already visible)'
print('== excluded'); [print('  ', f, '-', why) for f, why in excl.items()]
clean = [f for f in logs if f not in excl]


# ---- engine results ------------------------------------------------------------
def jl(p): return {r['file']: r for r in map(json.loads, open(p))} if os.path.exists(p) else {}


def jg(p): return {r['file']: r for r in json.load(open(p))} if os.path.exists(p) else {}


RUNS = {room: dict(w=jl(f'{RES}/real_w{sfx}.jsonl'), nerou2=jl(f'{RES}/real_nerou2{sfx}.jsonl'),
                   luke=jl(f'{RES}/real_luke{sfx}.jsonl'), gavel=jg(f'{RES}/gavel{sfx}.json'))
        for room, sfx in (('as logged (New Money)', ''), ('Tycoon', '_vip'))}


def bounds_only(r): return r.get('backend') is not None and r.get('source', '') == ''


def ape(r): return abs(r['ev'] - r['true']) / r['true']


for room, B in RUNS.items():
    if not all(B.values()): print('== missing results for', room); continue
    fs = [f for f in clean if all(B[k].get(f, {}).get('ev') for k in B)]
    print(f'\n== room: {room}; clean boards every engine completed: {len(fs)}')
    for k, R in B.items():
        a = [ape(R[f]) for f in fs]; b = [(R[f]['ev'] - R[f]['true']) / R[f]['true'] for f in fs]
        cov = sum(R[f]['p10'] <= R[f]['true'] <= R[f]['p90'] for f in fs)
        prob = [f for f in fs if not bounds_only(R[f])]
        pcov = sum(R[f]['p10'] <= R[f]['true'] <= R[f]['p90'] for f in prob)
        zero = sum(R[f]['p10'] == R[f]['p90'] for f in prob)
        print(f'  {k:7s} MAPE {st.mean(a):.3f} med {st.median(a):.3f} bias {st.mean(b):+.3f} '
              f'cov80 all {cov}/{len(fs)} | probabilistic only {pcov}/{len(prob)} (bounds-only {len(fs) - len(prob)}, zero-width {zero})')
    rnd = random.Random(0)
    for x, y in (('luke', 'gavel'), ('luke', 'w'), ('w', 'gavel'), ('luke', 'nerou2')):
        d = [ape(B[x][f]) - ape(B[y][f]) for f in fs]
        bs = sorted(st.mean(rnd.choices(d, k=len(d))) for _ in range(4000))
        print(f'  {x}-{y}: {st.mean(d):+.3f} 95%CI [{bs[100]:+.3f},{bs[3900]:+.3f}] {x} better on {sum(v < 0 for v in d)}/{len(d)}')
    L = B['luke']
    for name, fn in (('bounds-only', lambda r: bounds_only(r)), ('collapsed', lambda r: not bounds_only(r) and r['p10'] == r['p90']),
                     ('grouped fallback', lambda r: r.get('source') == '可行摆放粗估' and r['p10'] != r['p90']),
                     ('sampler', lambda r: r.get('source') == '本盘组合推演' and r['p10'] != r['p90'])):
        g = [f for f in fs if fn(L[f])]
        if g: print(f'    fork {name}: n={len(g)} fork {st.mean(ape(L[f]) for f in g):.3f} gavel {st.mean(ape(B["gavel"][f]) for f in g):.3f} excess {sum(ape(L[f]) - ape(B["gavel"][f]) for f in g):.2f}')
    print('    total excess', round(sum(ape(L[f]) - ape(B['gavel'][f]) for f in fs), 2))

# ---- reference range ---------------------------------------------------------
print('\n== reference range on clean boards')
ref = [(d['pre_auction'].get('est_low'), d['pre_auction'].get('est_high'), d['settled_board']['box_value']) for f, d in logs.items() if f in clean]
ref = [r for r in ref if r[0] and r[1]]
print('  with L and U', len(ref), 'true>=L', sum(t >= l for l, u, t in ref), 'true>U', sum(t > u for l, u, t in ref))
print('  Z on settled board', sum(any(i['rarity'] == 'Z' for i in logs[f]['settled_board']['items']) for f in clean), 'of', len(clean))

# ---- synthetic set (built from the same settled layouts) ------------------------
print('\n== synthetic set; layouts from excluded boards dropped')
for room, sfx in (('as logged (New Money)', ''), ('Tycoon', '_vip')):
    B = dict(w=jl(f'{RES}/syn_w{sfx}.jsonl'), nerou2=jl(f'{RES}/syn_nerou2{sfx}.jsonl'), luke=jl(f'{RES}/syn_luke{sfx}.jsonl'),
             gavel=jg(f'{RES}/gavel_synth{sfx}.json'))
    if not all(B.values()): print('  missing', room); continue
    base = lambda f: f.split('_')[0] + '_log.json'
    fs = [f for f in B['luke'] if base(f) not in excl and all(B[k].get(f, {}).get('ev') for k in B)]
    for sc in ('sparse', 'rich'):
        x = [f for f in fs if f.split('_')[1] == sc]
        row = []
        for k, R in B.items():
            prob = [f for f in x if not bounds_only(R[f])]
            row.append(f"{k} {st.mean(ape(R[f]) for f in x):.3f} cov {sum(R[f]['p10'] <= R[f]['true'] <= R[f]['p90'] for f in prob)}/{len(prob)}")
        print(f'  {room} {sc} n={len(x)}: ' + ' | '.join(row))
