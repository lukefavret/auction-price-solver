"""Offline regression on the pinned real auctions. See docs/improvement-plan/BENCHMARK.md."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import statistics
import sys
from time import perf_counter
from types import SimpleNamespace

import numpy as np

import calculator_live as live
import calculator_model as model
import calculator_space as space
from gameplay_log import verified_value
from interval_calibration import FINAL_MARGINS, calibrated_band, fit_margins


LOG_DIGEST = '4841e75f8b2e2fad79fffab21e93e3494cfb93d1228242dae4a2e2b42addec3f'
ADAPTER_DIGEST = 'f8677a926a24ba69417045be7df577d1d16bc205d2a7117316d46dc778f97bda'
REGRESSION = Path(__file__).parent/'docs/improvement-plan/regression.json'


def digest(files):
    result = sha256()
    for file in files:
        result.update(file.read_bytes().replace(b'\r\n', b'\n'))
    return result.hexdigest()


def load_adapter(root):
    # Only use the pinned log reader's input conversion. All scoring uses this fork.
    sources = sorted([*root.glob('auction_advisor/**/*.py'), root/'assets/catalog/items.csv'])
    if digest(sources) != ADAPTER_DIGEST:
        raise ValueError('Expected unmodified input adapter and catalog at e2a8569')
    sys.path.append(str(root.resolve()))
    from auction_advisor import exact_calc_engine as adapter
    if not Path(adapter.__file__).resolve().is_relative_to(root.resolve()):
        raise ValueError('Input adapter was loaded from a different checkout')
    adapter.cm, adapter.cs = model, space
    with (root / 'assets/catalog/items.csv').open(encoding='utf-8-sig') as f:
        catalog = list(csv.DictReader(f))
    return adapter, SimpleNamespace(all_items=catalog)


def real_state(log, adapter, engine):
    pre = log['pre_auction']
    agent = log['agent_mode']
    turn = pre['round']
    marks, stats, _, rows, tail, count, dark = adapter._build_marks_and_stats(
        engine, pre, log['text_clues'], agent, turn)
    lo, hi = pre['est_low'], pre['est_high']
    ref = (lo, hi) if lo and hi and hi >= lo > 0 else None
    entry = {'mid': 50000, 'vip': 100000}[log['tier']]
    role = adapter.AGENT_TO_CALC_ROLE.get(agent, '')

    def build(marks):
        return adapter._build_reconciled_state(stats, marks, rows, ref, entry, tail, turn, role, count, dark)

    state, reconciled = build(marks)
    if any(m.get('dashed') for m in marks):
        refined, positions = space.partial_candidates(
            marks, rows, role, turn, stats, model.bank(model.sample_key(state))['item_weight'])
        if positions:
            state, reconciled = build(refined)
    return state, reconciled


def forecast(state, path):
    caption, interval, limits = model.valuation(state, preview=True)
    if not limits:
        raise ValueError(caption)
    if caption == '线索已确定':
        return dict(method='exact', estimate=limits[0], low=limits[0], high=limits[1])
    pairs = model.grid_totals(state)
    info = dict(minimum=limits[0], maximum=limits[1])
    if pairs:
        values, weights = model.grid_candidate_weights(state, pairs)
        method = 'grid'
    elif path == 'bank':
        samples = model.comparable_price_samples(state)
        if samples is None:
            raise ValueError('no bank support')
        values, weights, _ = samples
        method = 'bank'
    else:
        job = live.BoardSearch(limits, float('inf'))
        try:
            live.solve_board(state, job)
        except live.BoardInfeasible:
            raise ValueError('infeasible layout') from None
        result = job.result
        info.update(ess=result.layout_ess, draws=result.draws, attempts=result.attempts,
                    stop=result.stop, layouts=result.layouts)
        info.update(warning=result.warning, rejected=json.dumps(dict(result.rejected)),
                    temper=result.temper)
        if result.rough_mean is not None:
            return dict(info, method='grouped', estimate=result.rough_mean, low=limits[0], high=limits[1])
        if result.distribution:
            method = 'sample'
            return dict(info, method=method, estimate=result.distribution.mean, low=result.band[0], high=result.band[1])
        point = model.quick_board_value(state)
        if point is None:
            raise ValueError('no estimate')
        return dict(info, method='quick', estimate=point, low=interval[0], high=interval[1])
    low, high = model.weighted_quantiles(values, weights, [.1, .9])
    return dict(info, method=method, estimate=round(float(values @ weights)), low=round(low), high=round(high))


def split(key):
    return 'calibration' if sha256(key.encode()).digest()[0] < 128 else 'evaluation'


def scores(rows):
    valid = [r for r in rows if r.get('estimate') is not None]
    errors = [100 * (r['estimate'] / r['truth'] - 1) for r in valid]
    bands = [r for r in valid if r.get('high') is not None and r.get('low') is not None]
    mean = statistics.mean
    return dict(n=len(rows), intervals=len(bands), mape=mean(map(abs, errors)) if errors else None,
                median=statistics.median(map(abs, errors)) if errors else None,
                bias=mean(errors) if errors else None,
                coverage=100*mean(r['low'] <= r['truth'] <= r['high'] for r in bands) if bands else None,
                width=mean(r['high']-r['low'] for r in bands) if bands else None,
                seconds=mean(r['seconds'] for r in rows), failure=100*(len(rows)-len(bands))/len(rows),
                collapsed=sum(r['low']==r['high'] and r['method']!='exact' for r in bands),
                fallback=sum(r.get('method') in ('quick','grouped') for r in rows))


def calibrated_rows(rows, margins):
    for row in rows:
        if 'estimate' not in row:
            yield row
            continue
        start = perf_counter()
        low, high = calibrated_band(row['method'], row['estimate'], (row['low'],row['high']),
                                    (row.get('minimum'),row.get('maximum')), margins)
        yield dict(row, raw_low=row['low'], raw_high=row['high'], low=low, high=high,
                   seconds=row['seconds'] + (perf_counter()-start))


def fingerprint(rows):
    """Hash outputs in input order, excluding hardware-dependent timing."""
    fields = ('key','path','split','method','estimate','raw_low','raw_high','low','high','error')
    table = [[str(r.get(field, '')) for field in fields] for r in rows]
    return sha256(json.dumps(table, ensure_ascii=False).encode()).hexdigest()


def report(rows, out, check=False, *, experimental_calibration=False):
    # Offline experiment only. Production forecasts and bid inputs stay raw.
    margins = fit_margins(rows) if experimental_calibration else {}
    if experimental_calibration:
        print('Experimental fitted margins', margins)
    calibrated = list(calibrated_rows(rows, margins))
    for row in calibrated:
        if row.get('ref_low') and 'estimate' in row:
            for field in ('estimate','truth'):
                row[field+'_below_low'] = row[field] < row['ref_low']
                row[field+'_above_high'] = row[field] > row['ref_high']
        if 'estimate' in row:
            row['error_pct'] = 100*(row['estimate']/row['truth']-1)
            row['abs_error_pct'] = abs(row['error_pct'])
            if row['high'] is not None:
                row['width'] = row['high']-row['low']
                row['covered'] = row['low'] <= row['truth'] <= row['high']
    with out.open('w', newline='', encoding='utf8') as f:
        writer = csv.DictWriter(f, fieldnames=sorted(set().union(*calibrated)))
        writer.writeheader()
        writer.writerows(calibrated)
    for path in sorted({r['path'] for r in rows}):
        for label, subset in (('raw all', rows), ('raw evaluation', rows),
                              ('calibrated evaluation', calibrated)):
            if label == 'calibrated evaluation' and not experimental_calibration:
                continue
            group = [r for r in subset if r['path']==path and
                     (label=='raw all' or r['split']=='evaluation')]
            if group:
                print(path, label, json.dumps(scores(group)))
    if check:
        expected = json.loads(REGRESSION.read_text(encoding='utf8'))
        field = 'predictions_sha256' if experimental_calibration else 'raw_predictions_sha256'
        if (experimental_calibration and margins != FINAL_MARGINS) or fingerprint(calibrated) != expected[field]:
            raise SystemExit('Predictions changed. Review the CSV and held-out metrics before updating regression.json.')


def synthetic_state(log, variant):
    """Reconstruct partial observations without revealing item IDs or prices."""
    items = log['settled_board']['items']
    seed = int.from_bytes(sha256(log['match_id'].encode()).digest()[:8], 'big')
    order = np.random.default_rng(seed).permutation(len(items))
    visible = round(len(items)*(.3 if variant=='sparse' else .6))
    marks = [dict(x=i['c']+1, y=i['r']+1, w=i['w'], h=i['h'], q=i['rarity'], cat=i['category'])
             for i in (items[j] for j in order[:visible])]
    def stat(grade, kind):
        value = sum({'件数':1, '占格':i['cells'], '总价':i['exact_value']}[kind]
                    for i in items if i['rarity']==grade)
        return dict(scope=grade, kind=kind, value=value)
    facts = ([stat('C','件数'),stat('B','占格')] if variant=='sparse' else
             [stat('B','件数'),stat('A','占格'),stat('S','总价')])
    return model.state_for(facts, marks, 10, entry=50000, turn=4), False


def replay_auctions(log_path, out):
    """Score logged English streams, stopping before any settlement frame."""
    from session_replay import load_stream, replay
    rows = []
    with log_path.open(encoding='utf8') as stream:
        for line in stream:
            record = json.loads(line)
            value = verified_value(record)
            if not value or record.get('status') != 'settled':
                continue
            key = record['auction_id']
            row = dict(path='replay', key=key, truth=value, split='evaluation')
            start = perf_counter()
            try:
                result = replay(load_stream(log_path, record), before_settlement=True)
                if not result['final_forecast']:
                    raise ValueError('no final forecast')
                (low, high), point = result['final_forecast']
                row.update(estimate=point, low=low, high=high, method=result['final_method'])
            except Exception as exc:
                row['error'] = repr(exc)
            row['seconds'] = perf_counter()-start
            rows.append(row)
    if not rows:
        raise ValueError('No settled auctions with verified item sums')
    report(rows, out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path, help='Pinned checkout or local auctions.jsonl')
    parser.add_argument('--check', action='store_true', help='Check pinned real predictions and calibration')
    parser.add_argument('--experimental-calibration', action='store_true',
                        help='Fit and evaluate interval corrections offline on split benchmark data')
    parser.add_argument('out', type=Path)
    parser.add_argument('--variant', choices=('real', 'sparse', 'rich'), default='real')
    args = parser.parse_args()
    if args.check and (args.variant!='real' or args.root.is_file()):
        parser.error('--check requires the pinned real dataset')
    if args.root.is_file():
        if args.experimental_calibration:
            parser.error('Native replays have no calibration split')
        return replay_auctions(args.root, args.out)
    files = sorted((args.root/'backtest_data/Wuwang777').glob('*/*_log.json'))
    if len(files) != 79 or digest(files) != LOG_DIGEST:
        parser.error('Expected the 79 logs at Wuwang777/zzz-auction e2a8569')
    adapter = load_adapter(args.root) if args.variant=='real' else None
    rows = []
    for file in files:
        log = json.loads(file.read_text(encoding='utf8'))
        truth = verified_value(log)
        if not truth or (not adapter and log['tier']!='mid'):
            continue
        key = log['match_id']
        start = perf_counter()
        try:
            state, reconciled = (real_state(log, *adapter) if adapter else
                                 synthetic_state(log, args.variant))
        except Exception as exc:
            state = None
            error = repr(exc)
        setup = perf_counter()-start
        for path in ('live', 'bank'):
            row = dict(key=key, path=path, split=split(key), truth=truth)
            start = perf_counter()
            try:
                if not state:
                    raise ValueError(error)
                row.update(reconciled=reconciled, entry=state.entry, turn=state.turn,
                           visible=state.space.used/(12*state.rows) if state.space else 0, ref_low=state.reference and state.reference[0],
                           ref_high=state.reference and state.reference[1])
                row.update(forecast(state, path))
            except Exception as exc:
                row.update(error=repr(exc))
            row['seconds'] = perf_counter()-start+setup
            rows.append(row)
            print(key, path, row.get('method'), round(row['seconds'], 2), row.get('error',''), flush=True)
    expected = 69 if adapter else 68
    if len(rows) != expected*2 or len({r['key'] for r in rows}) != expected:
        raise ValueError(f'Expected {expected} unique verified labels')
    report(rows, args.out, args.check, experimental_calibration=args.experimental_calibration)


if __name__ == '__main__':
    main()
