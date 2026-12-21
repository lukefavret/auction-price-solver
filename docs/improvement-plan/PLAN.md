# Improvement plan: estimator reliability and calibration (2026-12-11)

**Describes:** `integration/evidence-ui` at `23d7da9`. Docs only. No code changed.

> **Revised 2026-12-11 after review (see `RECONCILIATION.md`).** The benchmark boards are Tycoon, not New Money (Luke confirmed the +500,000 step rules out Rising Star), and every engine had been run with New Money priors. Two boards were excluded, and bounds-only outputs no longer count toward coverage. With the Tycoon room, the fork is not behind zzz-gavel on real boards. Sections 1, P1.1, P1.2, P1.4 and the order of work below have been revised to match.

**Sources:**

- `docs/inference-hardening/REPORT.md`: the earlier hardening work.
- A comparison of this fork with three other solvers, run on 2026-12-11:
  - Nerou2/auction-price-solver (upstream) at `06f729c`.
  - Wuwang777/zzz-auction at `e2a8569`.
  - JohnathanT55/zzz-gavel at `738748f`.

  The full comparison is a Claude doc shared in the project thread. The scripts and raw results are in `tools/solver_comparison/`. The numbers below come from `reconcile.py`.

**Game facts from Luke:**

- The reference low (L), when the game shows one, is a hard minimum.
- L only moves up.
- The reference high (U) is a guess.
- Z items are uncommon but possible in New Money (English: Rising Star), and more likely, but not guaranteed, in Tycoon.

## 1. What the evidence says

### 1.1 Benchmark set

Wuwang777's repo ships 79 real match logs from Dec 7 and 8, all from one player.

- 69 of them have a settlement board whose recognized items sum exactly to the box value the game displays. That box value is the ground truth.
- Each log also records the board, the clue texts and the reference range seen before the final bid.
- 68 of the 69 are labelled New Money (`tier: mid`), but every one of them shows a 500,000 final-bid step and 6,000 shop clues. By both Wuwang777's and this fork's own rules, those mean Tycoon. Luke confirmed on 2026-12-12 that Rising Star's bid step is not +500,000, so these boards are not Rising Star. The only other room in these logs is Tycoon, so they are treated as Tycoon. Nobody directly observed the Tycoon step itself; that rests on both codebases' rules.
- Two boards are excluded. 173619's settlement record contradicts its pre-auction board. 162126 was captured in round 3, not at the final bid. That leaves 67 clean boards, 63 of which every engine completed.

The harness replays each board through Wuwang777's adapter (`exact_calc_engine.evaluate_exact_calc`). For each run it swaps in one engine's `calculator_*` modules. Every run gets an 8 s solve budget. The room is forced with `TIER=vip`, because the replay state carries no bid step and the adapter would otherwise fall back to the `mid` label.

zzz-gavel's `engine.estimate` gets the same blocks, parsed clues, dark-cell count and reference range.

There is also a synthetic set: 136 observations built from the real settled layouts, two per layout.

- **Sparse:** 30% of items shown, plus C-count and B-cells clues.
- **Rich:** 60% of items shown, plus B-count, A-cells and S-total clues.

### 1.2 Results

MAE means mean absolute percentage error. "80% band" means the share of boards where the truth fell between p10 and p90. It counts only probabilistic outputs; the fork's bounds-only fallbacks are left out of it. All runs use the Tycoon room.

| Engine | Real (63 boards) MAE | Real 80% band | Synthetic sparse MAE | Synthetic rich MAE | Synthetic 80% band (sparse, rich) |
| --- | --- | --- | --- | --- | --- |
| This fork | 17.9% | 63% (35/56) | 55.3% | 26.1% | 42%, 60% |
| Nerou2 | 20.0% | 61% (33/54) | 55.3% | 26.0% | 42%, 60% |
| Wuwang777 port | 23.2% | 56% | 41.7% | 21.5% | 60%, 52% |
| zzz-gavel | 20.6% | 70% | 28.0% | 22.0% | 91%, 84% |

Under the logged New Money room (wrong, kept as a sensitivity check), the real-board MAEs were 28.1%, 27.3%, 22.8% and 18.7%. The baselines in the earlier version were computed over the mislabelled set and are dropped.

