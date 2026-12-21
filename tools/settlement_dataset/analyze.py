"""Compare the settlement dataset with the app's room priors, and test the
loser-payout rule (audit F9) against the receipts.

usage: python -I analyze.py DATASET.json [--wuwang ZZZ_AUCTION_ROOT] > report.md

Reads only the JSON written by extract.py and the app's own prior files.
--wuwang adds Wuwang777's 68 settled Tycoon logs (fetch_inputs.sh) as a
second Tycoon sample.
"""
import argparse, glob, json, os, statistics as st, sys
from pathlib import Path

FORK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(FORK))
import numpy as np
from calculator_rooms import ROOMS, USUAL_TOP
from room_priors import VALUE_BANDS

ENTRY = {'rising_star': 50000, 'tycoon': 100000}
ROOM_NAME = {'rising_star': 'Rising Star (New Money, 50k)', 'tycoon': 'Tycoon (100k)'}
GRADES = 'CBASZ'


def q(v, p): return float(np.quantile(v, p))
def m(v): return f'{v / 1e6:.2f}M'


def bank(entry):
    z = np.load(FORK / f'calculator-{entry}.npz')
    w = z['case_weight'].astype(float) if 'case_weight' in z.files else np.ones(len(z['全部/总价']))
    out = {'value': z['全部/总价'].astype(float), 'cells': z['全部/占格'].astype(float), 'items': z['全部/件数'].astype(float), 'w': w}
    for g in GRADES: out[g] = z[f'{g}/件数'].astype(float)
    return out


def wmean(v, w): return float((v * w).sum() / w.sum())


def wuwang_boards(root):
    rows = []
    for f in glob.glob(os.path.join(root, 'backtest_data', '**', '*_log.json'), recursive=True):
        d = json.load(open(f)); sb = d.get('settled_board') or {}
        if sb.get('status') != 'complete': continue
        c = {g: sum(it['rarity'] == g for it in sb['items']) for g in GRADES}
        rows.append(dict(value=sb['box_value'], cells=sb['occupied_cells'], items=len(sb['items']), **c))
    return rows


def summarize(label, rows, b, entry):
    vals = np.array([r['value'] for r in rows], float)
    lo, hi = VALUE_BANDS[entry]
    bw = b['w']
    pit = [float((bw * (b['value'] <= v)).sum() / bw.sum()) for v in vals]
    s_lo, s_hi = ROOMS[entry][1]; z_lo, z_hi = ROOMS[entry][2]
    out = [f'| {label} | {len(rows)} | {m(np.median(vals))} | {m(vals.min())}–{m(vals.max())} | '
           f'{sum(lo <= v <= hi for v in vals)}/{len(rows)} | {sum(v > USUAL_TOP[entry] for v in vals)}/{len(rows)} | '
           f'{st.mean(pit):.2f} | {st.mean(r["cells"] for r in rows):.0f} | {st.mean(r["items"] for r in rows):.1f} | '
           + ' | '.join(f'{st.mean(r[g] for r in rows):.1f}' for g in GRADES)
           + f' | {sum(r["Z"] >= 1 for r in rows)}/{len(rows)} | {sum(not (s_lo <= r["S"] <= s_hi) or not (z_lo <= r["Z"] <= z_hi) for r in rows)}/{len(rows)} |']
    return out


def bank_row(label, b, entry):
    w = b['w']
    v = b['value']
    order = np.argsort(v); cw = np.cumsum(w[order]) / w.sum()
    med = v[order][np.searchsorted(cw, .5)]; p10 = v[order][np.searchsorted(cw, .1)]; p90 = v[order][np.searchsorted(cw, .9)]
    lo, hi = VALUE_BANDS[entry]
    inband = wmean(((v >= lo) & (v <= hi)).astype(float), w)
    top = wmean((v > USUAL_TOP[entry]).astype(float), w)
    return (f'| {label} | bank | {m(med)} | p10–p90 {m(p10)}–{m(p90)} | {inband:.0%} | {top:.0%} | 0.50 | '
            f'{wmean(b["cells"], w):.0f} | {wmean(b["items"], w):.1f} | '
            + ' | '.join(f'{wmean(b[g], w):.1f}' for g in GRADES)
            + f' | {wmean((b["Z"] >= 1).astype(float), w):.0%} | – |')


