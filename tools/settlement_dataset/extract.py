"""Read settlement-screen screenshots into a compact JSON dataset.

usage: OPENBLAS_NUM_THREADS=1 xvfb-run -a python -I extract.py SCREENSHOT_ROOT OUT.json [--jobs N] [--fork REPO_ROOT]

SCREENSHOT_ROOT holds one folder per room (`new_money` = Rising Star,
`tycoon` = Tycoon); anything under another top folder gets room "unknown".
The next folder level is kept as `folder` (it is the event day for most
captures). The images themselves are never copied into the output.

For each image it:
1. trims black letterbox bars and maps the 16:9 game view to the app's
   1280x720 coordinates with `vision.normalize`;
2. reads the box value, winning bid, the winner's net and the three other
   seats' nets with the app's own reader (`Vision.inspect` /
   `Evidence.settlement`);
3. finds the 12x10 warehouse grid, marks empty cells, and scores every
   placement of every catalog item against its sprite (`gold-icons.npz`, the
   same art and matching rule as `GoldArt.identify_art`);
4. picks the exact cover of the occupied cells with the lowest sprite error
   using an integer program. If the catalog prices of that cover sum to the
   box value, the status is "complete". Otherwise the program is solved
   again with the prices forced to sum to the box value
   ("complete_price_fit", with the number of items it changed), and if that
   is impossible the unconstrained cover is kept ("unverified").

Nothing in the app imports this file.
"""
import argparse, json, os, sys, time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOMS = {'new_money': 'rising_star', 'rising_star': 'rising_star', 'tycoon': 'tycoon'}
COLS, ROWS = 12, 10
UNREAD_COST = 25.0
SEAM = 10.0
WEAK_NEIGHBOR = .70
FORK = Path(__file__).resolve().parents[2]
_state = {}


def setup(fork):
    sys.path.insert(0, str(fork))
    global cv2, np, highspy, vision, evidence
    import cv2, numpy as np, highspy
    import vision, evidence
    from gold_art import GoldArt
    _state['vision'] = vision.Vision(fork)
    _state['art'] = GoldArt(fork)


def trim_bars(raw):
    m = raw.max(2)
    # A bar can still hold overlay text or a stream overlay, so ask for a large share of lit pixels.
    lit = m > 20
    rows = np.where(lit.mean(1) > .2)[0]; cols = np.where(lit.mean(0) > .2)[0]
    return raw[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]


LABEL_BOX = (305, 402, 536, 423)  # "Winning Bidder Earnings", normalized coordinates


def label_template(path):
    """The earnings label cut from a screenshot that already reads normally."""
    x, y, r, b = LABEL_BOX
    return vision.normalize(trim_bars(cv2.imread(str(path))))[y:b, x:r].copy()


def find_viewport(raw, label):
    """Locate a cropped or zoomed 16:9 game view (a stream layout that
    letterboxes and zooms the game) from the earnings label, then confirm
    that the settlement screen reads there.
    Returns (normalized frame, viewport) or (None, None)."""
    V = _state['vision']
    H, W = raw.shape[:2]
    best = None
    for s in np.arange(1.30, 2.21, .01):
        t = cv2.resize(label, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        _, v, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(raw, t, cv2.TM_CCOEFF_NORMED))
        if best is None or v > best[0]: best = (v, s, x, y)
    v, s0, x, y = best
    if v < .6: return None, None
    pad = cv2.copyMakeBorder(raw, H, H, W, W, cv2.BORDER_CONSTANT)
    for ds in (0, -.01, .01, -.02, .02):
        s = s0 + ds
        for dy in (0, -2, 2, -4, 4):
            ox, oy = round(x - LABEL_BOX[0] * s), round(y - (LABEL_BOX[1] - 40) * s) + dy
            w, h = round(1280 * s), round(720 * s)
            im = vision.normalize(pad[H + oy:H + oy + h, W + ox:W + ox + w])
            seen = V.inspect(im) or {}
            if seen.get('stage') == '结算' and seen.get('total'):
                return im, dict(x=ox, y=oy, width=w, height=h, label_score=round(float(v), 3))
    return None, None


