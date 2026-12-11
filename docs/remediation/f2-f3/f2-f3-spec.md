# F2 / F3 implementation specification: revealed maxima and random-selection likelihoods

Branch audited: `english-ocr` @ `7ff1ae8`. Companion to `audits/2026-12-11-english-ocr-audit.md` (findings F2, F3).
Status: research only. Every code change below exists solely as `f2-f3-prototype.diff`; production code on this branch is identical to `7ff1ae8`. All numbers marked *measured* come from running the patched tree (reproduction: `README.md`). Mechanics assumptions: `ASSUMPTIONS.md`. A defect found during this work, outside F2/F3, is written up separately as `F15-layout-weight-defect.md`.

Deliverables in this folder:

| File | Purpose |
|---|---|
| `f2-f3-spec.md` | This specification |
| `f2-f3-prototype.diff` | Unified diff of the prototype against `7ff1ae8` (calculator_trials / calculator_model / calculator_groups only) |
| `f2_f3_synthetic_tests.py` | Unit and analytic tests. All pass on the prototype; they fail on `7ff1ae8` because `selection_weights` does not exist yet |
| `e2e*.py` | End-to-end harnesses used for the measured live-path numbers in §6 |
| `README.md` | Reproduction instructions and expected outputs |
| `ASSUMPTIONS.md` | Unverified game mechanics and implementation assumptions |
| `F15-layout-weight-defect.md` | Proposed finding F15 (separate from F2/F3) |

---

## 0. Summary for the implementing agent

Two defects, one mechanism:

* **F3 (wrong likelihood).** Clues 8401/8106/8402 report a field of *one item drawn at random* from the board's top class S (highest grade, or largest footprint). The code scores every simulated board with the **indicator** "at least one member of S matches". The correct likelihood is the **fraction** `|{i ∈ S : field_i matches}| / |S|`. The indicator favours boards with more top-class items, so totals are biased upward.
* **F2 (missing constraint).** Cards 14001/14002, 15001–15008 and 16001–16008 reveal *one item drawn at random from S*. The tracker extracts nothing from the "it was a maximum" part. Every other item on the board is ≤ the revealed item in the selected field. For 16xxx (highest value) that is a hard **price cap** on every hidden item, and it is completely ignored today (`grep 最高价值` hits only UI/advice text). Ties also carry a 1/|S| likelihood that is ignored for 14002/15xxx.

The fix has the same shape everywhere:

1. Two new fact kinds, with semantics in §2.
2. A single likelihood function `selection_weights(picks, facts)`, which every sampler multiplies into its importance mass.
3. An exact cap `selection_caps(facts)`. It is applied by truncating slot pools with the proper importance factor (`truncate_slots`), as an LP constraint, as a bank filter, and as a pool filter in the prior-free fallback.
4. A tracker hook that marks which tile a random-selection card revealed (`selected_by`). `state_for` turns that into facts.

The only behavioural change for boards with **no** random-selection evidence is none. *Measured:* the outputs of the prototype and the original are identical for such states (§6.6).

---

## 1. Live estimation paths (traced)

| # | Path | Entry | Where clue facts are scored today | F2 status | F3 status |
|---|---|---|---|---|---|
| P1 | Round-1 ABC on the synthetic bank | `comparable_price_samples` → `situation` (`calculator_model.py:794`) + `peak_evidence` (`:605`) | `peak_evidence` uses the **correct ratio** for 8401/8106 on `peak_items`. Other facts use kernel distance | Cap not used. Bank column `16001[:,1]` (lot max price) exists but is unused | Correct for 8401/8106. 8402 is a plain numeric column (approximate) |
| P2 | Located (all items visible) | `located_price_samples` (`:1052`) | `compatible_trials` + gate `price_measures` | Not used | The gate returns None for any witness kind, so the path is disabled and falls through |
| P3 | Live board sampler (round ≥2, UI) | `calculator_live.sample_board` → `partial_trials(..., conditional=True, board_only=True)` (`calculator_trials.py:644`) | Peak branch proposes "≥1 witness" (first-witness decomposition, `layout_mass*=sum(odds)`), then `compatible_trials` (indicator) | Not used | **Indicator** |
| P4 | Counted exact enumeration (turn ≥2, ≤2 missing) | `simulate_board` → `counted_price_trials` (`calculator_trials.py:593`) | `compatible_trials` | Not used | **Indicator** |
| P5 | MIP fallback | `sample_board` → `grouped_price_draws` (`calculator_groups.py:17`) | Selector rows force ≥1 witness (indicator) | Not used | **Indicator** |
| P6 | Simulator (non-live) | `simulate_board` → `partial_trials` | Same as P3 | Not used | **Indicator** |
| P7 | LP outer bounds (limits, feasibility, `possible_at`) | `bounds` (`calculator_model.py:225`) | PEAK_MEASURES: ≥1 matching top-grade item. 8402: ≥1 item with the price | Not used | A relaxation; valid as written |
| P8 | Category draws | `category_draws` (`:688`) | Eligibility mask | Not used | n/a |