### 1.3 Fork against zzz-gavel on real boards

With the Tycoon room, the fork's error is 2.6 points lower than zzz-gavel's (95% CI −7.4 to +2.2). That is no significant difference. The earlier 9-point gavel lead came from running every engine with New Money priors.

| Fork outcome (Tycoon) | Boards | Fork MAE | gavel MAE |
| --- | --- | --- | --- |
| Bounds only, no distribution | 7 | 16.3% | 17.3% |
| Collapsed, zero-width range | 1 | 0.0% | 10.2% |
| Grouped fallback (`calculator_groups`) | 28 | 17.6% | 23.8% |
| Normal sampler result | 27 | 19.4% | 18.5% |

On sparse synthetic boards the picture flips. The fork's Tycoon prior overestimates by about 50% when little is visible, and zzz-gavel is far better there (28.0% against 55.3%).

## 2. Prioritized plan

Each item gives its evidence, a lesson from zzz-gavel or another repo where one applies, and a done-when test. Measure every change on the backtest in P0 before it ships.

### P0. Build the real-data backtest into this repo

**Evidence.**

- The fork has no real ground truth. Its banks (`calculator-*.npz`) are synthetic.
- Every defect in P1 below was found only by running real settled boards through the estimator.

**Do.**

1. Record the settled box value and the recognized settlement board per auction.
   - Extend `gameplay_log.py` and `session_replay.py` streams. Settlement screens are already captured.
   - Wuwang777's `settlement_board.py` reads each item and accepts the read only when the item values sum exactly to the box value. Adopt that check; it makes the box value trustworthy as a label.
2. Add a backtest command. It replays each stored stream up to the final bid with seeded, deadline-free forecasts. It reports:
   - MAE and median error.
   - Bias.
   - Coverage of the 10–90% band.
   - Collapsed-result count.
   - Fallback count.
   - Per-board CSV.
3. Until English logs exist, run the same metrics on Wuwang777's 69 boards through the comparison harness. Keep that data outside the repo.
4. Report every fitted change out of sample. P1.2 rebuilds priors and P2.1 fits a spread correction on the same boards the backtest scores, so in-sample numbers will flatter them. Split by day (the logs cover Dec 7 and Dec 8) or use k-fold cross-validation, and keep a held-out set that no fit touches.

**Done when.** One command produces the table in 1.2 for the current code from stored streams.

### P1.1. The sampler must never collapse or silently fall back

**Evidence.**

- *Revised:* under the correct Tycoon room, only 1 of 63 real boards collapses. The figures below were measured with New Money priors and overstate the problem. The fallback is still common (28 boards plus 7 bounds-only), so this item stays, at lower priority.
- With New Money priors, seven of 65 real boards gave p10 = p90. Errors on those were +142%, +94%, +44%, +7%, −3%, −37% and 0%.
- Instrumenting `calculator_live.solve_board` showed what happened on the collapsed boards:
  - It ran 5 to 47 batches and ended at layout ESS 1.0.
  - Five boards kept only 1 or 2 draws in total.
- With a 30 s budget, 1 of 7 recovered, so time is not the cause.
- `partial_trials` already fixes the visible footprints (`anchors`, `conditional=True`) and fills only the remaining free region (`free=board^fixed`, `calculator_trials.py:668-676,794-800`). So the support is lost at a later stage: row-profile proposal, area and count bounds, clue matching, or item-identity sampling. Which stage is not yet known.
- On 22 more boards the grouped fallback ran. It gives equal-weight scenarios and its result depends on time.
- With New Money priors, these collapsed and fallback boards accounted for most of the fork's extra error over zzz-gavel. With Tycoon priors, the fork beats gavel on the fallback boards.

**Lesson from zzz-gavel.** `engine.estimate` (`catalog/engine.py`) draws 20,000 whole boxes and weights them by clue fit. If the effective sample size is below 400, it widens tolerances by 2.5 times per level, up to 5 levels, and records the level. It always returns a usable spread and says when it relaxed.

Adopt the never-collapse behaviour, not the soft treatment of exact clues. Exact facts stay hard in the fork.

**Do.**

