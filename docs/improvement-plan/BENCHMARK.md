# Solver reliability regression

The reference run uses the English evidence overlay from `integration/evidence-ui` at `db976f1` and the forecast changes in this checkout. The original [plan](PLAN.md) summarizes Claude's comparison. Its separate project-thread scripts and raw CSV were unavailable. These runs reconstruct the observations from the pinned source. They do not reproduce the other engines' scores.

## Run it

Use the solver environment with Python 3.13, NumPy 2.5.5 and HiGHS 1.16.1. Keep the outside checkout and output CSV outside this repository. The real run imports Python from the pinned checkout for input conversion.

```sh
git clone https://github.com/Wuwang777/zzz-auction.git ../auction-logs
git -C ../auction-logs checkout --detach e2a8569421df66367108d48831c44ceb4be84abc
python benchmark.py ../auction-logs ../real.csv --check
```

The runner verifies the log and adapter digests, checks the cohort size and writes one row per auction and path. It prints all-board raw metrics and separate evaluation metrics before and after calibration. `--check` fails on a change to the fitted margins or the ordered per-auction predictions, including failures, intervals and method. Timing is excluded from the fingerprint. For a proposed solver change, rerun without `--check`, compare the CSV files by key and path, inspect failures and update the recorded fingerprint only after reviewing the held-out metrics. Compute it with `python -c "import benchmark,csv,sys; print(benchmark.fingerprint(csv.DictReader(open(sys.argv[1],encoding='utf8'))))" ../real.csv`.

Additional evaluations use the same match-level split.

```sh
python benchmark.py ../auction-logs ../sparse.csv --variant sparse
python benchmark.py ../auction-logs ../rich.csv --variant rich
python benchmark.py path/to/gameplay/auctions.jsonl ../english.csv
python -m unittest discover -s tests
```

The English command replays input streams through the last final bid before settlement. It requires an itemized `settled_board` in the receipt, with `status=complete`, matching `box_value` and positive `items[].exact_value` summing to the displayed total. The logger retains these fields when supplied, plus the winner's expense if available. Existing English vision supplies a stable occupancy mask and receipt, but cannot identify every settlement item. Unverified receipts stay out of scoring. No verified English cohort was available.

## What the logs support

* **69 of 79** receipts pass the item-sum check. Use the pre-auction snapshot, text clues, role and recorded tier for inference. Settlement fields enter only scoring, except when explicitly constructing synthetic observations. The external adapter converts and reconciles evidence using this fork's model. It reconciled zero real snapshots. Direct use of this fork's grid API recovers the four average-price cases excluded in the comparison.
* Of 68 available reference ranges, eight settlements exceed the high. The high remains visible for diagnostic comparisons. Whole-box support, prior penalties, previews and simulations no longer use it as a ceiling. A repeated lower reading is retained across later drops within the auction. A shortfall below the low receives a positive weight that decays toward 0.2. Neither endpoint can override a verified total.
* **173619** has repeated lows of 3,162,450 and a settlement of 2,280,950. The eight catalog values sum to that settlement. Only 41 settled cells appear, versus 80 already visible beforehand. Two visible Z items are absent at settlement. Even the evidence-only model minimum is 3,223,000. This establishes inconsistent observations. The log cannot establish which capture was wrong, and the source reader can use box value to resolve ambiguous item matches. Retain the exception in evaluation. Do not enforce the low as an unconditional floor.
* The plan's room premise is questionable. All 68 complete logs marked `mid` have a last recorded bid step of 500,000 and shop prices including 6,000. Both signal Tycoon in this app. Recorded predictions also say `vip`. We preserved the recorded tier for this comparison and deferred room-bank and tail refits.
* The data come from one player. Only one verified auction is from December 7. Splitting by the first SHA-256 byte of match ID (below 128 for calibration) gives 36 calibration and 33 evaluation auctions. All versions of one auction stay together. Evaluation labels never enter the fit. This is a regression set used during development, so a fresh player/session cohort is still needed for independent validation.

## Protocol

The live path uses the seeded main sampler, feasible grouping and quick estimate, in that order. The bank path probes comparable warehouse regression on the same snapshots. Both use exact/grid answers when available. Runtime includes conversion and solve, excludes file loading, and averages all attempts. The bank runs second and can reuse cached bounds. Measurements used Linux, two CPU cores and one BLAS thread per run.

Offline evaluation replaces the live clock with up to 48 seeded batches, 6,000 sampler checks and four grouped profiles with a one-node, first-improving-solution HiGHS budget per profile. This applies equally to the baseline and changes. Live deadlines are unchanged. Claude's eight-second adapter and this work budget can return different answers. The 65 non-grid boards here give baseline MAPE 25.81% and 53.85% raw coverage, compared with the plan's 29.7% and 54%.

Signed bias is mean percentage error, positive for overestimates. MAPE and MdAPE are the mean and median of absolute percentage errors. Coverage is inclusive. Width is mean upper minus lower, in millions of coins below. Failure means no usable point and interval, divided by all attempts. Errors and coverage use available predictions. Rough answers count as fallbacks and retain no hit probability. Raw quick answers use feasible limits, as do grouped answers after the reliability change. **Those broad limits are not 80% intervals.** Their coverage must be read alongside width and fallback count.

## Real results

Held-out live forecasts on the same 33 auctions. The broad retry experiment changed the hidden pool for all boards. Its errors rose and we discarded it. The targeted version changes the pool only during a weak-sample retry.