Two consequences matter for the design:

* **Unknown fact kinds are not neutral.** `compatible_trials` ends `else: return np.zeros_like(valid)` and `grouped_price_draws` ends `else: return None`. Any new kind must be handled explicitly in both, or it silently kills P2–P6. `vision.parse_stat` can already emit `全部/占格最多单件占格`, which has no catalog clue; today that kind zeroes every trial. The prototype handles it.
* **The tiles in `state.tiles` are sorted** (`tuple(sorted(tile_key(m) ...))`), and `space.anchors` and the `pools` of every sampler follow that order. `possible_at` re-sorts after forcing a category. Any fact that names a tile by index must therefore be derived inside `state_for` and remapped in `possible_at`.

---

## 2. Mathematical model

Notation: a simulated board is the multiset of item ids `b = (b_1..b_n)`, with the visible tiles first, in sorted-tile order. A selector `σ ∈ {grade, price, area}` defines `S_σ(b) = {i : σ(b_i) = max_j σ(b_j)}`.

**Mechanics assumption (M3/M6, unverified):** the game picks one member of `S_σ(b)` uniformly at random.

### 2.1 Witness clue (8401 / 8106 / 8402, and the vision-only 占格最多单件占格)

Observation: field `φ` of the selected item lies in `[lo,hi]`.

```
L(b) = |{i ∈ S_σ(b) : lo ≤ φ(b_i) ≤ hi}| / |S_σ(b)|
```

The code uses `1[numerator > 0]`, which equals `L` only when `|S| = 1`. The ratio is never larger than the indicator, and the gap grows with the number of non-matching top items. Under the indicator, boards with many top-class items are over-weighted.

### 2.2 Identified random reveal (14002, 16001, 15003, and the partial variants)

Observation: the selected item is tile `r` (the board change identifies it), and its displayed attributes restrict `b_r` to `C_r = tile_indices(tile_r)`.

```
L(b) = 1[r ∈ S_σ(b)] / |S_σ(b)|          (support: b_r ∈ C_r, already enforced by the pools)
```

This single expression contains **both** F2 effects:

* **Cap / dominance:** `1[r ∈ S]` forces `σ(b_j) ≤ σ(b_r)` for every j. For σ = price that means *no hidden item is worth more than the revealed one*.
* **Tie weight:** `1/|S|`. Each additional item tied at the maximum halves, then thirds, … the chance that *this* tile was the one selected.

**Partial reveals** (16002–16008 show only an outline, grade or category; 15001/15002/…; 14001 shows an outline) are handled exactly by the same expression. `b_r` is drawn from its candidate set `C_r` like any other tile, and the likelihood is evaluated on the drawn identity. No special case is needed.

### 2.3 Slot-free cap (for the LP, the bank and pruning)

From 2.2 with σ = price: `max_j PRICE(b_j) = PRICE(b_r) ∈ [min_{C_r} PRICE, max_{C_r} PRICE]`. This gives the fact `('全部/单件最高价', lo, hi)`, which has no slot index. It is:

* exact as a filter: every item satisfies `PRICE ≤ hi`;
* necessary, not sufficient: the per-board relation `≤ PRICE(b_r)` and the tie weight still come from 2.2.

The area analogue `('全部/单件最高占格', lo, hi)` is emitted for σ = area. Grade needs no new fact, because the existing `全部/最高品质` already serves it.

### 2.4 Exact pool truncation (importance-sampling algebra)

The samplers draw a layout with prior mass `∝ Π_g W(g)`, where `W(g)` is the catalog weight of the slot group. They then draw identities `∝ weights` inside each group. Conditioning on the cap `A = {PRICE ≤ hi}` can be done in one of two ways:

* **Rejection:** draw from the unrestricted groups and drop boards with any item outside A. This is exact but wasteful.
* **Truncation:** replace each group g by `g ∩ A`, and multiply the layout mass by `r_g = W(g∩A)/W(g)`, the probability that the group's draw lands in A. This is exact and draws no wasted samples.

`Π_g r_g` is exactly P(all identities ∈ A | layout), so truncation yields the same target as rejection. *Measured:* the two agree to within 0.1% on P3 and P4 (§6.2–6.3).