def f9(boards):
    lines = ['| Board | Room | Overpay (bid − box) | 25% share | Loser nets | Implied own spend (share − net) |', '|---|---|---|---|---|---|']
    checks = []
    for b in boards:
        if not b.get('receipt_complete'): continue
        over = b['winner_spend'] - b['box_value']
        share = over // 4 if over > 0 else 0
        nets = [v for v in b['other_seat_nets'].values() if v is not None]
        implied = [share - n for n in nets]
        fee = ENTRY.get(b['room'], 0)
        # A loser who gets the share has spent (share − net) >= the entry fee.
        # A loser at exactly −spend got no share; that only fits when the
        # implied spend with a share would be implausible, so list both.
        got = [n > -fee and share > 0 for n in nets]
        checks.append(dict(file=b['file'], over=over, share=share, nets=nets, implied=implied, got=got, fee=fee))
        if over > 0:
            lines.append(f'| {Path(b["file"]).stem[-6:]} | {b["room"]} | {over:,} | {share:,} | '
                         + ', '.join(f'{n:+,}' for n in nets) + ' | ' + ', '.join(f'{i:,}' for i in implied) + ' |')
    return lines, checks


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('dataset'); ap.add_argument('--wuwang')
    a = ap.parse_args()
    boards = json.load(open(a.dataset))['boards']
    full = [b for b in boards if str(b.get('status', '')).startswith('complete')]
    print('## Status by room\n')
    print('| Room | Images | complete (art only) | complete_inferred | partial | other |')
    print('|---|---|---|---|---|---|')
    for room in ('rising_star', 'tycoon'):
        rs = [b for b in boards if b.get('room') == room]
        c = lambda s: sum(b.get('status') == s for b in rs)
        print(f'| {ROOM_NAME[room]} | {len(rs)} | {c("complete")} | {c("complete_inferred")} | {c("partial")} | '
              f'{len(rs) - c("complete") - c("complete_inferred") - c("partial")} |')
    print('\n## Boards against the room priors\n')
    print('Box value is read from the receipt, so it is exact for every board with a read receipt. '
          'Cells, item counts and grade counts use boards whose items sum to the box value. '
          '"PIT" is the mean share of the prior bank below the real value: 0.50 means the bank is centred on reality, '
          'higher means real boxes are worth more than the bank expects. "Clamp misses" counts boards whose S or Z count '
          'falls outside `calculator_rooms.ROOMS`.\n')
    print('| Room | n | Median value | Range | In `VALUE_BANDS` | Above `USUAL_TOP` | PIT | Cells | Items | C | B | A | S | Z | Has Z | Clamp misses |')
    print('|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|')
    for room in ('rising_star', 'tycoon'):
        entry = ENTRY[room]; b = bank(entry)
        rows = []
        for x in full:
            if x['room'] != room: continue
            rows.append(dict(value=x['box_value'], cells=x['occupied_cells'], items=len(x['items']),
                             **{g: sum(i['q'] == g for i in x['items']) for g in GRADES}))
        print('\n'.join(summarize(ROOM_NAME[room] + ', screenshots', rows, b, entry)))
        art = [r for r, x in zip(rows, [x for x in full if x['room'] == room]) if x['status'] == 'complete']
        if art: print('\n'.join(summarize(ROOM_NAME[room] + ', art-only boards', art, b, entry)))
        if room == 'tycoon' and a.wuwang:
            print('\n'.join(summarize('Tycoon, Wuwang777 logs', wuwang_boards(a.wuwang), b, entry)))
        print(bank_row(ROOM_NAME[room], b, entry))
    # Rising Star boards with only the receipt (partial item read) still give a value.
    extra = [b for b in boards if b.get('room') == 'rising_star' and b.get('box_value') and b not in full]
    if extra:
        print(f'\nRising Star boards with a value but an incomplete item read: '
              + ', '.join(f'{Path(b["file"]).stem[-6:]} ({m(b["box_value"])})' for b in extra))
    print('\n## Loser payout (audit F9)\n')
    lines, checks = f9(boards)
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
