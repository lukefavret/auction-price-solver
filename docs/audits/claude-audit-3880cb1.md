# Independent audit: `auction-price-solver` @ `english-ocr` (HEAD 3880cb1)

Scope: valuation math, priors, sampling, clue interpretation, bidding/clue recommendations, English clue mapping, catalog integrity.
Method: traced live call paths from `auction_calculator.py`; executed the solver headlessly (numpy + highspy) against its own calibration banks. No repository changes were made.

**Catalog vs English sheets:** checked against `auction_item_catalogue.csv` (355 rows, from English screenshots) and `auction_item_price_lookup.csv` (111 rows). The catalog **matches**: 354/355 items agree exactly on grade, category, width×height and price, and the remaining row is consistent with the catalog (see §3).

Labels: **[DEFECT]** confirmed by code and/or execution · **[ASSUMPTION]** unverified game mechanic · **[HEURISTIC]** a reasonable but uncalibrated choice · **[ARCH]** architectural weakness · **[IMPROVE]** opportunity.

---

## 0. Live execution map (what actually runs)

| Phase | Path that produces the displayed EV and the final-bid basis |
|---|---|
| Round 1 (`turn<2`) | `price_distribution(prior_only=True)` → `comparable_price_samples` → `situation()`: kernel-weighted analogs from a **synthetic** 3,072-lot bank + ridge regression adjustment (`calculator_model.py:1061-1137`) |
| Round ≥2 / final | `LiveForecast` → `calculator_live.sample_board` → `calculator_trials.partial_trials` (importance-weighted catalog simulation), with fallback to `calculator_groups.grouped_price_draws` (MIP) |
| Exact facts | `bounds()` LP (`calculator_model.py:216-341`), `grid_totals` |
| Final bid | `final_quote` (`calculator_model.py:1808-1869`), fed by `render()` in `auction_calculator.py:1380-1500` |
| Clue ranking | `offers_for` → `marginal_outcome` + `sequence_returns` (`calculator_model.py:1900-2077`) |

Dead code (not reachable from the app): `match.analyze`, `arithmetic.forecast_counts`, `grade_forecast.predict`, `clue_prices.quote_offers`, `auction_policy.AuctionPolicy`. These code paths reference files that **do not exist** (`room-priors.json`, `clue-context-*.npz`, `newrich-model.json`, `wealthy-model.json`). [ARCH, low] Delete them or add the files. As written, any re-wiring would raise `FileNotFoundError`.

---

## 1. Findings, ranked by impact on profit

### F1 [DEFECT · High · confidence high] The final-bid cap subtracts sunk costs
`calculator_model.py:1843-1845`
```python
profit_cap=floor_tick(projected-costs-1)          # costs = entry + clue spend
pass_cap=floor_tick(math.ceil(projected-compensation)-1)
cap=min(profit_cap,pass_cap)
```
The code comment (1841-1842) says that entry and clue costs are paid in either outcome. They are sunk. The marginal comparison is win (V − b) against pass (compensation), which is exactly `pass_cap`. Taking `min` with `profit_cap` turns down positive-EV wins whenever the sunk costs cross a 500k tick.

Reproduced: Tycoon room, EV 4.70M, current high 4.10M, next tick 4.60M, clue spend 60k. The output is "停手" (stop), so a +100k expected win is passed up. At EV 4.80M the tool recommends 4.60M. `safe` (line 1820) has the same issue for its display.

Fix: `cap = pass_cap`. If a "break-even including sunk costs" figure is wanted, show it as information only.
Verify: unit test `final_quote((4.7e6,4.7e6),'本盘模拟',100000,{highest:4.1e6,leading:False,left:3,seconds:10,step:5e5},60000,5e7,4.7e6).bid == 4_600_000`.