**Do NOT** pre-filter `pools`/`hidden` before `partial_trials` without the factor. The layout proposal uses group masses (`hidden_fits`, the placement weights), so dropping items changes layout probabilities. The existing `receipt_candidates` / no-Z pre-filter in `sample_board` already has this latent bias. It is out of scope here, but do not copy the pattern.

### 2.5 Independence across facts

When several selection facts are present, multiply their likelihoods. This treats each card or clue as an independent draw given the board (mechanics assumption M5).

`Match.store` de-duplicates identical stat values, so two genuinely independent 8401 draws that returned the same price collapse into one fact. That under-counts evidence; it is conservative, not biased. It is documented, not fixed here.

---

## 3. Analytic examples (exact; all asserted in `f2_f3_synthetic_tests.py`)

**E1, F3 witness.** The number of Z items k ∈ {1,2,3} is uniform. Each Z item is priced 1M or 2M with probability ½ each, independently. Observe "random Z item = 1M".

* Correct (ratio): the posterior on k equals the prior. This holds because `E[#1M/k | k] = ½` for every k. E[k] = 2.000, E[Z total] = **2.500M**.
* Current (indicator): `P(≥1 at 1M | k) = 1−2^{−k}`, so the posterior is (.2353, .3529, .4118). E[k] = 37/17 = 2.176, E[Z total] = 50/17 = **2.941M (+17.6%)**.

**E2, F2 cap, full information.** Two hidden items, each 100k or 1M with probability ½. A 16001 reveal shows the max-value item = 300k.

* Correct: both hidden items are 100k, so the total is 0.3 + 0.2 = **0.5M**.
* Current: the hidden items are unconstrained, E = 0.3 + 2×0.55 = **1.4M**.

**E3, F2 ties.** As E2, but the revealed max = 1M. Let n be the number of hidden 1M items, with prior weights (¼, ½, ¼) for n = 0/1/2. The likelihood is `1/(1+n)`.

* Correct: the posterior is (3/7, 3/7, 1/7), E[n] = 5/7 = .714, total = 1 + .2 + .9×5/7 = **1.843M**.
* No tie weight: E[n] = 1, total = **2.100M**.

**E4, 14002 tie.** The hidden Z count h ∈ {0,1,2} is uniform, and a revealed Z tile is identified as the random top-grade pick. The likelihood is `1/(1+h)`, so the posterior is (.545, .273, .182) and E[h] = .636. Without the weight, E[h] = 1.0. At ~1M per Z item, that is roughly **−364k** of bias removed.

**E5, magnitude on the shipped bank** (exact reweighting of the 3,072-lot bank, case-weighted; *measured* before compaction):

| Bank | Evidence | Indicator vs ratio, E[total] difference |
|---|---|---|
| Tycoon | 8401 = 200k / 1.1M / 1.5M / 4.0M | +362k / +290k / +141k / +324k |
| New Money | 8401 = 180k / 500k / 1.1M | +141k / +193k / +20k |

| Bank (prior mean) | Max value v | E[total \| max = v] | E[total \| max ≥ v] (cap ignored) |
|---|---|---|---|
| Tycoon (3.95M) | 180k | 1.28M | 4.02M |
| Tycoon | 500k | 2.53M | 4.54M |
| Tycoon | 980k | 3.88M | 4.78M |
| Tycoon | 1.5M | 5.32M | 5.75M |
| New Money (1.97M) | 180k | 1.02M | 2.15M |
| New Money | 500k | 1.92M | 2.73M |

Bank facts used: in 100% of lots the lot max ≥ the top-grade max, and they are equal in ~85% of lots. Ties at the max among top-grade items occur in 4.4% (New Money) and 12.6% (Tycoon) of lots.

---

## 4. Code-level changes (exact; see `f2-f3-prototype.diff`)

### 4.1 `calculator_trials.py`: core primitives (new, above `compatible_trials`)