| Change | MAPE % | MdAPE % | Bias % | Coverage % | Width M | Mean s | Failure % | Collapsed | Fallback |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Baseline | 28.68 | 17.96 | +5.92 | 48.48 | 11.095 | 1.457 | 0 | 2 | 17 |
| Reference handling | 28.68 | 17.96 | +5.92 | 48.48 | 11.095 | 1.443 | 0 | 2 | 17 |
| Broad retry, discarded | 31.70 | 25.25 | +9.36 | 69.70 | 23.312 | 1.736 | 0 | 0 | 15 |
| Broad retry with calibration, discarded | 31.70 | 25.25 | +9.36 | 84.85 | 5.995 | 1.736 | 0 | 0 | 15 |
| Targeted retry, raw | 26.92 | 17.61 | +6.17 | 84.85 | 29.317 | 1.720 | 0 | 0 | 21 |
| Targeted retry with calibration | 26.92 | 17.61 | +6.17 | 87.88 | 5.717 | 1.720 | 0 | 0 | 21 |

Of the 33 evaluation boards, five improved, four worsened and 24 had unchanged point errors. The MAPE change was −1.77 percentage points. A descriptive 95% paired bootstrap interval spans −5.76 to +1.49 points (20,000 resamples of the sorted auction-level differences with NumPy seed 53073). This small sample does not establish a general improvement in point accuracy.

Across all 69 boards, raw MAPE fell from 24.37% to 24.11%, median from 17.35% to 16.47%, and bias moved from −0.24% to −0.26%. Mean runtime rose from 1.66 to 1.94 seconds. Both runs produced 69 answers. Non-exact collapses fell from three to zero, while fallback use rose from 39 to 46 (35 grouped and 11 quick). The plan's accuracy and fallback targets remain open.

The bank had usable answers on 26 of 33 evaluation auctions. Its failures are reported even where the live path succeeded.

| Bank change | MAPE % | MdAPE % | Bias % | Coverage % | Width M | Mean s | Failure % |
|---|---:|---:|---:|---:|---:|---:|---:|
| Baseline | 29.76 | 21.25 | −1.89 | 42.31 | 2.279 | 0.023 | 21.21 |
| Reference handling, unchanged by live retries | 29.83 | 21.74 | −0.15 | 46.15 | 2.396 | 0.023 | 21.21 |
| Calibrated final-snapshot probe | 29.83 | 21.74 | −0.15 | 84.62 | 6.209 | 0.023 | 21.21 |

## Reliability and interval interpretation

Require eight positive draws, layout ESS of four, and distinct p10 and p90 both by price mass and after display rounding. Withhold weak intermediate results. For weak accepted draws the retry restarts with a flatter catalog prior, removes impossible hidden identities and retains exact constraints. A known item count informs a mixture proposal over occupied area with importance correction. If no reliable distribution emerges, report a rough estimate without simulated probabilities. With no accepted draws, proceed directly to the grouped solver. No secondary estimator runs.

Seven of 14 retries recovered a distribution. On the three previously collapsed boards the resulting layout ESS was 24.0 (002725), 68.0 (134600) and 7.3 (151359). The first two lost 359 and 191 layout proposals at final compatibility checks. The third lost 44 there, 21 at clue matching and two at identity sampling. The CSV includes rejection counters, retry level, accepted draws, ESS and fallback reason.

Split conformal margins use sorted residual rank `ceil(0.8 × (n + 1))` with at least eight examples. For the sampled and bank paths use the positive distance outside the raw p10–p90 band. For rough points use absolute error. Fit only calibration rows. Clip reported intervals to evidence bounds, never to the game reference. Do not change the point, outcome weights or exact/grid answers. Final-bid margins in coins are 2,109,150 for sampled bands (8 examples), 3,636,621 for rough points (25) and 3,004,948 for the bank probe. The last is evaluated offline only. Final-bid observations cannot calibrate round-one prices or clue utility. Early rounds and visibility strata need more data.

On held-out boards, sampled coverage moved from 7/11 to 10/11. Rough point intervals covered 18/21, and the exact answer matched. Overall coverage of 29/33 is one board above the 75–85% target. Avoid tuning the margins against these outcomes.

## Synthetic stress checks

Each of the 68 complete `mid` settlements yields two deterministic observations. Sparse reveals 30% of items with grade and category plus C count and B cells. Rich reveals 60% plus B count, A cells and S value. Each variant fits its own corrections on 36 layouts and evaluates the remaining 32. The same match can never cross the split. These are diagnostic fits only. All 136 live forecasts returned estimates without a collapsed band. The sparse rough group had only six calibration observations so its single evaluation fallback kept the wide feasible limits.

| Evaluation | MAPE % | MdAPE % | Bias % | Raw → calibrated coverage % | Raw → calibrated width M | Mean s | Failure % |
|---|---:|---:|---:|---:|---:|---:|---:|
| Sparse live | 33.22 | 29.71 | +13.90 | 65.63 → 90.63 | 8.176 → 11.984 | 2.003 | 0 |
| Rich live | 28.52 | 17.74 | +17.96 | 75.00 → 84.38 | 47.489 → 4.123 | 1.122 | 0 |
| Sparse bank | 31.19 | 30.88 | −26.56 | 51.61 → 87.10 | 2.799 → 8.181 | 0.009 | 3.13 |
| Rich bank | 16.92 | 14.72 | +6.42 | 46.88 → 90.63 | 1.909 → 3.563 | 0.009 | 0 |

A second real run matched the full prediction fingerprint. The bank support guard was also checked independently against all 205 real and synthetic observations. It changed no predictions or failures in this sample. The stable, timed live feed, English OCR and Windows HDR pipeline still need gameplay validation.