def grade_of(bgr):
    h, s, v = cv2.cvtColor(np.uint8([[bgr]]), cv2.COLOR_BGR2HSV)[0, 0]
    if s < 70 or v < 60: return ''
    if h < 12 or h >= 165: return 'Z'
    for q, a, b in (('S', 12, 38), ('C', 38, 90), ('B', 90, 128), ('A', 128, 165)):
        if a <= h < b: return q
    return ''


def register(im):
    """Grid origin and pitch that put the most darkness on the cell lines."""
    m = im.max(2).astype(float)
    best = None
    for d in np.arange(33.8, 35.01, .1):
        for x0 in range(582, 603):
            for y0 in range(225, 244):
                xs = [round(x0 + k * d) for k in range(COLS + 1)]
                ys = [round(y0 + k * d) for k in range(ROWS + 1)]
                v = (np.mean([m[y0:round(y0 + ROWS * d), x - 1:x + 2].min(1).mean() for x in xs])
                     + np.mean([m[y - 1:y + 2, x0:round(x0 + COLS * d)].min(0).mean() for y in ys]))
                if best is None or v < best[0]: best = (v, x0, y0, float(d))
    return best[1:]


def receipt(im):
    V = _state['vision']
    total = evidence.receipt_amount(V.reader, 255 - im[363:383, 296:394])
    r = V.evidence.settlement(im, total)
    rd = r.get('settlement_readings') or {}
    out = dict(box_value=total, winner_spend=rd.get('winner_expense'), winner_net=rd.get('winner_gain'),
               winner_seat=r.get('winner') or rd.get('winner_seat_from_badges'),
               other_seat_nets={str(s['seat']): s['displayed_amount'] for s in rd.get('loser_receipt_slots', []) if s['seat']},
               receipt_complete=bool(r.get('final_ready')))
    out['receipt_arithmetic_ok'] = None if None in (total, out['winner_spend'], out['winner_net']) else total - out['winner_spend'] == out['winner_net']
    return out