```python
SELECTOR_FIELD={'最高品质':GRADE,'最高价值':PRICE,'占格最多':AREA}
WITNESS={'最高品质单价':('最高品质',PRICE),'最高品质单件占格':('最高品质',AREA),
         '占格最多单价':('占格最多',PRICE),'占格最多单件占格':('占格最多',AREA)}
CAP_FIELD={'单件最高价':PRICE,'单件最高占格':AREA}

def selection_caps(facts):            # bool[len(ITEMS)]: items allowed anywhere on the board
    allowed=np.ones(len(ITEMS),bool)
    for key,lo,hi in facts:
        scope,kind=key.split('/')
        if scope=='全部' and kind in CAP_FIELD:allowed&=CAP_FIELD[kind]<=hi
    return allowed

def selection_weights(picks,facts):   # float[trials]: P(observed random selections | board)
    weight=np.ones(picks.shape[1])
    for key,lo,hi in facts:
        scope,kind=key.split('/')
        if scope=='选中' and kind in SELECTOR_FIELD:
            rank=SELECTOR_FIELD[kind][picks]; top=rank==rank.max(axis=0)
            weight*=top[int(lo)]/top.sum(axis=0)
        elif scope=='全部' and kind in WITNESS:
            selector,field=WITNESS[kind]
            rank=SELECTOR_FIELD[selector][picks]; values=field[picks]; top=rank==rank.max(axis=0)
            weight*=(top&(values>=lo)&(values<=hi)).sum(axis=0)/top.sum(axis=0)
    return weight

def truncate_slots(slots,allowed,item_weights):   # -> (restricted groups, Π r_g) or (None, 0.)
    if allowed.all():return list(slots),1.
    restricted=[];factor=1.
    for group in slots:
        kept=tuple(i for i in group if allowed[i])
        if not kept:return None,0.
        if len(kept)!=len(group):
            factor*=item_weights[list(kept)].sum()/item_weights[list(group)].sum()
        restricted.append(kept)
    return restricted,factor
```

`picks` row `r` must be tile `r` in sorted-tile order. This already holds in P2–P4 and P6, and the prototype makes it hold in P5 (§4.4).

**`compatible_trials`** keeps its role as a support indicator. Add these lines at the top of the loop, before the existing kinds:

```python
        if scope=='选中':continue                                    # likelihood lives in selection_weights
        if scope=='全部' and kind in CAP_FIELD:
            field=CAP_FIELD[kind][picks].max(axis=0); valid&=(field>=lo)&(field<=hi); continue
        if scope=='全部' and kind=='占格最多单件占格':
            valid&=areas.max(axis=0)==lo; continue
```

The existing witness branch stays: it is the correct support (L > 0 ⇔ indicator).

**`partial_trials`** (P3, P6):

* Before the main loop: `capped=selection_caps(facts)`.
* After `if free or not batch_lo<=len(slots)<=batch_hi:continue` and **before** the peak branch, insert:
  ```python
  slots,cap_mass=truncate_slots(slots,capped,item_weights)
  if not cap_mass:continue
  layout_mass*=cap_mass
  for group in slots:                       # restricted groups are new keys
      if conditional and group not in cdfs:
          ids=np.asarray(group);cdf=np.cumsum(item_weights[ids]);cdfs[group]=(ids,cdf/cdf[-1])
          if solver:solver.register(group)
      if clues and group not in options:
          prices={}
          for i in group:prices.setdefault(PRICE[i],[]).append(i)
          options[group]=prices
  ```
  Lazy registration is required. `options` is otherwise built only for the initial groups, so `condition_prices` would raise `KeyError` on a restricted group.
* At the scoring site:
  ```python
  valid=(mass>0)&compatible_trials(picks,facts,len(pools))
  mass=mass*selection_weights(picks,facts)
  valid&=mass>0
  ```
* **Peak branch compatibility.** The first-witness proposal draws from the "≥1 witness" conditional with mass P(≥1 witness), which equals prior × indicator. Multiplying by `selection_weights` turns indicator × prior into ratio × prior, because the ratio is 0 wherever the indicator is 0. The proposal stays valid; no change to the branch is needed. Truncation must come first, so that the peak branch's `odds` are computed on capped groups.
* **Non-conditional branch** (`conditional=False`, used by `simulate_board(state, False)`): this branch never applied `layout_mass` in `7ff1ae8`. That is a separate defect, proposed as F15 (`F15-layout-weight-defect.md`); leave it to that finding. Multiply only the truncation factor: `mass=condition_prices(...)*cap_mass`. *Measured:* truncation gives 325,173 and rejection-only 327,436 (Δ 0.7%), and the no-reveal mean is identical to `7ff1ae8` (2,728,531).

**`counted_price_trials`** (P4): `capped=selection_caps(facts)` after constructing `solver`. In the batch loop:

```python
slots,factor=truncate_slots(choices[j],capped,weights)
if not factor:continue
for g in slots:solver.register(g)
...
mass=solver.draw(picks,slots,rng)*factor
valid=(mass>0)&compatible_trials(picks,facts,len(anchors))
mass=mass*selection_weights(picks,facts); valid&=mass>0
```

