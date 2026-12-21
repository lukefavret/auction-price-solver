"""Run Wuwang777's recorded pre-final-bid boards through a chosen calc_exact backend.
usage: python -I bench.py <backend: w|luke|nerou2> <wuwang_root> <luke_root> <nerou_root> <budget_s> <out.jsonl> [noref] [files...]"""
import sys, json, time, glob, os, importlib
backend, WR, LR, NR, budget, out = sys.argv[1:7]
noref = len(sys.argv) > 7 and sys.argv[7] == 'noref'
files = [a for a in sys.argv[7:] if a.endswith('.json')]
sys.path.insert(0, WR)
import numpy as np
from auction_advisor import exact_calc_engine as ece
from auction_advisor.catalog import load_catalog
from auction_advisor.strategies import default_strategies_dir, load_strategies
from auction_advisor.valuation import ValuationEngine
if backend in ('luke', 'nerou2'):
    root = os.path.realpath(LR if backend == 'luke' else NR)
    sys.path.insert(1, root)
    cm = importlib.import_module('calculator_model'); cl = importlib.import_module('calculator_live'); cs = importlib.import_module('calculator_space')
    assert os.path.realpath(cm.__file__).startswith(root + os.sep), cm.__file__
    ece.cm, ece.cl, ece.cs = cm, cl, cs
    import calculator_groups
    ece.BoardInfeasible = calculator_groups.BoardInfeasible
from pathlib import Path; items = load_catalog(Path(WR) / 'assets' / 'catalog' / 'items.csv')
strategies = load_strategies(default_strategies_dir())
engine = ValuationEngine(items, None, strategies=strategies, strategy_id='exact_calc')
if not files:
    files = sorted(glob.glob(os.path.join(WR, 'backtest_data', '**', '*_log.json'), recursive=True))
with open(out, 'a') as fo:
    for f in files:
        d = json.load(open(f))
        sb = d.get('settled_board') or {}
        if sb.get('status') != 'complete': continue
        pre = d['pre_auction']
        trace = d.get('valuation_trace') or []
        mr = max([(t.get('state') or {}).get('max_round_seen') or 0 for t in trace] + [4])
        mr = min(mr, 4)
        state = dict(board=pre['board'], round_num=pre.get('round'), stage=pre.get('stage'), est_low=None if noref else pre.get('est_low'),
                     est_high=None if noref else pre.get('est_high'), spent=pre.get('spent'), agent_skill=pre.get('agent_skill') or {})
        cfg = getattr(engine.strategy, 'exact_calc', None)
        if isinstance(cfg, dict): cfg['solve_budget_s'] = float(budget)
        ece._SOLVE_CACHE.clear()
        t0 = time.perf_counter(); err = None; res = None
        try:
            res = ece.evaluate_exact_calc(engine, state, d.get('text_clues') or [], agent_mode=d.get('agent_mode') or 'general',
                                          max_round=mr, tier=os.environ.get('TIER') or d.get('tier') or 'mid')
        except Exception as e:
            err = f'{type(e).__name__}: {e}'[:300]
        dt = time.perf_counter() - t0
        rec = dict(file=os.path.basename(f), backend=backend + ('_noref' if noref else ''), true=sb.get('box_value'), secs=round(dt, 2), err=err,
                   logged_ev=(d.get('prediction') or {}).get('ev_total'))
        if res:
            dc = res['dark_components']
            rec.update(ev=res['ev_total'], p10=dc['p10'], p50=dc['p50'], p90=dc['p90'], caption=dc['caption'], source=dc['reliability_source'],
                       ess=dc['ess'], max_bid=res['max_bid'], eff_round=res.get('eff_round'))
        # The pinned adapter reads only distribution and misses the overlay's
        # rough grouped mean. Preserve its historical ev and quote unchanged.
        if backend == 'luke' and res and len(ece._SOLVE_CACHE) == 1:
            search = next(iter(ece._SOLVE_CACHE.values()))
            rough = getattr(search, 'rough_mean', None)
            if search.distribution is None and rough is not None:
                rec['rough_mean'] = int(rough)
        fo.write(json.dumps(rec, ensure_ascii=False) + '\n'); fo.flush()