def candidates(im, x0, y0, d, occupied):
    G = _state['art']
    L = lambda k: round(x0 + k * d); T = lambda k: round(y0 + k * d)
    shapes = {}
    for cid, a in G.atlas.items():
        if cid in G.refs: shapes.setdefault((a['w'], a['h']), []).append(cid)
    found = []
    for (w, h), pool in shapes.items():
        for y in range(ROWS - h + 1):
            for x in range(COLS - w + 1):
                if not occupied[y:y + h, x:x + w].all(): continue
                card = im[T(y):T(y + h), L(x):L(x + w)]
                ch, cw = card.shape[:2]
                corners = [card[4:9, 4:9], card[4:9, -9:-4], card[-9:-4, 4:9], card[-9:-4, -9:-4]]
                tints = [grade_of(np.median(c.reshape(-1, 3), 0)) for c in corners]
                tint = next((q for q in 'CBASZ' if tints.count(q) >= 3), '')
                ranked = []
                for cid in pool:
                    if tint and G.atlas[cid]['q'] != tint: continue
                    best = (float('inf'), 0.)
                    for icon, mask, n in G.variants(cid, cw, ch):
                        ih, iw = icon.shape[:2]
                        if ih > ch or iw > cw: continue
                        s = cv2.matchTemplate(card, icon, cv2.TM_SQDIFF, mask=mask)
                        midx, midy = (cw - iw) // 2, (ch - ih) // 2
                        dx, dy = max(2, cw // 12), max(2, ch // 12)
                        ax, ay = max(0, midx - dx), max(0, midy - dy)
                        part = s[ay:midy + dy + 1, ax:midx + dx + 1]
                        mse, _, (px, py), _ = cv2.minMaxLoc(part)
                        mse = max(0, mse) / (3 * n)
                        if mse >= best[0]: continue
                        p = card[ay + py:ay + py + ih, ax + px:ax + px + iw][mask != 0].astype(float)
                        r = icon[mask != 0].astype(float)
                        p -= p.mean(0); r -= r.mean(0)
                        best = (mse, float((p * r).sum() / max(1, np.linalg.norm(p) * np.linalg.norm(r))))
                    if best[1] >= .55 and best[0] < 4000: ranked.append((best[0], best[1], cid))
                ranked.sort()
                for mse, corr, cid in ranked[:4]:
                    found.append(dict(x=x, y=y, w=w, h=h, id=cid, mse=mse, corr=corr, tint=tint))
    return found


def solve(cands, occupied, total):
    """Exact cover of occupied cells; optionally with catalog prices summing to total."""
    G = _state['art']
    def run(with_price):
        h = highspy.Highs(); h.silent()
        h.setOptionValue('time_limit', 60.0)
        xs = [h.addBinary() for _ in cands]
        cover = {}
        for v, c in zip(xs, cands):
            for yy in range(c['y'], c['y'] + c['h']):
                for xx in range(c['x'], c['x'] + c['w']): cover.setdefault((xx, yy), []).append(v)
        cells = [(x, y) for y in range(ROWS) for x in range(COLS) if occupied[y, x]]
        # An unread cell is allowed at a high cost, so a board with one
        # unmatched item still yields every other item.
        unread = {c: h.addBinary() for c in cells}
        for c in cells: h.addConstr(sum(cover.get(c, [])) + unread[c] == 1)
        if with_price:
            h.addConstr(sum(G.atlas[c['id']]['price'] * v for v, c in zip(xs, cands)) == total)
            for v in unread.values(): h.addConstr(v == 0)
        cost = lambda c: (c['mse'] / 1000 + 2 * (1 - c['corr'])) * c['w'] * c['h']
        h.minimize(sum(cost(c) * v for v, c in zip(xs, cands)) + UNREAD_COST * sum(unread.values()))
        if h.getModelStatus() != highspy.HighsModelStatus.kOptimal: return None
        return [c for v, c in zip(xs, cands) if h.val(v) > .5] + [
            dict(x=x, y=y, w=1, h=1, id=None) for (x, y), v in unread.items() if h.val(v) > .5]
    price = lambda cs: sum(G.atlas[c['id']]['price'] for c in cs if c['id'])
    free = run(False)
    if free is None: return 'no_cover', [], None
    if any(c['id'] is None for c in free): return 'partial', free, None
    if total and price(free) == total: return 'complete', free, 0
    fitted = run(True) if total else None
    if fitted is None: return 'unverified', free, None
    # The price constraint may swap look-alike items. Count how many it changed.
    key = lambda c: (c['x'], c['y'], c['w'], c['h'], c['id'])
    return 'complete_price_fit', fitted, len({key(c) for c in fitted} - {key(c) for c in free})


def boundary_gap(m, L, T, a, b):
    """Darkness dip across the shared edge of grid cells a and b (0-based),
    relative to both sides. Item cards have a dark seam; one card has none."""
    (x, y), (x2, y2) = sorted([a, b])
    if y == y2:
        bx = L(x + 1); r = slice(T(y) + 6, T(y + 1) - 6)
        side1, side2, seam = m[r, bx - 6], m[r, bx + 5], m[r, bx - 2:bx + 3].min(1)
    else:
        by = T(y + 1); c = slice(L(x) + 6, L(x + 1) - 6)
        side1, side2, seam = m[by - 6, c], m[by + 5, c], m[by - 2:by + 3, c].min(0)
    return float(np.median(np.minimum(side1, side2).astype(float) - seam))


def infer_unread(unread, residual, tint_at, gap=lambda a, b: 0.0):
    """Fill unread cells with catalog shapes whose grade matches the tile tint
    and whose prices add up to the value still missing from the box.

    Some art in the game no longer matches the catalog sprite (the mascot
    ornaments, for example), and hover tooltips can cover a tile. Their
    shape, grade tint and price are still pinned down by the receipt.
    Returns (items, ambiguous) or (None, None) when nothing fits."""
    G = _state['art']
    cells = set(unread)
    classes = {}
    for cid, a in G.atlas.items():
        classes.setdefault((a['q'], a['w'], a['h'], a['price']), []).append(cid)
    opts = []
    for (q, w, h, p), ids in classes.items():
        for (x, y) in cells:
            if all((xx, yy) in cells for xx in range(x, x + w) for yy in range(y, y + h)) and tint_at(x, y, w, h) == q:
                opts.append(dict(x=x, y=y, w=w, h=h, q=q, price=p, ids=sorted(ids)))
    def run(exclude=()):
        hs = highspy.Highs(); hs.silent(); hs.setOptionValue('time_limit', 30.0)
        xs = [hs.addBinary() for _ in opts]
        for c in cells:
            vs = [v for v, o in zip(xs, opts) if o['x'] <= c[0] < o['x'] + o['w'] and o['y'] <= c[1] < o['y'] + o['h']]
            if not vs: return None
            hs.addConstr(sum(vs) == 1)
        hs.addConstr(sum(o['price'] * v for v, o in zip(xs, opts)) == residual)
        for prev in exclude:
            hs.addConstr(sum(xs[i] for i in prev) <= len(prev) - 1)
        # Prefer fewer items (unmatched art is usually one large item) whose
        # outer edges agree with the seams in the image.
        hs.minimize(sum((1 + o['seam_cost']) * v for v, o in zip(xs, opts)))
        if hs.getModelStatus() != highspy.HighsModelStatus.kOptimal: return None
        return [i for i, v in enumerate(xs) if hs.val(v) > .5]
    if not opts: return None, None
    for o in opts:
        inside = {(xx, yy) for xx in range(o['x'], o['x'] + o['w']) for yy in range(o['y'], o['y'] + o['h'])}
        cost = 0.0
        for (xx, yy) in inside:
            for nb in ((xx + 1, yy), (xx, yy + 1), (xx - 1, yy), (xx, yy - 1)):
                # Large artwork has strong internal edges, so only a missing
                # seam between two cards counts against a shape.
                if nb in cells and nb not in inside:
                    cost += .5 * (gap((xx, yy), nb) <= SEAM)     # no seam between two cards
        o['seam_cost'] = cost
    first = run()
    if first is None: return None, None
    sig = lambda sel: sorted((opts[i]['q'], opts[i]['w'] * opts[i]['h'], opts[i]['price']) for i in sel)
    second = run([first])
    ambiguous = second is not None and sig(second) != sig(first)
    return [opts[i] for i in first], ambiguous


def process(path, root, label=None):
    try:
        return _process(path, root, label)
    except Exception as e:  # keep the other boards when one fails
        return dict(file=str(Path(path).relative_to(root)), status='error', error=f'{type(e).__name__}: {e}'[:300])


def _process(path, root, label=None):
    t0 = time.perf_counter()
    rel = Path(path).relative_to(root)
    top = rel.parts[0].lower() if len(rel.parts) > 1 else ''
    rec = dict(file=str(rel), room=ROOMS.get(top, 'unknown'), folder=rel.parts[1] if len(rel.parts) > 2 else None)
    raw = cv2.imread(str(path))
    if raw is None: return dict(rec, status='unreadable')
    rec['source_size'] = [raw.shape[1], raw.shape[0]]
    trimmed = trim_bars(raw)
    if trimmed.shape != raw.shape: rec['letterbox_trimmed_to'] = [trimmed.shape[1], trimmed.shape[0]]
    im = vision.normalize(trimmed)
    seen = _state['vision'].inspect(im) or {}
    if seen.get('stage') != '结算':
        if label is None: return dict(rec, status='not_settlement_screen')
        im, view = find_viewport(raw, label)
        if im is None: return dict(rec, status='not_settlement_screen')
        rec['game_viewport'] = view
    rec.update(receipt(im))
    x0, y0, d = register(im)
    m = im.max(2)
    L = lambda k: round(x0 + k * d); T = lambda k: round(y0 + k * d)
    occupied = np.array([[np.percentile(m[T(y) + 6:T(y + 1) - 6, L(x) + 6:L(x + 1) - 6], 90) >= 40
                          for x in range(COLS)] for y in range(ROWS)])
    rec['grid'] = dict(x0=x0, y0=y0, pitch=round(d, 2))
    rec['occupied_cells'] = int(occupied.sum())
    cands = candidates(im, x0, y0, d, occupied)
    status, picked, changed = solve(cands, occupied, rec['box_value'])
    rec['items_changed_by_price_fit'] = changed
    G = _state['art']
    items = []
    rec['unread_cells'] = [[c['x'] + 1, c['y'] + 1] for c in picked if c['id'] is None]
    for c in sorted((c for c in picked if c['id']), key=lambda c: (c['y'], c['x'])):
        a = G.atlas[c['id']]
        items.append(dict(x=c['x'] + 1, y=c['y'] + 1, w=c['w'], h=c['h'], id=c['id'], q=a['q'], cat=a['cat'],
                          name=a['name'], price=a['price'], match_corr=round(c['corr'], 3), match_mse=round(c['mse'])))
    rec['inferred_ambiguous'] = None
    if status == 'partial' and rec['box_value']:
        def tint_at(x, y, w, h):
            card = im[T(y):T(y + h), L(x):L(x + w)]
            corners = [card[4:9, 4:9], card[4:9, -9:-4], card[-9:-4, 4:9], card[-9:-4, -9:-4]]
            tints = [grade_of(np.median(c.reshape(-1, 3), 0)) for c in corners]
            return next((q for q in 'CBASZ' if tints.count(q) >= 3), '')
        # A weak sprite match next to unread cells is often a slice of the
        # same unmatched artwork. Hand it back to the receipt-based fill.
        unread = {tuple(c) for c in rec['unread_cells']}
        def touches(i):
            return any((x + dx, y + dy) in unread for x in range(i['x'], i['x'] + i['w'])
                       for y in range(i['y'], i['y'] + i['h']) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
        weak = [i for i in items if i['match_corr'] < WEAK_NEIGHBOR and touches(i)]
        for i in weak:
            items.remove(i)
            unread |= {(x, y) for x in range(i['x'], i['x'] + i['w']) for y in range(i['y'], i['y'] + i['h'])}
        rec['unread_cells'] = sorted([list(c) for c in unread], key=lambda c: (c[1], c[0]))
        rec['released_weak_matches'] = len(weak)
        residual = rec['box_value'] - sum(i['price'] for i in items)
        guess, ambiguous = infer_unread([tuple(c) for c in ((x - 1, y - 1) for x, y in rec['unread_cells'])], residual, tint_at,
                                        lambda a, b: boundary_gap(m, L, T, a, b))
        if guess is not None:
            for o in guess:
                one = len(o['ids']) == 1
                items.append(dict(x=o['x'] + 1, y=o['y'] + 1, w=o['w'], h=o['h'], id=o['ids'][0] if one else None,
                                  q=o['q'], cat=G.atlas[o['ids'][0]]['cat'] if one else None,
                                  name=G.atlas[o['ids'][0]]['name'] if one else None, price=o['price'],
                                  inferred_from_receipt=True, candidate_ids=None if one else o['ids'],
                                  seam_mismatches=o['seam_cost']))
            items.sort(key=lambda i: (i['y'], i['x']))
            status = 'complete_inferred'
            rec['inferred_ambiguous'] = ambiguous
    rec['items'] = items
    rec['items_price_sum'] = sum(i['price'] for i in items)
    rec['status'] = status
    rec['weak_matches'] = sum(i.get('match_corr', 1) < .8 for i in items)
    rec['grades'] = {q: sum(i['q'] == q for i in items) for q in 'CBASZ'}
    rec['secs'] = round(time.perf_counter() - t0, 1)
    return rec


def write_json(rows, out):
    """One board per line, so the file diffs and greps well."""
    body = ',\n'.join(json.dumps(r, ensure_ascii=False, separators=(',', ':')) for r in rows)
    out.write_text('{"source":"settlement screenshots","images":%d,"boards":[\n%s\n]}\n' % (len(rows), body))


def write_csv(rows, stem):
    """Flat copies for tools that do not read nested JSON: STEM_boards.csv and STEM_items.csv."""
    import csv
    bcols = ['file', 'room', 'folder', 'status', 'box_value', 'winner_spend', 'winner_net', 'winner_seat',
             'other_seat_nets', 'receipt_arithmetic_ok', 'occupied_cells', 'items_price_sum', 'inferred_ambiguous',
             'weak_matches', 'unread_cells'] + [f'n_{q}' for q in 'CBASZ']
    with open(f'{stem}_boards.csv', 'w', newline='') as f:
        w = csv.writer(f); w.writerow(bcols)
        for r in rows:
            g = r.get('grades') or {}
            w.writerow([json.dumps(r.get(c), ensure_ascii=False) if isinstance(r.get(c), (dict, list)) else r.get(c)
                        for c in bcols[:-5]] + [g.get(q) for q in 'CBASZ'])
    icols = ['file', 'room', 'x', 'y', 'w', 'h', 'id', 'q', 'cat', 'name', 'price', 'match_corr', 'match_mse',
             'inferred_from_receipt', 'candidate_ids', 'seam_mismatches']
    with open(f'{stem}_items.csv', 'w', newline='') as f:
        w = csv.writer(f); w.writerow(icols)
        for r in rows:
            for i in r.get('items') or []:
                w.writerow([r['file'], r.get('room')] + [json.dumps(i.get(c)) if isinstance(i.get(c), list) else i.get(c)
                                                          for c in icols[2:]])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('root'); ap.add_argument('out')
    ap.add_argument('--jobs', type=int, default=os.cpu_count())
    ap.add_argument('--fork', default=str(FORK))
    a = ap.parse_args()
    root = Path(a.root).resolve()
    files = sorted(p for p in root.rglob('*') if p.suffix.lower() in ('.png', '.jpg', '.jpeg'))
    with ProcessPoolExecutor(a.jobs, initializer=setup, initargs=(Path(a.fork),)) as ex:
        rows = list(ex.map(process, files, [root] * len(files)))
        retry = [i for i, r in enumerate(rows) if r['status'] == 'not_settlement_screen']
        good = next((files[i] for i, r in enumerate(rows) if r['status'] != 'not_settlement_screen'
                     and 'letterbox_trimmed_to' not in r), None)
        if retry and good is not None:
            label = ex.submit(label_template, good).result()  # in a worker: onnxruntime must not load before fork
            for i, r in zip(retry, ex.map(process, [files[i] for i in retry], [root] * len(retry), [label] * len(retry))):
                rows[i] = r
    for r in rows: print(r['file'], r.get('room'), r.get('status'), r.get('box_value'), r.get('items_price_sum'), r.get('unread_cells'), r.get('secs'), file=sys.stderr)
    write_csv(rows, Path(a.out).with_suffix(''))
    for r in rows: r.pop('secs', None)  # keep the committed dataset deterministic
    write_json(rows, Path(a.out))


if __name__ == '__main__':
    main()