### F2 [DEFECT · High · confidence high] The "highest-value" reveal clues' main implication is never used
Cards 16001–16008 ("randomly reveal 1 highest-value item …") show the item with the maximum price, so every other item has price ≤ the revealed price (or ≤ the max of its candidate set for partial reveals). A search for `最高价值` / `select` across `calculator_model.py`, `calculator_trials.py`, `calculator_groups.py`, `calculator_live.py`, `peak_reveal.py` and `auction_calculator.py` finds no constraint. The revealed tile only enters as an ordinary mark. The analogous "highest-grade" cards are handled (`peak_reveal.PeakReveal` → `全部/最高品质`). The "largest" cards (15001–15008) are used only in the narrow repeat-census case (`peak_reveal.py:137-171`).

Impact: after paying for the most expensive card tier (6★), the posterior still includes boards with Z/S items worth more than the revealed maximum. EV and upper bands are biased upward, sometimes by millions. The VOI model (trained on bank column `'16001'`) credits information the valuation then discards.

Fix: when a highest-value reveal is received, add a fact such as `('全部/单件最高价', lo, hi)` with hi = max candidate price of the revealed tile. Enforce it in `bounds()` (zero the columns with price > hi), in `compatible_trials`, and in `grouped_price_draws`, and filter `hidden_pool`/`pools` in `sample_board`. Do the same for largest-footprint reveals (area ≤ revealed area).
Verify: synthetic board with a revealed max of 180k. After the fix, no sample contains Z, `bounds()[1]` falls, and the EV moves down.