The layout `prior` is computed from the unrestricted `group_mass` and is left as it is; `factor` supplies the correction.

### 4.2 `calculator_model.py`

**Import:** add `selection_weights,selection_caps` to the `calculator_trials` import.

**`bank()`**: add a round-1 alias after the 金红 keys. `16001[:,1]` is each lot's max item price; it was verified against item prices in 100% of lots.

```python
model['全部/单件最高价']=model['16001'][:,1]
```

**`situation()`**: make the cap hard. It is a deterministic consequence of the evidence, not a noisy summary.

```python
if integral or key=='全部/单件最高价':allowed &= err==0
```

Because `lo==hi` for an identified 16001 tile, the alias also enters `columns`/`observed`, giving a regression adjustment on the observed max. No other change is needed: distance, kernel and regression are fact-driven.

**`peak_evidence()`**: add the 14002 tie weight on the bank.

```python
chosen=sum(k=='选中/最高品质' for k,_,_ in facts)
if not clues and not chosen:return (),None
...
likelihood*=np.where(present.any(1),1/np.maximum(present.sum(1),1),0)**chosen
```

`present` is the bank's top-grade-item mask (`peak_items`), so `present.sum(1)` is `|S_grade|` per lot.

**Limitation:** the bank has no per-lot list of value-tied items, so the 1/|S_price| tie weight is unavailable in P1 and is approximated as 1. This is documented and small: ties at the lot max are 4–13% of lots.

**`bounds()`** (P7). Before the generic `mask=` dispatch:

```python
fields={'最高品质':np.array([GRADES.index(g) for g in q])[items],'最高价值':p,'占格最多':area}
big=12*rows
...
if scope=='全部' and kind in ('单件最高价','单件最高占格'):
    field=p*50 if kind=='单件最高价' else area
    add(0,0,field>hi); add(1,inf,field>=lo); continue
if scope=='选中' and kind in fields:
    r=int(lo)
    if not 0<=r<len(pools)-1:return None
    start=len(ITEMS)+sum(len(pool) for pool in pools[1:r+1])
    own=np.zeros(n,bool);own[start:start+len(pools[r+1])]=True
    field=fields[kind];levels=np.unique(field[own])
    add(0,0,~own&(field>levels[-1]))                    # nothing beats r's best candidate
    previous=-np.inf
    for level in (levels if rows else ()):              # no finite big-M without rows
        band=~own&(field>previous)&(field<=level)
        if band.any():                                  # Σ band x ≤ U·Σ_{c∈C_r, φ_c≥level} y_c
            cols=np.concatenate([idx[band],idx[own&(field>=level)]])
            coeff=np.concatenate([np.ones(band.sum()),-big*np.ones((own&(field>=level)).sum())])
            lp.addRow(-inf,0,len(cols),cols.astype('int32'),coeff)
        previous=level
    continue
```

Validity: in any integer board, if r's chosen candidate has field value `t` and another column has value v ≤ t, then for every level `L` with `v ≤ L ≤ t` … in short, every band above t is empty, and bands at or below t are bounded by U ≥ any total count (area ≥ 1 per item, so U = 12·rows). The rows are therefore valid for every integer solution, and so for the relaxation; they never cut a legal board.

The existing PEAK_MEASURES and 8402 rows are valid relaxations of the ratio likelihood (they encode its support), so they stay.

**`possible_at()`**: remap the indices after re-sorting.

```python
position=forced.index(tile); forced[position]=(*tile[:3],category,*tile[4:])
order=sorted(range(len(forced)),key=lambda i:forced[i]); moved={old:new for new,old in enumerate(order)}
facts=tuple((k,moved[int(a)],moved[int(a)]) if k.startswith('选中/') else (k,a,b) for k,a,b in facts)
return bounds(tuple(forced[i] for i in order),facts,rows,caps,check_only=True)
```

**`state_for()`** + a new `selection_facts(marks,tiles)`. Right after `tiles=tuple(sorted(...))`:

```python
facts=(*facts,*selection_facts(marks,tiles))
```

```python
def selection_facts(marks,tiles):
    facts=[];used=set()
    for m in marks:
        for selector in m.get('selected_by',()):
            key=tile_key(m)
            r=next((i for i,t in enumerate(tiles) if t==key and (selector,i) not in used),None)
            candidates=tile_indices(key)
            if r is None or not candidates:continue
            used.add((selector,r))
            facts.append(('选中/'+selector,r,r))
            if selector=='最高价值':
                prices=[ITEMS[i]['price'] for i in candidates]; facts.append(('全部/单件最高价',min(prices),max(prices)))
            elif selector=='占格最多':
                areas=[ITEMS[i]['w']*ITEMS[i]['h'] for i in candidates]; facts.append(('全部/单件最高占格',min(areas),max(areas)))
    return tuple(facts)
```

