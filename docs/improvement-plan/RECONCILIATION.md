# Benchmark reconciliation (2026-12-11)

**Describes:** `integration/evidence-ui` at `e93285c`, plus new scripts and results under `tools/solver_comparison/`. Research only. No production code changed.

**Why:** an independent Codex review of the solver comparison raised four discrepancies. All four hold up. This note covers what each one changes. PLAN.md has been revised to match.

Reproduce: `python -I tools/solver_comparison/reconcile.py`. Its output is saved in `tools/solver_comparison/results/reconcile_output.txt`.

## 1. Findings

### 1.1 The 68 "New Money" boards are Tycoon

Wuwang777 labels 68 of the 69 settled logs `tier: mid` (New Money). Every one of those 68 logs records three in-game signals that both codebases read as Tycoon:

| Signal in the log | Wuwang777 rule (`tier_rules.infer_tier_from_state`) | This fork's rule |
| --- | --- | --- |
| Final-bid step of 500,000 | Tycoon | `auction_policy.ROOM_STEPS`: 500,000 means a 100,000 entry; `auction_calculator.py:1326` |
| Shop clue price of 6,000 | 5,500 or more means Tycoon | `auction_calculator.py:1332`: 6,000 means a 100,000 entry |
| Bids not on the 250,000 grid, such as 4.1M | Tycoon | Opening offset of 100,000 for a 500,000 step (`auction_policy.py:12`) |

The one `vip` log also shows the 6,000 clue price. The `mid` label is the adapter's default: `exact_calc_engine.evaluate_exact_calc` falls back to the log's `tier` when its state has no bid step. The benchmark's replay state had no bid step, so **every engine was run with New Money priors** on what look like Tycoon boards. zzz-gavel was also given `新贵`.

**Confirmation:** Luke confirmed on 2026-12-12 that Rising Star's bid step is not +500,000, so these boards are not Rising Star. The only other room in these logs is Tycoon, so they are treated as Tycoon. Nobody directly observed the Tycoon step itself; that rests on both codebases' rules. The New Money results are kept only as a record of the old runs.

### 1.2 Board 173619 has an unreliable settlement record

- Before the final bid, its board showed 80 non-dashed cells, 18 items and a fully revealed Z worth 200,000. A clue said the box held 3 Z items.
- The settlement record holds 8 items, 41 cells and no Z, summing to 2,280,950. That is below the reference low of 3,162,450.
- The settlement reader fits items to the OCR'd box value. Here the fitted board cannot be the board that was auctioned.

So the earlier claim ("phantom Z on a misread board") had it backwards. The pre-auction board agrees with its clues. The settlement record is what fails. The true box value is unknown, and the board is excluded. A consistency check (the settled board must hold at least the cells and grades already visible) flags only this board among the 69.

### 1.3 Nine fork "intervals" were bounds, not distributions

On 9 of 65 boards the fork returned no sampled distribution. Its p10 and p90 were the board-and-clue bounds (`盘面与线索边界`), with upper ends from 11.8M to 134M. Each one "covered" the truth, which inflated the fork's (and Nerou2's) 80% coverage. Coverage is now reported only over probabilistic outputs. Bounds-only boards are counted separately.

### 1.4 Board 162126 was observed in round 3

Its `pre_auction` snapshot is round 3, `buy` stage, not the final bid. It is also the only `vip`-labelled log. It is excluded from the final-bid benchmark.

## 2. Revised real-board results

63 clean boards that every engine completed. The 4 boards with a whole-box per-cell average clue still fail in the adapter for the fork and Nerou2. "Coverage" counts probabilistic outputs only.

| Engine | Tycoon: MAE (median) | Bias | 80% coverage | As logged (New Money): MAE | Coverage |
| --- | --- | --- | --- | --- | --- |
| This fork | **17.9%** (16.0%) | +4.7% | 35/56 (63%); 7 bounds-only; 1 collapsed | 28.1% | 26/55 (47%) |
| Nerou2 | 20.0% (17.1%) | +4.1% | 33/54 (61%) | 27.3% | 26/55 |
| Wuwang777 port | 23.2% (19.1%) | +10.1% | 35/63 (56%) | 22.8% | 27/63 |
| zzz-gavel | 20.6% (16.6%) | −14.7% | 44/63 (70%) | 18.7% | 45/63 |

Paired differences under Tycoon, as mean difference in absolute percentage error with a 95% bootstrap CI:

