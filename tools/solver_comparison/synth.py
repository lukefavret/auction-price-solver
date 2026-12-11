"""Build synthetic pre-final observations from real settled layouts in Wuwang777's logs."""
import sys, json, glob, os, random
WR, OUT = sys.argv[1:3]
SCEN = {'sparse': (0.30, ['count:C', 'cells:B']), 'rich': (0.60, ['count:B', 'cells:A', 'total:S'])}
n = 0
for f in sorted(glob.glob(os.path.join(WR, 'backtest_data', '**', '*_log.json'), recursive=True)):
    d = json.load(open(f)); sb = d.get('settled_board') or {}
    if sb.get('status') != 'complete' or d.get('tier') != 'mid': continue
    items = sb['items']
    for name, (frac, clues) in SCEN.items():
        rng = random.Random(f'{os.path.basename(f)}-{name}')
        k = max(1, round(frac * len(items)))
        shown = rng.sample(items, k)
        covered = {tuple(p) for it in shown for p in it['positions']}
        dark = [[r, c] for r in range(10) for c in range(12) if (r, c) not in covered]
        bitems = [dict(r=it['r'], c=it['c'], w=it['w'], h=it['h'], cells=it['cells'], rarity=it['rarity'], dashed=False, category=it['category']) for it in shown]
        text = []
        for cl in clues:
            kind, q = cl.split(':')
            sel = [it for it in items if it['rarity'] == q]
            if kind == 'count': text.append(f'所有{q}级藏品的总数量为{len(sel)}件。')
            elif kind == 'cells': text.append(f'所有{q}级藏品的总占格数为{sum(it["cells"] for it in sel)}格。')
            elif kind == 'total':
                if sel: text.append(f'所有{q}级藏品的总价值为{sum(it["exact_value"] for it in sel):,}。')
                else: text.append(f'所有{q}级藏品的总数量为0件。')
        rec = dict(match_id=d['match_id'] + '-' + name, tier='mid', agent_mode='general', scenario=name,
                   pre_auction=dict(round=4, stage='buy', est_low=None, est_high=None, spent=0,
                                    board=dict(items=bitems, unknown_cells=len(dark), revealed_cells=120 - len(dark), dark_cells=dark, has_chat_sticker=False), agent_skill={}),
                   settled_board=dict(status='complete', box_value=sb['box_value']), text_clues=text, valuation_trace=[])
        os.makedirs(os.path.join(OUT, 'backtest_data', name), exist_ok=True)
        json.dump(rec, open(os.path.join(OUT, 'backtest_data', name, os.path.basename(f).replace('_log', f'_{name}_log')), 'w'), ensure_ascii=False)
        n += 1
print(n)