Identical tile keys are interchangeable: `selection_weights` is symmetric in them, so choosing the first unused index is exact.

**`located_price_samples()`** (P2): extend `price_measures` with `'单件最高价','单件最高占格','最高价值','占格最多','最高品质单价','最高品质单件占格','占格最多单价'`. After the existing `valid.sum()<16` check:

```python
likelihood=selection_weights(picks,facts); valid&=likelihood>0
if valid.sum()<16:return None
total=total[valid]
weights=red_count_weight(...)*likelihood[valid]
```

The located path draws identities from the full prior and rejects, so it needs no truncation; rejection is exact here. This also **re-enables P2 for 8401/8106/8402 boards**, which today fall through to slower paths because of the gate.

**`category_draws()`**: `eligible=... & selection_caps(facts)`. Tiles are fixed here, so filtering is exact.

### 4.3 Fact plumbing outside `state_for`

The new facts are created **after** `known_state`/`counted_averages`, so they never pass through the stat-dict pipeline (`with_peak_counts`, `tracker.infer`, `reconcile_records`). That is intentional: they are board-geometry facts, recomputed from the marks on every frame.

### 4.4 `calculator_groups.py`, `grouped_price_draws` (P5)

1. Import `SELECTOR_FIELD, selection_caps, selection_weights`.
2. At the top, filter `pools`/`hidden` by `selection_caps(facts)`, and `raise BoardInfeasible` if a tile pool empties. The MIP has no prior to correct, so filtering is fine here.
3. In the facts loop:
   * collect `('选中/<σ>', r)` into `selected` and `continue`;
   * `continue` on the cap kinds, which the filter already enforces;
   * this also avoids `catalog_mask('选中') is None → return None`.
4. Record `owners.append(slot if seen else -1)` next to `visible.append(seen)`.
5. After `cols=...`, for each `(σ, r)` in `selected`: `row(0,0, cols[σ[ids] > σ[pools[r]].max()])`.
6. Add the measure branch `elif kind=='占格最多单件占格': row(0,0,c[a>high]); row(1,inf,c[(a>=low)&(a<=high)])`.
7. Replace the totals loop so that it keeps per-draw identities in tile order (tile rows first, from `owners`, then hidden rows). Then compute `totals`, `reds` and `mass=red_count_weight(reds)*bottom_empty_weight(...)*selection_weights(board,facts)`. This converts the MIP's indicator (≥1 witness) into the ratio likelihood on the 256 within-class draws.

### 4.5 Tracker (`peak_reveal.py`, `auction_calculator.py`): not prototyped; specification

Goal: set `selected_by` on the revealed mark so that `state_for` emits the facts. A flag set directly on a mark does not survive, because `remember_tiles` rebuilds the mark dicts. Store targets in the tracker and **re-annotate** on every frame.