- Fork minus gavel: −2.6 points, CI −7.4 to +2.2. The fork is better on 33 of 63 boards. **No significant difference.**
- Fork minus Wuwang777 port: −5.2 points, CI −9.2 to −1.2.
- Fork minus Nerou2: −2.1 points, CI −4.8 to +0.1. The two differ on only 8 boards, all on time-bounded paths.

Under the wrong room, the earlier picture reproduces: gavel ahead by 9.4 points, CI 2.8 to 17.2. **That gap came from the room mislabel.**

How the fork's sampler fared under Tycoon:

| Fork outcome | Boards | Fork MAE | gavel MAE |
| --- | --- | --- | --- |
| Bounds only | 7 | 16.3% | 17.3% |
| Collapsed (zero-width) | 1 | 0.0% | 10.2% |
| Grouped fallback | 28 | 17.6% | 23.8% |
| Normal sampler | 27 | 19.4% | 18.5% |

Collapses fall from 7 to 1. Grouped fallback rises from 21 to 28 boards, and on those boards the fork now beats gavel.

## 3. Revised synthetic results

Same 136 synthetic observations, with layouts from the excluded boards dropped. 67 per scenario.

| Engine | Sparse MAE, Tycoon | Rich MAE, Tycoon | Sparse MAE, as logged | Rich MAE, as logged |
| --- | --- | --- | --- | --- |
| This fork | 55.3% (bias about +50%) | 26.1% | 26.8% | 20.8% |
| Wuwang777 port | 41.7% | 21.5% | 26.2% | 16.9% |
| zzz-gavel | 28.0% | 22.0% | 37.4% | 19.8% |

With little evidence, the fork's Tycoon prior overestimates these boxes badly (median ratio 1.52). Its New Money prior happens to fit them better. zzz-gavel's Tycoon prior fits better than its New Money one. At the final bid, real boards are mostly revealed, so the prior matters less. That is why the fork does well on real boards and badly on sparse synthetic ones.

## 4. Claims that change

| Earlier claim | Status now |
| --- | --- |
| zzz-gavel beats the fork on real boards by 9.2 points | **Withdrawn.** With the Tycoon room, the fork is 2.6 points better, not significant. |
| 84–86% of the fork's extra error is sampler failure | **Withdrawn.** It was mostly a New Money prior on Tycoon boards. Collapses drop to 1 of 63. |
| The fork's bank caps Z at 1 and S at 10, against 1.2 Z and 9.4 S on real boards | **Wrong bank.** The Tycoon bank (`calculator-100000.npz`) has Z mean 1.5 (max 3) and S mean 9.9 (max 15), against real 1.24 and 9.5. Its clamps bind on only 3 boards (Z = 4) and 1 board (S = 16). Occupied cells (62 against 103) still differ, and the definitions have not been checked. |
| 50 of 65 New Money boards held a Z, which contradicts Luke | **Withdrawn.** The logs contain no confirmed New Money boards. 53 of 67 clean boards (likely Tycoon) hold a Z, which fits Luke's "more likely in Tycoon". |
| L held on 67 of 68 boards; the exception was a misread board | **Revised.** L held on 66 of 66 clean boards with a reference range. 173619 is excluded because its settlement record is inconsistent, so it says nothing about L. |
| U is not a box cap: truth > U on 8 of 68 | **Holds.** 8 of 66 clean boards. |
| 21 of 68 boxes exceed the 8M New Money tail point | **Not applicable.** These are Tycoon boards, where `USUAL_TOP` is 12M. 0 of 67 exceed 12M. |
| Fork 80% band covers about 54% | **Revised.** 63% of probabilistic outputs under Tycoon, 47% under the wrong room. |
| Fork estimator equals Nerou2's | **Holds on synthetic boards.** On real boards they differ on 8 of 63, all through time-bounded paths. |
| Wuwang777 port beats the fork on real boards | **Reversed under Tycoon.** The fork is 5.2 points better, CI −9.2 to −1.2. |

## 5. What is still uncertain

- **Room identity.** Ruled out as Rising Star by Luke (the step there is not +500,000). Tycoon is inferred, since Tycoon's +500,000 step was not directly observed.
- **Reference semantics.** L as a hard minimum holds on every clean board. Nobody has verified how the game computes L or U.
- **One player and two days.** There are no New Money boards at all, so nothing here measures New Money accuracy.
- **Time-bounded fallbacks.** Results move by a point or two between runs under CPU load.