1. Before publishing, require at least a minimum number of accepted draws and a minimum layout ESS. Candidates: 8 and 4. Tune them on the backtest.
2. Below the threshold, escalate in this order:
   1. Add rejection-stage diagnostics to `partial_trials` and `sample_board`: count proposals lost at profile, area and count bounds, clue matching and identity sampling, and log them with the forecast. Run them on the 7 collapsed boards to find the stage that loses support, then fix that stage's proposal.
   2. Run a tempered pass: keep exact facts hard, and soften only the prior-shape terms (catalog weight, bottom-empty and tail weights) until the ESS target is met. Report the temper level, as gavel reports `relax_level`.
   3. Only then use the grouped fallback. Label it as a rough estimate, with a wide band.
3. Never display a zero-width range unless the facts determine the total exactly (`线索已确定`).

**Done when.**

- Zero collapsed results on the 63 real and 134 synthetic boards.
- Fallback and bounds-only count halved.
- Real MAE no worse than 17.9% (Tycoon).

### P1.2. Fix the Tycoon prior for sparse evidence; refit both rooms from real boxes

**Revised evidence.** The benchmark boards are Tycoon. Against the Tycoon bank (`calculator-100000.npz`), counts fit well: Z mean 1.5 (max 3) against 1.24 real, S mean 9.9 (max 15) against 9.5. The clamps bind on only 3 boards (4 Z) and 1 board (16 S). Occupied cells still differ, 62 against 103, and the two definitions have not been compared. The new problem is the item mix the live sampler draws for Tycoon. On sparse synthetic boards it overestimates the box by a median factor of 1.52, and MAE is 55.3%, against 28.0% for zzz-gavel.

**Earlier evidence, now withdrawn.** The table below compared the New Money bank with these Tycoon boards, so it measures the room mislabel, not a New Money defect. On the 68 boards labelled New Money:

| Per box | Fork bank (`calculator-50000.npz`) | Real |
| --- | --- | --- |
| Z items | mean 0.5, max 1 | mean 1.2, max 4; 2 or more on 18 of 65 |
| S items | mean 5.9, max 10 | mean 9.4; above 10 on 23 of 65 |
| Occupied cells | 60 | 102 |
| A, S and Z share of items | 46% | 70% |
| 6-cell and larger share of A items | 3% | 21% |

- `calculator_rooms.py` has `ROOMS={50000:('新贵场',(2,10),(0,1)),100000:('富豪场',(5,15),(0,3))}`.
- `room_count_limits` (`calculator_model.py:148`) clamps the S and Z counts into those ranges unless a clue rules the range out. Example: on board 002725 it forced exactly 1 Z when the box held 2.
- The clamp feeds `situation()` (round-1 prior and clue valuation), `comparable_price_samples`, the legacy simulation, and bank selection (`sample_key`).
- Fork MAE on 2-Z boards was 33.6%, against 17.9% for zzz-gavel.

Luke reports that Z is uncommon in Rising Star. The logs do not contradict that: they contain no confirmed New Money boards. 53 of 67 clean, likely Tycoon, boards hold a Z, which fits Luke's "more likely in Tycoon".

**Lesson from zzz-gavel.** Priors per room live in `priors.json`. The prior covers item counts by grade and a cell range (96–120). Settlement learning updates it with an exponential moving average. The specific numbers are also off (Z 2.5, S 7), so take the mechanism, not the values.

**Do.**

1. Find why the Tycoon live sampler (`catalog_weights(100000)` and the free-region fill) overshoots on sparse boards. Score it on the sparse synthetic set.
2. Rebuild the 100,000 bank's item and size mix from these 67 Tycoon boards, scored out of sample. New Money needs its own logs; there are none here.
3. Make the Z and S clamps in `room_count_limits` soft. They rarely bind in Tycoon, but they bind hard when the room is misidentified.
4. Store the per-room prior summary in a reviewable file. Update it from settlement logs, keeping a held-out check against the backtest so learning cannot drift unnoticed.

**Done when.**

- Sparse synthetic Tycoon MAE at or below zzz-gavel's (28%) with bias within ±10%.
- Real-board MAE no worse than 17.9%.

### P1.3. Reference range: L is a hard, monotone minimum; U is advisory only

**Evidence.**

