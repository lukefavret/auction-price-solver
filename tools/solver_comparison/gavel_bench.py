import sys, json, glob, os, time
GR, WR, out = sys.argv[1:4]
sys.path.insert(0, os.path.join(GR, 'catalog'))
from engine import Catalog, GameState, Block, estimate, revealed_range, Prior
from clue_lib import normalize, parse
cat = Catalog.load(os.path.join(GR, 'catalog', 'catalog.json'))
CATMAP = {'服饰日用': '日用服饰'}
recs = []
for f in sorted(glob.glob(os.path.join(WR, 'backtest_data', '**', '*_log.json'), recursive=True)):
    d = json.load(open(f)); sb = d.get('settled_board') or {}
    if sb.get('status') != 'complete': continue
    scen = d.get('scenario')
    pre = d['pre_auction']; b = pre['board']
    blocks = []
    for it in b['items']:
        q = it.get('rarity') if it.get('rarity') in tuple('CBASZ') else None
        c = it.get('category'); c = CATMAP.get(c, c)
        blocks.append(Block(h=it['h'], w=it['w'], quality=q, category=c))
    clues = []
    for t in d.get('text_clues') or []:
        t2 = t.split('：', 1)[-1] if '：' in t[:6] else t
        c = parse(normalize(t2))
        if c.get('kind') != 'unknown' and 'value' in c: clues.append(c)
    ref = (pre['est_low'], pre['est_high']) if pre.get('est_low') and pre.get('est_high') else None
    session = '富豪' if d.get('tier') == 'vip' else '新贵'
    rr = revealed_range(cat, GameState(session=session, blocks=blocks, clues=clues, rotate_ok=False))
    st = GameState(session=session, blocks=blocks, clues=clues, ref_range=ref, black_cells=b.get('unknown_cells'), rotate_ok=False)
    t0 = time.perf_counter(); r = estimate(cat, st, seed=1); dt = time.perf_counter() - t0
    st2 = GameState(session=session, blocks=blocks, clues=clues, ref_range=None, black_cells=b.get('unknown_cells'), rotate_ok=False)
    r2 = estimate(cat, st2, seed=1)
    recs.append(dict(scenario=scen, file=os.path.basename(f), true=sb['box_value'], ref=ref, revealed_range=rr, ev=round(r.mean), p10=round(r.q(.1)), p90=round(r.q(.9)),
                     ess=round(r.ess), relax=r.relax, secs=round(dt, 2), ev_noref=round(r2.mean), nclues=len(clues), ntext=len(d.get('text_clues') or [])))
json.dump(recs, open(out, 'w'), ensure_ascii=False, indent=0)
print(len(recs))
