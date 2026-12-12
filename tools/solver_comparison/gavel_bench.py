import sys, json, glob, os, time
GR, WR, out = sys.argv[1:4]
sys.path.insert(0, os.path.join(GR, 'catalog'))
from engine import Catalog, GameState, Block, estimate, revealed_range, Prior
from clue_lib import normalize, parse
cat = Catalog.load(os.path.join(GR, 'catalog', 'catalog.json'))
CATMAP = {'服饰日用': '日用服饰'}


def exact_ids(q, c, h, w, v):
    """Catalog ids matching a fully revealed item (grade, category, outline either way round, exact value)."""
    return [i for i in cat.by_id if cat.by_id[i]['quality'] == q and cat.by_id[i]['type'] == c
            and cat.by_id[i]['value'] == v and {cat.by_id[i]['h'], cat.by_id[i]['w']} == {h, w}] or \
           [i for i in cat.by_id if cat.by_id[i]['quality'] == q and cat.by_id[i]['value'] == v]
recs = []
for f in sorted(glob.glob(os.path.join(WR, 'backtest_data', '**', '*_log.json'), recursive=True)):
    d = json.load(open(f)); sb = d.get('settled_board') or {}
    if sb.get('status') != 'complete': continue
    scen = d.get('scenario')
    pre = d['pre_auction']; b = pre['board']
    blocks = []; nexact = 0
    for it in b['items']:
        q = it.get('rarity') if it.get('rarity') in tuple('CBASZ') else None
        c = it.get('category'); c = CATMAP.get(c, c)
        # Dashed items carry placeholder dimensions, not a confirmed outline.
        h, w = (None, None) if it.get('dashed') else (it['h'], it['w'])
        if it.get('full_info') and it.get('exact_value') is not None:
            ids = exact_ids(q, c, it['h'], it['w'], it['exact_value'])
            if ids:
                nexact += 1
                blocks.append(Block(h=h, w=w, quality=q, category=c, item_id=ids[0] if len(ids) == 1 else None,
                                    cands=ids if len(ids) > 1 else None))
                continue
        blocks.append(Block(h=h, w=w, quality=q, category=c))
    clues = []; full_cats = []; full_qs = []
    for t in d.get('text_clues') or []:
        t2 = t.split('：', 1)[-1] if '：' in t[:6] else t
        c = parse(normalize(t2))
        k = c.get('kind')
        # Deterministic reveals: every item of that category / grade is now on the board.
        if k == 'reveal_cat_all' and c.get('category'): full_cats.append(CATMAP.get(c['category'], c['category']))
        elif k == 'reveal_quality_all' and c.get('quality'): full_qs.append(c['quality'])
        elif k != 'unknown' and 'value' in c: clues.append(c)
    full_cats = sorted(set(full_cats)); full_qs = sorted(set(full_qs))
    ref = (pre['est_low'], pre['est_high']) if pre.get('est_low') and pre.get('est_high') else None
    tier = os.environ.get('TIER') or d.get('tier')
    session = '富豪' if tier == 'vip' else '新贵'
    rr = revealed_range(cat, GameState(session=session, blocks=blocks, clues=clues, full_categories=full_cats, full_qualities=full_qs, rotate_ok=False))
    st = GameState(session=session, blocks=blocks, clues=clues, ref_range=ref, black_cells=b.get('unknown_cells'), full_categories=full_cats, full_qualities=full_qs, rotate_ok=False)
    t0 = time.perf_counter(); r = estimate(cat, st, seed=1); dt = time.perf_counter() - t0
    st2 = GameState(session=session, blocks=blocks, clues=clues, ref_range=None, black_cells=b.get('unknown_cells'), full_categories=full_cats, full_qualities=full_qs, rotate_ok=False)
    r2 = estimate(cat, st2, seed=1)
    recs.append(dict(scenario=scen, file=os.path.basename(f), true=sb['box_value'], ref=ref, revealed_range=rr, ev=round(r.mean), p10=round(r.q(.1)), p90=round(r.q(.9)),
                     ess=round(r.ess), relax=r.relax, secs=round(dt, 2), ev_noref=round(r2.mean), nclues=len(clues), nexact=nexact, full_cats=full_cats, full_qs=full_qs, ntext=len(d.get('text_clues') or [])))
json.dump(recs, open(out, 'w'), ensure_ascii=False, indent=0)
print(len(recs))