- On all 66 clean boards with a reference range, the settled value was at least L. Board 173619 had looked like an exception, but its settlement record contradicts its own pre-auction board (41 cells and no Z settled, against 80 visible cells and a revealed Z), so it is excluded. It says nothing about L.
- Across 79 matches with repeated reads, every drop in L was an OCR truncation, for example 5,386,450 read as 5,386.
- U decreased in 66 matches.
- The settled value exceeded U in 8 of 66 clean boards.
- `23d7da9` already labels the reference as advisory in the display and reports forecast weight inside it. Several model paths still treat U as a box cap:
  - `calculator_model.py:968-975`: `situation()` down-weights whole-box analogs outside [L, U] to 0.2. This affects the round-1 prior and clue valuation.
  - `calculator_model.py:1459`: `simulate_board` keeps only values in [L, U] for turn < 2.
  - `calculator_model.py:1553`: `simulate_board` drops values above U for turn < 2.
  - `calculator_model.py:1427-1431`: `board_hit_estimate` narrows the feasible support to [L, U].
  - `calculator_model.py:1651-1662`: `valuation` clips the displayed band to [L, U].
  - `calculator_model.py:1699-1714`: `_valuation` intersects the proven limits with [L, U].
  - `auction_calculator.py:168-169`: `initial_hit` rejects an estimate whose proven lower bound exceeds U.
  - `auction_calculator.py:1834-1838`: when no sampled distribution exists, the displayed interval is clipped to [L, U] and captioned `按游戏参考暂估`.

**Lesson from zzz-gavel.**

- It treats [L, U] as the summed catalog min and max of the revealed blocks. It constrains only the revealed total with [L, U] and uses L alone as a whole-box floor (`engine.py:_weights`).
- Its formula reproduced the logged range within 2% on only 7 of 68 boards, so do not copy the formula. Copy the principle: L bounds the box from below, U says nothing about the hidden part.

**Do.**

1. Keep L as a running maximum across reads within an auction. A read that lowers L is an OCR error: drop it and log it.
2. Use L as a hard lower bound on the whole box in every estimator path.
3. Remove U from whole-box logic in every place above. Keep showing U as advisory.

**Done when.** No code path filters or penalizes whole-box values above U. Unit tests cover an L read that drops, and a board whose feasible totals lie above U, which must keep that support in every path above. Backtest MAE does not regress.

### P1.4. Check the tail penalty once room-correct data exists (downgraded)

**Revised evidence.**

- `tail_weight` (`calculator_rooms.py`) down-weights totals above `USUAL_TOP` with a squared decay. That is 8M for New Money and 12M for Tycoon.
- The earlier finding, 21 of 68 boxes above 8M, compared Tycoon boxes with the New Money threshold. None of the 67 clean Tycoon boxes exceeds 12M.
- There is no New Money data to test the 8M threshold.

**Do.** Leave it. Recheck when New Money logs exist.

### P2.1. Calibrated bands

**Evidence.**

- Counting only probabilistic outputs, the 10–90% band held the truth 63% of the time on real boards (Tycoon). On synthetic boards it was 42% sparse and 60% rich. The earlier 54% counted 9 bounds-only results as hits.
- zzz-gavel reaches 70% on real boards and 84–91% on synthetic ones. Its wider spread comes from soft tolerances and its Dirichlet concentration (10–12).
- Bands feed the final-bid cap, the conservative quote and the clue ceiling.

**Do.**

1. After P1.1 and P1.2, measure coverage again. Collapses alone explain part of the gap.
2. If coverage is still below 75%, fit a spread correction on backtest residuals, stratified by round and visible fraction. Apply it to reported quantiles, never to hard facts.
3. Calibrate each prediction path separately. Displayed quantiles come from the live sampler (`calculator_live.sample_board`). Clue recommendations and the round-1 prior come from the bank regression (`situation()`, `decision_paths`). Correcting one leaves the other uncalibrated, so the backtest must log and score both.

**Done when.** Coverage is between 75% and 85% on real and synthetic boards, for both paths, measured out of sample (see P0).

### P2.2. Fast cross-check estimator

**Evidence.**

- zzz-gavel runs in 0.3 s per board, against a median of 4 s for the fork under the same load.
- On the sparse synthetic Tycoon boards, where the fork's prior overshoots, zzz-gavel's MAE was 28.0% against 55.3%.

