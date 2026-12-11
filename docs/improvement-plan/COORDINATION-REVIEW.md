# Planning handoff for PR #3 and solver reliability

**11 December 2026 · Review of [PR #3](https://github.com/lukefavret/auction-price-solver/pull/3) · Base `db976f1` → Claude tip `57cda56` → integration merge `e93285c`**

**Accepted direction.** Keep the comparison as a historical reference. Give the regression runner and evidence checks priority. Hold the room-specific bank rebuild, 8M tail refit, unconditional reference floor and secondary estimator. The historical comparison supports investigating sampling failures. It cannot identify the correct room priors or prove why one model performs better.

## What landed

The three commits add the scripts and raw JSON/JSONL results in `tools/solver_comparison/` and update `HANDOFF.md` and `docs/improvement-plan/PLAN.md`. The merge tree matches Claude's tip. No application modules or tests changed. The reliability changes and fixed-work benchmark are committed on `codex/solver-reliability` in `7bf3812`, with the initial review in `1fda809`. This branch builds on the PR #3 merge. Its pre-merge safeguards confine empirical calibration to an explicit offline experiment and recover from a stale high OCR reading after four matching lower readings. Settings-only refreshes cannot advance recovery. See the [protocol and English annotation workflow](BENCHMARK.md).

The fixes include disjoint fallback groups, normalized import paths, safer fetch failure handling and improved handling of fully revealed items, dashed outlines and category or grade reveals in Gavel. The refreshed Gavel results supersede the original 21.8% real MAPE.

## Decisions that need correcting

1. **P0 · Resolve the room labels before fitting P1.2 or P1.4.** `PLAN.md:30,133–155,195–200` describes 68 New Money auctions. Every one of the 68 complete logs tagged `mid` has a final step of 500,000, a shop offer of 6,000 and a logged prediction tier of `vip`. Both the app (`auction_calculator.py:1326–1333`) and the external tier rules associate those signals with Tycoon. The replay drops the step and shop evidence and passes the recorded tag (`bench.py:35–43`, `gavel_bench.py:46`). The 21/68 totals above 8M are real observations, but assigning them to Rising Star is unsupported. Preserve the legacy tags for reproducibility. Record raw tier, inferred tier and underlying signals separately. Require a verified room cohort before tuning either bank.

2. **P0 · Separate the auction stages.** `bench.py:32–34` always returns round four. Match `162126` is a round-three purchase snapshot with no final-bid trace. Report 69 verified settlements, 68 final snapshots, 65 paired successes and 64 paired final snapshots. Keep the purchase case as a separate replay test. On the 64 paired finals, fork and Gavel MAPE are 29.91% and 20.26%. In the local runner this case was in evaluation, so excluding it leaves calibration unchanged. The final-only branch results appear below.

3. **P1.3 · Keep both reference endpoints subordinate to evidence.** Eight of 68 ranged settlements exceed U. Remove whole-box caps and penalties based on U. On `173619` the trace contains 15 readings of L = 3,162,450. Eight item values sum to the displayed 2,280,950. The prior board shows 80 cells and two Z items, while settlement shows 41 cells and no Z. The mismatch cannot establish which observation failed. Keep the case flagged and scored. Require source-frame verification before enforcing L. Excluding this case alone yields 27.86% versus 18.88% MAPE on the remaining 64 pairs.

4. **P1.1 / P2.1 · Separate solver health from interval quality.** The fork's 35/65 coverage includes nine quick estimates whose feasible limits all covered, averaging 57.40M coins wide. The remaining 56 cover 26/56 (46.43%) with mean width 2.27M. The adapter returns limits in the quantile fields when samples are absent (`exact_calc_engine.py:471–480`). Record the interval type, fallback reason, positive draw count, layout ESS and sample ESS independently. A zero-width forecast can be justified by exact facts. Test that case separately.

   Seven fork real intervals have zero width. Six are sampler cases and one is grouped. On `145927`, the saved ESS is 256, the diagnostic layout ESS is unavailable and the estimate equals settlement. The sparse synthetic case `151036` has ESS 32 and a zero-width miss. A single ESS threshold misses this failure. The collapsed and other grouped rows contribute about 68% of the observed error gap. The partition alone cannot establish causation.

5. **P0 · Make new runs self-contained.** `bench.py:26` appends to existing outputs. `an.py` counts duplicate lines and `pair.py:7–16` silently keeps the last row by filename. The README recipe omits the no-reference run that `pair.py real` requires. Copying files into the tracked results can silently mix runs. Use a fresh results directory and a run manifest. Fail on duplicate IDs, wrong input digests, inconsistent truth or missing expected rows. Keep the no-reference ablation separate. Validate positive receipt sums before scoring. Count every unsuccessful attempt.

6. **P0 · Document remaining evidence differences.** The Gavel adapter preserves 113 fully revealed items but still drops unrecognized text (`gavel_bench.py:35–43`). On `002215` the fork adapter receives the correct total of 28 items, while Gavel parses the clue as unknown. On `142250` the fork parser interprets a noisy grade clue as a Z outline reveal and Gavel does not. Log normalized evidence and dropped clues. Removing both examples leaves 30.04% versus 20.48% MAPE on 63 pairs. The ranking survives this check.

## Verified historical scores

Error, bias, coverage and width use the same 65 completed real matches. Bias is mean signed percentage error. Width is mean high minus low in millions of coins. Times are the published mean seconds across all 69 attempts, including failed attempts. Gavel times only its primary estimate. Adapter timings include conversion and quoting, so avoid direct speed claims.

| Engine | Mean APE | Median APE | Bias | Coverage | Width M | Seconds | Failures |
|---|---:|---:|---:|---:|---:|---:|---:|
| Fork | 29.67% | 21.31% | +2.46% | 53.85% | 9.90 | 4.31 | 4/69 (5.80%) |
| Nerou2 | 29.57% | 21.46% | +1.60% | 52.31% | 9.84 | 4.28 | 4/69 (5.80%) |
| Wuwang777 | 23.71% | 21.84% | −1.81% | 41.54% | 2.14 | 5.02 | 0/69 |
| Gavel | 20.45% | 16.02% | −8.45% | 69.23% | 3.48 | 0.29 | 0/69 |

The fork–Gavel mean paired gap is 9.22 percentage points, with the supplied bootstrap interval of 2.9 to 15.7 points. On synthetic sparse and rich inputs the fork scores 27.28% and 20.61%, versus Gavel at 41.92% and 22.16%. Keep the secondary engine deferred.

**Update the plan.** In `PLAN.md:185,265`, replace 7/68 with **16/68** where both revealed endpoints are within 2% of the respective logged endpoints, and 42/69 with **40/69** for Gavel relaxation above zero. The previous counts match the pre-fix JSON in `302b761`. Replace the stale project-thread path with `tools/solver_comparison/results/`.

## Reliability branch and default behavior

The branch runner uses a fixed work budget, direct grid handling and a stable auction-level split. The archived adapter uses an eight-second clock and fails on four grid cases (`003910`, `141656`, `151823`, `180356`). Only 22/65 baseline point estimates match exactly across protocols. Neither sparse nor rich masks match the archive on any of the 68 layouts per variant. Do not attribute the difference between the historical and local baselines to a solver change.

The fixed split has 36 calibration and 33 evaluation auctions. Removing the single purchase-stage evaluation gives the following **32 final-bid evaluations** from the same saved predictions. No margins were refitted.

| Branch run | Mean APE | Median APE | Bias | Coverage | Width M | Mean seconds | Failures |
|---|---:|---:|---:|---:|---:|---:|---:|
| Fixed-work baseline | 29.51% | 18.24% | +6.03% | 46.88% | 11.43 | 1.40 | 0/32 |
| Targeted retry, raw default | 27.69% | 18.09% | +6.29% | 84.38% | 29.27 | 1.66 | 0/32 |
| Offline calibration experiment | 27.69% | 18.09% | +6.29% | 87.50% | 5.76 | 1.66 | 0/32 |

Raw coverage includes broad feasible bounds on rough estimates. Do not interpret it as calibrated probability coverage. The overlay always uses raw bid inputs. Across all 69, non-exact collapses fell from three to zero while rough estimates rose from 39 to 46. The accuracy, fallback and 75–85% calibration targets remain open. The sample covers one player, with only one verified auction on the first day. Evaluation outcomes have already informed development. Reserve a fresh player or session cohort for confirmation.

## Proposed integration order and acceptance checks

1. **Benchmark owner** — Preserve PR #3 as a frozen historical comparison. Keep the separate raw and experimental prediction fingerprints. Add explicit stage and tier flags in future reporting. Keep all versions of one auction on one side of the split. Provide a compatibility test using the archived synthetic observations. Report both paired scores and full-cohort failures.
2. **Inference owner** — Measure reference handling, weak-sample rejection and targeted retry separately against a single fixed baseline. Preserve exact facts. Require explicit rough output without a hit probability when recovery fails. Track no-result failures separately from fallback frequency. Include every metric above plus collapse and fallback counts.
3. **Calibration owner** — Fit per-method margins on calibration rows only. Evaluate point error, coverage, width and fallback frequency together. Keep earlier rounds and clue valuation outside the final-bid calibration. Avoid adjusting thresholds on these 32 evaluations.
4. **Integration owner** — Re-run the merged suite and local regression check after integration. Retain English OCR, HDR capture, manual evidence management and the existing expected F1 failure pending F9 evidence. Schedule Windows gameplay validation.

## Verification scope

I checked the diff and all seven resolved PR threads, reran the merged test suite on Linux (82 tests, one expected F1 failure, zero skips), checked all 69 positive receipt sums and reconciled the saved labels across engines. I reran `pair.py` for real and synthetic data, `wlogs.py`, `audit.py`, `synth.py`, seven fork diagnostics and three fork adapter examples. The regenerated audit rows matched. All 69 real and 136 synthetic Gavel records matched every field except time at pinned commit `738748f`. The fork, Nerou2 and Wuwang aggregate scores were recomputed from committed results. A complete timed replay of those three engines and Windows capture validation were outside this review. The reliability commit passed 94 tests with the same expected failure. The pre-merge suite ran 98 tests on Linux with the same expected failure and zero skips. Branch safeguards add regression coverage for raw and opt-in intervals, cached final-bid recovery, settings refreshes and offline annotation of native receipts. Windows gameplay validation remains open.