### F3 [DEFECT · High · confidence high] Wrong likelihood for random-selection witness clues in the simulators
Clues 8401, 8402 and 8106 ("1 *random* highest-grade/largest item has value/size X"). The correct likelihood is (# qualifying items matching X) / (# qualifying items).
- `calculator_trials.compatible_trials` (line 76-81) uses an **indicator** (`.any`).
- `partial_trials` peak branch (≈ lines 775-797) multiplies by P(at least one witness) (`layout_mass*=sum(odds)`). That is also an "any" likelihood.
- Only `peak_evidence()` in the round-1 path (`calculator_model.py:548-563`) uses the correct ratio, so the two paths disagree.

Impact: boards with several top-grade items are over-weighted by up to a factor of k. That is an upward bias in Z/S count and EV, and it is largest in Tycoon rooms (Z ∈ 0..3, about 1M each).
Fix: weight each accepted draw by `matches/top_count` instead of filtering by `any`. In `partial_trials`, replace the "first witness" construction with the expected fraction.
Verify: a 2-item toy catalog with an analytic posterior. Compare the sampler's posterior Z-count against the exact enumeration.

### F4 [ASSUMPTION → treated as certainty · High · confidence medium] Red (Z) presence is inferred from which clue cards appear
`auction_calculator.py:1147-1171, 1199-1200`
1. **Auto-zero:** if no Z-naming card was *seen* by round 4 or the final, the main forecast and the final bid condition on exactly **0 Z items** (`requested=0`).
2. **Forced Z:** if any Z-naming card is merely *offered* in the shop (`o.get('id') in RED_CLUES`, i.e. 3005/8105/8206/8305/8504), the code appends the hard fact `最高品质 = Z` (at least one Z exists).

Neither inference is supported in the code base:
- The developer's own training banks compute card `8206` ("Z count = {0}") with value **0** for every Z-free lot (`calculator-100000.npz['8206']`). The simulator therefore assumes Z cards can appear without Z items, which contradicts (2).
- (1) is the converse of (2). Even if the game filtered Z cards by presence, "not seen" is weak evidence. With 5 of 121 cards Z-specific and about 15-20 cards seen, P(no Z card | Z present) ≈ (116/121)^18 ≈ 0.47 under uniform draws. The correct update halves the odds; it does not set them to zero.

Impact: Tycoon-room prior E[Z] ≈ 1.5 items at about 1M each, so auto-zero can understate the final-round EV by around 1–1.5M and drive systematic under-bidding. (2) can overstate it, or cause clue conflicts that trigger the "reconcile" fallbacks.
Provenance: both rules come from the original developer (`a52ec1e`, `06f729c`), not from the English fork. They may encode a mechanic learned from play. The bank evidence above shows only that the developer's *simulator* disagrees with the rule; it is not proof about the game.

What stands without game knowledge: auto-zero needs **more** than "Z cards appear only when Z exists". It needs "if Z exists, a Z card is always shown by round 4". Nothing in the code or comments claims that.

Fix (staged, so no mechanic is discarded before it's tested):
1. **Now:** log each game's (Z cards offered, Z cards seen, settled Z count) through the existing capture archive. Change no behaviour yet, except: show the 0-red forecast as a labelled scenario next to the unconditioned forecast. Do not let auto-zero silently set the final bid. (The 0/1/2-red table already exists; `red_cases` in `auction_calculator.py`.)
2. **After about 30–50 settled games per room:** keep the forced-Z rule if no game with a Z card offered settled with zero Z items. Keep auto-zero only if P(Z>0 | no Z card by round 4) is near 0. Otherwise replace each with the measured likelihood ratio.
Verify: from the capture archive or settlement logs, tabulate settled Z count against (a Z card was seen) and (a Z card was offered). Both rules need P(Z>0 | no Z card) ≈ 0 and P(Z>0 | Z card offered) ≈ 1 to be valid.

### F5 [HEURISTIC with systematic bias · Medium-High · confidence high] Stacked hand-tuned reweightings, applied inconsistently across paths

| Adjustment | Location | Direction | Paths using it |
|---|---|---|---|
| Top-quartile S/Z item weights ×1.20 | `calculator_model.py:125-133` | ↑ (S mean +4.7%, per-item E[price] +4.5% in Tycoon) | all simulators; also mixed with the *unboosted* bank `visible_value` in `situation()` (line ~1010) |
| `red_count_weight` 1.1^min(n,2) | `calculator_rooms.py:8` | ↑ | round 1, `simulate_board`, live sampler |
| `tail_weight` (15M→×0.08, 24M→×0.008 in Tycoon) | `calculator_rooms.py:13`, used at `calculator_model.py:1101,1421,1466` | ↓ upper tail | round 1, `simulate_board`; **not** the live sampler |
| `final_value_weights` exponential tilt: −1.5M per 9M unresolved | `calculator_model.py:962-989` | ↓ mean, Tycoon room only | round 1, located, `simulate_board`; **not** the live sampler |
| Reference range used as a hard floor or window | `calculator_model.py:890,1047,1130,1459-1461`; `auction_calculator.py:1389-1394` | truncation | most paths, applied inconsistently (hard in some, soft in others) |

Measured (paired, 120 Tycoon bank lots, grade counts known, round 1): the tilt alone moves the mean by about **−190k** (mean est−truth −18k without it, −208k with it). For an unconditioned prior it shifts the mean by −292k (3.97M → 3.68M). Because the live sampler omits the tilt and the tail weight, the displayed EV jumps between round 1 and round 2 for reasons unrelated to evidence. A deliberate downward shade of E[V] is risk aversion and belongs in the bid rule (if anywhere), not in the probability model.

Provenance: all five adjustments are the original developer's (`a52ec1e`/`06f729c`). They may compensate for real simulator deficiencies. The −190k measurement is in-sample on the synthetic bank, so it shows these adjustments *shift* the estimate. It does not show that removing them makes real predictions better.

Two parts are defects regardless of whether the adjustments help:
- **Inconsistency.** The live sampler (round ≥2, and every final bid) applies none of the tilt, tail weight or room clamps. If the adjustments correct a real bias, the final bids are currently uncorrected. If they don't, round 1 is distorted. Either way the two paths disagree.
- **Risk preference inside the probabilities.** A deliberate downward shade of E[V] makes the displayed "expected value" and "probability within range" no longer what they claim to be.

Fix (staged): (1) move every adjustment behind one config flag and apply the *same* set in all paths, so behaviour is consistent while testing; (2) replay settled games with each adjustment on and off, scoring mean signed error and CRPS per room; (3) keep only the adjustments that improve out-of-sample error, and move any intentional conservatism into `final_quote` as an explicit risk parameter. Treat the reference range as a likelihood fitted from settlements, not as truncation.
Verify: replay settled games (`calculator_replay`, capture archive). Compare mean signed error and CRPS before and after.

### F6 [ASSUMPTION · Medium · confidence medium] Synthetic, hard-truncated room priors
- The calibration banks are generated, not observed. Z count is **uniform** on {0,1} (New Money) and {0,1,2,3} (Tycoon), S count is uniform on [2,10] / [5,15], and rows are uniform on 6–12 (run `np.unique` on the npz files).
- `room_count_limits` (`calculator_model.py:145-157`) clamps S/Z counts **hard** to `ROOMS` whenever the evidence overlaps, and `simulate_board`/`located_price_samples` reject trials outside that range (`calculator_trials.py:812-814`, `calculator_model.py:1041-1045`). The live sampler passes `()`, so it does not clamp: another inconsistency between paths.
- The constants contradict each other: `room_priors.GOLD_RANGE=(10,15)` vs `ROOMS[100000]` gold `(5,15)`; `VALUE_BANDS` (3–10M) vs `USUAL_TOP` (12M).

Fix: first measure how often settled S/Z counts fall outside `ROOMS` (same replay as F5). Replace the hard clamps with prior weights only if the ranges are breached or too narrow; otherwise make the clamp consistent across all paths.
Verify: histogram the settled S/Z counts per room; compute the fraction outside `ROOMS` ranges.

### F7 [DEFECT · Medium · confidence high] Some "hit probabilities" are not probabilities
`board_hit_estimate` (`calculator_model.py:1318-1349`) reports the share of 50-coin ticks inside the LP feasibility bounds (optionally intersected with the reference range) that fall within ±10% of the mean. The UI labels it "Probability within range" (`calculator_dock.py:86`). LP bounds are extreme points of a continuous relaxation, and a uniform distribution over them has no probabilistic meaning. It drives the quick view (`auction_calculator.py:138-159, 878`) and the fallback at 1434. `summarize_trials` (1527-1538) also attaches this tick-share to a distribution that has real samples available.

The sample-based percentage (`current_distribution`) was reasonable in-sample: reported 18.0% vs observed 19.5%, 10–90% band coverage 0.785 vs nominal 0.80 (150 Tycoon bank lots). This test is in-sample and therefore optimistic.

Fix: show a probability only when it comes from weighted samples. Otherwise label it "range only".
Verify: on replayed settlements, bin the reported percentages by source and compare each bin with the observed hit rate (reliability diagram).

### F8 [DEFECT · Medium · confidence high] Clue recommendations ignore the clue's price
`offers_for` priority (`calculator_model.py:2075-2077`) and `shop_rows` labels (`auction_calculator.py:515-545`) rank by `gross` and label the top three "首选/次选/第三" (first/second/third pick) regardless of `cost`. The model never says "skip" when gross < cost, and for clue *auctions* it gives no bid cap.
Caveat: `gross` comes from the heuristic payoff model in F9 (fixed threshold grid, assumed compensation rule). It is not a validated monetary return, so ranking by `gross − cost` today would only swap one unvalidated number for another.

Fix (staged): (1) show `gross` and `cost` side by side and stop labelling a "first pick" when gross < cost; (2) validate `gross` by replay: for clues actually bought, compare the predicted change in bid profit with the realised change (estimate error before vs after the clue, valued with the settled outcome); (3) only once gross is roughly calibrated, rank by `gross − cost`, add "skip", and add a break-even bid for clue auctions.
Verify: unit test where every gross value is below cost; expect "skip".

### F9 [ASSUMPTION · Medium] Value-of-information and bid rule rest on unmodeled auction mechanics
- `clue_context.payoff` assumes a fixed threshold grid (27 thresholds = bank quantiles × {.8,1,1.2}, equally weighted) and loser compensation of 0.25 × (t − step − V). The thresholds stand in for opponent behaviour and are not fitted to anything.
- `final_quote` assumes losers receive (H − V)/4 when H > V, uses the *current* high as the final hammer, and assumes the winner bears no extra charge. If the winner funds the losers' compensation, the win payoff is V − H − k(H − V), which changes the cap materially.
- Payoff consistency: `payoff()` correctly ignores sunk costs, while `final_quote` does not (F1).

Verify: confirm the settlement formula from 3–5 captured settlements (盲盒价值 = item value, 获拍者花费 = winner's spend, 获拍者收益 = winner's proceeds, and each loser's payout).

### F10 [ASSUMPTION · Medium] Board-geometry generator
`counted_layouts` forbids holes left of a row's rightmost cell (`gaps()`, `calculator_trials.py:150-155`). `grouped_price_draws` enforces left packing (`calculator_groups.py:131`). `partial_trials` fills hidden cells in raster order with shape probability ∝ catalog mass. These are hard constraints on the posterior. If the game can leave interior gaps, true boards are excluded.
Verify: count interior gaps across fully revealed settlement boards.

### F11 [ASSUMPTION · Medium · English-specific] Rounding of displayed averages
All mean constraints use ±0.005, i.e. a two-decimal *rounded* display (`calculator_model.py:299`, `calculator_trials.py:74`, `calculator_groups.py:160`, `grid_totals`). The English parser accepts integers without decimals (`game_english.NUMBER`). If the English UI shows rounded integers, or truncates, the true value can lie outside the ±0.005 band. The result is spurious "clues conflict" states or wrong exact totals (`exact_subtotals`).
Verify: in English captures, record whether averages always show two decimals; compare with settlement truth.

### F12 [HEURISTIC · Low-Medium] Round-1 regression adjustment can extrapolate
`regress` (ridge 0.015 on standardized features) is fit on as few as about 16 effective samples (`kept.sum()**2<16*(kept@kept)`), with up to about 10 covariates. Residuals are not inflated for leverage. The in-sample coverage looked nominal, but out-of-sample (real boards) is untested.
Improve: require ESS ≥ 5×p, or shrink the coefficients toward zero as ESS falls; add a leverage-scaled residual.

### F13 [HEURISTIC · Low] The reference interval also clips the bid basis
In `render()` (`auction_calculator.py:1389-1394`), whenever the sampled band overlaps the game reference, the interval becomes the intersection, and `forecast_center` clips the mean into it (1792-1795). The bid therefore follows the game's reference even when the samples disagree, while the reported hit percentage still comes from the unclipped samples.

### F14 [IMPROVE] Bounds for the largest-item witness clue
`bounds()` handles `占格最多单价` without requiring the item to be of maximal area (`calculator_model.py:323-324`). It is a valid relaxation but looser than necessary. Use a selector per area, as `calculator_groups.py:168-178` does.

---

## 2. English clue mapping (`game_english.py`, `vision.parse_stat`, `evidence.clue`)
- 17 English probes covering every parsed measure (counts, cells, totals, averages, highest grade, witnesses, random reveals, category and grade outlines) mapped to the correct Chinese template and the correct `Rule`. All 121 templates self-identify through `Evidence.clue` (fuzzy matcher, threshold 0.86, margin 0.003). The two misses in my run came from the test inputs, not the matcher.
- `names_red_grade` (`clue_rules.py:8`) runs on the *canonicalized* text, so it works for English. OCR reading "Z" as "2" causes a missed parse (safe), not a misread.
- Wording is inferred from screenshots. Rank or category strings that OCR misreads (e.g. "5-rank", "2-rank") fall through to `text.replace(' ','')` and are dropped (fail-safe). Collect failing strings from diagnostics rather than widening the regexes speculatively.

## 3. Catalog integrity (`auction-data-3.4.json`, unchanged by the fork)
- 355 items, unique ids, all prices multiples of 50 (consistent with `priceStep=50`), no non-positive prices. Grade counts C32/B54/A101/S121/Z47; 9 footprints.
- 11 names appear twice with different grade, price or size (e.g. `邦邦布帮帮`: Z 850k 1×1 vs S 70k 1×2). Any name-based join, including to an English spreadsheet, is ambiguous: **join on `id`**. One trailing-space name (`璃光甑 `).
- **Checked against the English sheets** (`auction_item_catalogue.csv`, 355 rows; `auction_item_price_lookup.csv`, 111 rows). The sheets have no Chinese names or catalog ids, so the join was on the multiset of (grade, category, width, height, price):
  - **354/355 rows match exactly.** Grade totals (C32/B54/A101/S121/Z47) and category totals (Tactical 79, Industrial 78, Collectibles 57, Clothing 54, Jewelry 46, Audio-Visual 41) are identical. Matching on (grade, category, price) alone leaves zero rows unmatched on either side.
  - The only open row, `04-1` (Z, Collectibles & Commemorative, 1,300,000, dimensions clipped, noted as "likely 3x2"), corresponds to catalog id `4360059` (3×2, 1,300,000). This is the only unmatched catalog item, so the sheet's guess is **confirmed by elimination**.
  - The lookup sheet is internally consistent with the catalogue sheet (0 mismatches in candidate price sets or entry counts). One fix is needed there: merge the blank-dimension Z/Collectibles row into `Z,Collectibles & Commemorative,3,2` → 2 entries, candidates `1300000;1550000`.
  - All 6 English category labels in the sheets match the keys of `game_english.CATEGORIES` exactly (case-insensitive), so category OCR mapping and catalog categories line up.
  - Conclusion: the English client uses the same item set and prices as data version 3.4.0. **No catalog edits are required.** Catalog drift is ruled out as a bias source, so the valuation findings above (F1–F6) stand on their own.
- Keep this join as a regression test (`tests/test_catalog_english.py`) so a future game patch that changes prices or footprints fails loudly.

## 4. Remediation order (expected profit impact per effort)
**Change now (pure logic; no game mechanic involved):**
1. F1: sunk-cost cap (`min` added by the fork in `20400a5`; the original already subtracted costs).
2. F2 + F3: highest-value constraint and witness likelihood. These follow from what the clue text states.
3. F7: label non-sampled percentages as ranges.
4. F5, consistency part only: apply the same adjustment set in every path, behind one flag.

**Build the replay harness (§5), then decide from data:**
5. F4: keep, replace with a likelihood, or remove each red rule (show the 0-red case as a scenario meanwhile).
6. F5/F6: keep only the adjustments that win out-of-sample.
7. F8: calibrate `gross`, then rank net of cost.
8. F9–F11: settle compensation, packing and rounding from captures.

## 4a. Response to a second review (incorporated above)
A second agent made three objections. Each was checked against git history and the evidence:
- **F4, "may be an undocumented mechanic":** accepted in part. The rules are the original developer's, and source code can't disprove a mechanic. The logical gap in auto-zero (absence of a card is weak evidence, even if the mechanic holds) stands. The remediation is now staged and data-gated instead of "remove".
- **F5–F6, "adjustments may compensate for simulator deficiencies":** accepted for removal: nothing is removed without replay validation. Not accepted for the inconsistency: today the compensation, if real, is missing from every final bid.
- **F8, "gross must be verified first":** accepted. Net ranking now depends on calibrating `gross` first; until then the change is limited to not recommending clues whose gross is below cost.
- Unaffected: F1, F2, F3 and F7 depend on arithmetic and on the meaning of clue text, not on undocumented mechanics.

## 5. Verification harness to build first
The capture archive already stores frames and overlay state. Add a settlement replay that records (pre-bid samples, the displayed EV, reference, red-card events, actual total, settlement amounts). With about 50 settled games per room you can:
- measure mean signed error and the calibration of the hit percentage per estimation path;
- test F4, F6, F9, F10 and F11 directly;
- regression-test every remediation above.

## Reproduction scripts used
Headless runs (`pip install numpy highspy`): `final_quote` sunk-cost case; `final_value_weights` paired bias on `calculator-100000.npz`; in-sample calibration via `state_for(...)`+`comparable_price_samples`; catalog checks with plain `json`; English sheet join via `csv` + `collections.Counter` on (grade, category, w, h, price).