**Lesson from zzz-gavel.** Its whole-box Monte Carlo is about 300 lines of numpy and needs no packing geometry.

**Do.** Run a reimplementation alongside the main sampler. Warn when the two means differ by more than one band width. Log both on every forecast for the backtest.

### P2.3. Ablate Wuwang777's engine changes

**Evidence.**

- *Revised:* with the Tycoon room, the fork beats Wuwang777's port on real boards by 5.2 points (CI 1.2 to 9.2). The port is better on synthetic boards (41.7% against 55.3% sparse, 21.5% against 26.1% rich). The earlier real-board advantage for the port came from the room mislabel.
- Its changes are undocumented. Visible candidates:
  - A table-budget fallback (`table_budgets` and `表格预算粗估` in `calc_exact/calculator_live.py`).
  - A one-remaining-item candidate table (`剩余一件候选表`).
  - Wider use of `tail_weight`. This conflicts with P1.4, so test it last.
  - `current_distribution(..., limits, effective)`, which blends hit probability with a baseline.

**Do.** Port each change behind a flag, one at a time, and keep only what improves the backtest. The authors accept forks.

### P3.1. Check the rival model against real hammer prices

**Evidence.**

- Across 79 real auctions, the hammer price was a median 1.09 times the box value.
- The winner overpaid in 61% of auctions.
- The clue ceiling's rival thresholds come from synthetic-bank quantiles (REPORT, "Clue ceiling assumptions").

**Do.** Log hammer prices and settled values in P0. Compare the synthetic rival thresholds with real hammer-to-value ratios before relying on the clue ceiling.

### P3.2. Carried over from the hardening report

- **F9 is still unverified.** Wuwang777's logs carry a `rebate` equal to 0.25 × (hammer − box), but `vision/merge.py:585` computes it rather than reading it from the game. F1 remains gated on F9. Read the loser payout from the settlement screen in P0.
- **The clue-auction increment is assumed to be 100.** Read it from the game.
- **Live versus replay sampling differences.** P1.1 reduces these, because fewer boards depend on time-bounded fallbacks.
- The low layout ESS on sparse boards (REPORT) is the same mechanism as P1.1. Close it with P1.1.

## 3. What not to adopt

- **zzz-gavel's soft treatment of exact clues.** It needed relaxation on 36 of 63 real boards, so exact counts and totals were bent. Temper only the prior-shape terms (P1.1).
- **zzz-gavel's lack of packing geometry.** With New Money priors it scored 37.4% on sparse synthetic boards. Its Tycoon prior hides this (28.0%).
- **Auto-click, virtual gamepad, auto-loop, LLM and MCP control** from zzz-gavel and Wuwang777. They add account risk and do nothing for accuracy.
- **Wuwang777's 8M tail tilt** without a backtest win (P1.4).

## 4. Order of work

1. P0: the backtest. Everything after this is measured against it. Its replay state must carry the room evidence (bid step, clue prices), and it must report results by room.
2. P1.3: the reference fix. It is small and low risk.
3. P1.2: the Tycoon prior on sparse evidence. This is now the largest measured error source.
4. P1.1: the fallback and bounds-only paths. Collapses are rare with the correct room.
5. P1.4: only once New Money data exists.
6. P2.1: calibration. Measure coverage first, then fix what remains.
7. P2.2 and P2.3: the cross-check engine and the Wuwang ablation.
8. P3: rival model, F9 and the clue increment, as real logs accumulate.

## 5. Caveats

- The benchmark uses one player's logs from two days. All clean boards are Tycoon: Luke ruled out Rising Star from the +500,000 step. There is no New Money data.
- Inputs came from Wuwang777's vision and adapter, not this fork's evidence builder.
- Four real boards with a whole-box per-cell average clue failed in the adapter for this fork, because of a signature mismatch, and were excluded from paired comparisons.
- zzz-gavel ran without its box-total prior and without role-skill facts.
- All numbers in section 1 are from fixed engines, not fits, so they are not in-sample. Fitted changes must be scored out of sample (P0 step 4).
- Treat the numbers as directional until P0 reproduces them on English logs.