* **New `SelectionReveal`** in `peak_reveal.py`, generalising `PeakOutline`:
  * Card text → selector, via `clue_rules.rule(text).select ∈ {'最高品质','最高价值','占格最多'}`, which already parses the word (`clue_rules.py:57`).
  * Accept the 18 cards whose text matches `随机显示1件(最高品质|最高价值|占格最多)…`:
    * 14001, 14002;
    * 15001–15008;
    * 16001–16008.
  * Exclude generic multi-item reveals (2001–2706, `随机显示N件…`). Their likelihood depends on n (1/C(n,N)); that is a separate issue, out of scope.
  * Reuse PeakOutline's receipt isolation logic, unchanged:
    * `before` snapshot when the card is offered and not yet won;
    * an *isolated* receipt (`len(won)==1 and receipts-previous_receipts==won`, role ≠ 赛维里安);
    * the public-clue baseline path.
  * Identify the target by diffing `before` vs `after` marks:
    * a new outline rect (as in `new_peak_outline`);
    * or exactly one mark whose cells intersect previously incomplete cells and that gained fields (as in `PeakReveal`'s `changed`).
    * Require exactly one candidate.
  * Store `(selector, rect)` where rect is `(x,y,w,h)` or the cell set. Keep it for the rest of the auction.
* **Wiring:**
  * In `auction_calculator.py`, after `active_marks` is final and before every `state_for(..., active_marks, ...)` call (lines ~1197, 1231, 1235, 1242, 1278, 1346), re-annotate: `m['selected_by'] = (...selectors whose rect covers m's anchor cell...)`.
  * Do it once in a helper, `annotate_selected(marks, targets)`, that returns new dicts.
  * Also route `PeakOutline.target` and PeakReveal's `changed` mark into the same target store as `'最高品质'`.
* **Ambiguous case** (the card was won but no single board change could be isolated, e.g. the item was already fully shown):
  * Let T be the set of marks consistent with the card's displayed fields.
  * Emit **only** the slot-free fact `('全部/单件最高价', min_{T∪C} price, max_{T∪C} price)` for 16xxx, or the area analogue for 15xxx.
  * Emit no `选中` fact.
  * Inject it as a stat dict (`dict(scope='全部',kind='单件最高价',value=lo,upper=hi)`); `known_state` passes unknown kinds through as `(key,lo,hi)` (verify V7).
* **Infeasibility guard.** If adding selection facts makes `bounds(..., check_only=True)` false (an OCR or diff error), drop them and log. Do not let them trigger the "clues conflict" path. Mirror the existing `repeat_reveal` check at `auction_calculator.py:~1175`.

---

## 5. Interaction analysis

| Interaction | Behaviour after the fix | Why it is correct / residual risk |
|---|---|---|
| **Partial reveals** (outline / grade / category only) | `C_r` is the tile's candidate set; `selection_weights` scores the drawn `b_r` | Exact. The cap fact uses `max C_r`, so pruning is weak when `C_r` is broad, but the likelihood still enforces per-board dominance |
| **Candidate item sets** (`possible_ids`, `excluded_cats`, receipt filtering) | Pools come from `tile_indices` as before; truncation only intersects with the cap | Correct. The existing `receipt_candidates` pre-filter keeps its own latent bias (§2.4), unchanged |
| **Tied maxima** | `1/|S|` in every sampler; `1/|S_grade|` in the bank (P1); value ties ≈ 1 in P1 | Exact in P2–P6. The P1 approximation is documented |
| **Importance sampling** (P3 peak proposal, P4 layout prior, P3 placement weights) | Truncation factor `Π r_g` before the peak branch; likelihood multiplied after | Verified: truncation equals rejection to within 0.1% on P3 and P4 (§6) |
| **Fallbacks** (P5 MIP, P1 after P3 failure, grouped scenarios) | P5 enforces cap/dominance as hard rows and weights the draws by the likelihood; P1 hard-filters lots on the cap | P5 remains a prior-free heuristic (its absolute level is not a posterior), but its supports and within-class weights are now right |
| **8402 in P1** | Still treated as a numeric column of the bank | Not fixed. The bank has no per-lot largest-footprint item list. Leave it; document the limitation |
| **Multiple selection facts** | Product of likelihoods | Needs M5. Dedup in `Match.store` under-counts repeated equal draws (conservative) |
| **`占格最多单件占格`** (vision-only kind) | No longer zeroes all trials; support = max area matches | Was a latent total-failure trigger |
| **Clue ranking / advice** | Hypothetical states built through `state_for` will carry selection facts when the marks do | Not exercised by the prototype; verify V8 |

---

## 6. Measured validation (prototype)

All runs are deterministic (the repository's fixed seeds). Board: 3-row warehouse unless noted. Tiles: S jewelry 1×1 180k (catalog index 326) and A clothing 1×1 20.5k (352).

1. **Unit tests**: `f2_f3_synthetic_tests.py` passes 7/7 on the prototype. It fails on the original (no `selection_weights`).
2. **P3, live `sample_board`, 16001 on the 180k tile:**
   * no reveal: mean **2,557,736** (72 layouts);
   * truncation: **329,093** (208 layouts);
   * rejection-only: **328,751** (139 layouts).
   * Truncation and rejection agree (Δ 0.10%), and truncation keeps 50% more effective layouts.
3. **P4, counted enumeration** (turn 2, `全部/件数` = 4):
   * no reveal: **623,833**;
   * truncation: **276,863** (512 samples);
   * rejection: **276,642** (301 samples).
   * Δ 0.08%.
4. **P3, F3 witness** (4 rows, one A tile, `全部/最高品质单价`):

   | 8401 value | Indicator (current) | Ratio (new) | Indicator bias |
   |---|---|---|---|
   | 1.1M | 5,977,276 | 5,076,030 | +0.90M |
   | 1.5M | 5,824,832 | 5,156,457 | +0.67M |

   The bias has the same sign as the bank analysis, E5.
5. **P1, round-1 ABC** (6 rows):

   | Bank | Reveal | Mean | Max sample | LP upper bound |
   |---|---|---|---|---|
   | entry 0 | none | 6.31M | 26.9M | 105.2M |
   | entry 0 | 16001 | 2.29M | 12.6M | 12.8M |
   | entry 100000 | none | 3.06M | — | — |
   | entry 100000 | 16001 | 1.45M | — | — |
6. **No-regression:** for states without selection evidence, results are bit-identical between the original and the prototype on P3 (2,557,736), P4 (623,833) and P6 non-conditional (2,728,531).
9. **P6, non-conditional `partial_trials`** with 16001: truncation 325,173, rejection 327,436 (Δ 0.7%); no reveal 2,728,531.
7. **P5, MIP fallback** (with `partial_trials` disabled):
   * no reveal: 2.88M;
   * 16001: 0.555M;
   * 8401 = 1.1M: 3.35M.
   * Before the fix, 16001 facts could not reach P5 at all (`catalog_mask('选中')` → None).
8. **LP:** for S tile 326 with rows = 6, the upper bound drops from 106,680,000 to **12,960,000** (= 72 × 180k) with either the `选中/最高价值` or the `全部/单件最高价` fact. `possible_at` with the remap agrees with a direct `bounds` call for all 6 categories, including the case where the index shifts (1 → 0).

---

## 7. Verification checklist for the implementing agent

* **V1.** Run `f2_f3_synthetic_tests.py` from the repository root. All tests must pass, with the expected values in each assertion.
* **V2.** Repeat §6.2 and §6.3. Truncation and rejection must agree within 1%. To get rejection, monkeypatch `truncate_slots` to return `(list(slots), 1.)`.
* **V3.** Repeat the non-conditional comparison (`e2e_nc.py none|trunc|reject`): truncation vs rejection within 1%, and `none` identical to `7ff1ae8`.
* **V4.** Confirm that no-reveal states are bit-identical to `7ff1ae8` on P1–P5. Use the e2e harnesses with the `none` mode.
* **V5.** Check that `solver.draw` (SubtotalSampler) returns mass normalised *within* the group it is given. P4's agreement (V2) is evidence that it does; keep the test as a guard.
* **V6.** Run a replay (`calculator_replay.py`) on any captured auction that contains a 14002/16xxx/8401 card. Check:
  * that the tracker sets exactly one target;
  * that no "clues conflict" appears;
  * that the interval narrows.
* **V7.** Check that `known_state` passes through an unknown stat kind as a fact. This is needed for the ambiguous-case cap stat in §4.5; if it does not, append the fact directly in `state_for` instead.
* **V8.** Check that clue-ranking/advice states built through `state_for` do not raise with `选中/` facts present.

---

## 8. Dependencies on unverified game mechanics

| ID | Assumption | Used by | If false |
|---|---|---|---|
| **M1** | "Value" (最高价值) means catalog price | Cap, `选中/最高价值`, bank alias | Cap on the wrong field. Verify against a captured 16001 reveal where the max-price item is known |
| **M2** | The selection scope is *all* items on the board (not only unrevealed/unmarked) | `S_σ(b)` over all rows of `picks` | If the scope is "unrevealed only", already-identified tiles must be excluded from S and from the cap. The current code's `RevealCoverage.prefers_unmarked` (`auction_calculator.py:325–375`) shows the original developer *believed* random reveals prefer unmarked items. **Highest-impact unknown.** Contingency: add an `eligible` row mask to `selection_weights` (tiles identified before the card are exempt), and drop the board-wide cap in favour of a cap over the eligible rows only. The bank simulator assumes "all" |
| **M3** | Ties are broken uniformly | The `1/|S|` terms | A deterministic tie-break (e.g. first in storage order) would make ties weight 1, or 0 for the rest. Effect is limited to tie lots (4–13%) |
| **M4** | The reveal visibly changes exactly one item, and the animation completes within the observed frames | Tracker identifiability | Falls back to the ambiguous-case cap-only fact (§4.5); no harm beyond lost information |
| **M5** | Repeated witness/selection draws are independent given the board | Product of likelihoods | If two cards are without replacement, the second card's S excludes the first pick. Use the conditional ratio instead |
| **M6** | 8401/8106/8402 pick uniformly within S | Witness ratio | If the game picks e.g. the most expensive top-grade item, the likelihood becomes `1[max field ∈ range]`, which is neither the ratio nor the current indicator |
| **M7** | 14xxx/15xxx/16xxx pick uniformly within S | `选中` likelihood | As M3 |

**Out of scope, noted only.** Generic random reveals (2001–2706, "随机显示N件") have likelihood `1/C(n,N)` and depend on the unknown item count n. They are not modelled today, and they would need the same likelihood treatment.
