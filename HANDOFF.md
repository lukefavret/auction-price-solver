# Solver integration review, 2026-12-21

Start here. Older handoffs below describe the individual branches at their original revisions. Their open items and code references may have changed.

## Integrated work

The base is `integration/evidence-ui` at `e93285c`. The integration commit `9050e3d` combines #4 (`7a7c901`), #6 (`9e2cdb0`, includes #5 at `70c281b`) and #7 (`83070ba`). Only this handoff needed a manual merge. Commit `d02fd8b` fixes F9. The built-in banks, bidding margins and historical results are unchanged. Fitted intervals remain offline only.

## Payout and bidding

- For each eligible loser, use `floor(max(0, winning_bid - box_value) / 4)`. Clue ceilings, clue ranking and final quotes share the same calculation. Apply rounding per outcome before averaging. The model still assumes eligibility whenever we lose.
- All 27 winner nets reconcile. Of 12 overpayments, 11 have all three loser nets. The 144300 and 143144 receipts support shares of 114,350 and 109,037. Three other seats have unexplained nets. Get bid participation and itemized spending before inferring an eligibility rule.
- In the two-outcome test with an 80,000 threshold, a perfect clue turns a loss of 80,000 into a share of 20,000 half the time. The strictly profitable ceiling rises from 39,900 to 49,900. In the turn-two empty Tycoon fixture for clue 16001 with a 5M wallet, it rises from 235,600 to 247,900. These are model outputs, not measured profits.
- The F1 test still expects a bid of 4.6M on a known 4.7M box after 160k in costs. The current cap blocks it. Decide separately whether a smaller loss should be preferred over passing. The payout correction does not change that policy.

## Verification

Python 3.12 on Linux with Xvfb, NumPy 2.5.5, HiGHS 1.16.1, OpenCV headless 5.1.0.95, ONNX Runtime 1.32.0 and tesserocr 2.13.0. The suite ran 102 tests, including the Tk window test. There were 101 passes, one expected failure (F1) and no skips.

- Both [pinned regression checks](docs/improvement-plan/BENCHMARK.md) passed on the 69 original labels. All 138 live/bank rows matched across modes on estimates, methods, raw bounds and failures. All live forecasts returned estimates. The bank alone lacked support on seven. The 33 held-out live cases had 26.92% MAPE and 84.85% raw containment, including 21 rough estimates. Mean live time was 2.36 s on this split during concurrent replays. These checks preserve logged room labels, including the known mislabels, and two questionable snapshots. Use them to detect code drift.
- Re-scoring the archived results with the pinned logs reproduced the [63-board Tycoon comparison](docs/improvement-plan/RECONCILIATION.md). The earlier fork scored 17.94% MAPE. The website returned 38 estimates, with 19.3% MAPE versus 19.5% for the earlier fork on that subset. All 144 parsed clues agreed with the settlements. This reuses the saved website runs.
- Re-running the [settlement analysis](tools/settlement_dataset/README.md) confirmed the Rising Star discrepancy (median 2.76M versus 1.77M in the bank). Only ten boards across both rooms have independent art-only sums. Sixteen used the receipt to complete item recognition and one is partial. No original screenshots are tracked here.
- For a separate fixed-work check, select the 63 filenames from `tools/solver_comparison/results/zzzcalc/boards.json`, set each in-memory log's `tier` to `vip` before calling `benchmark.real_state`, then run `benchmark.forecast(state, 'live')`. All 63 returned estimates, with MAPE 21.79%, median absolute percentage error 16.93% and bias +6.28%. Only 19 returned sampled intervals (15 hits). The other 32 grouped and 12 quick estimates have no probability claim. The historical comparison uses a different adapter and time budget.

## Timed Tycoon comparison

[Paired board results](tools/solver_comparison/results/integration_tycoon.csv) and [protocol](tools/solver_comparison/README.md#integration-check-2026-12-21). Four workers ran the 63 clean boards with an eight-second budget. These are offline adapter measurements.

| Revision | MAPE | Median absolute percentage error | Mean time | Interval hits / issued |
| --- | ---: | ---: | ---: | ---: |
| Base | 20.91% | 16.93% | 5.10 s | 29 / 51 |
| Integrated | 22.42% | 17.08% | 5.16 s | 14 / 21 |

The paired difference was +1.51 percentage points (95% bootstrap interval −2.11 to +5.17, 10,000 resamples of boards, seed 6). The interval excludes neither improvement nor worsening and does not measure run-to-run timing variance. The base counted 24 grouped distributions. The integrated solver withheld probabilities on 30 grouped and 12 quick estimates. Coverage on the smaller subset cannot show better calibration.

The external adapter skips grouped means when probabilities are withheld. Scoring its unchanged output gives 23.48% MAPE in this run. The integrated row uses the separately logged grouped means where available, mirroring the overlay. Review 143613 (sample overestimate), 202755 and 164046 (timed and fixed-work paths disagree) before promoting this build. No gain in accuracy or profit has been demonstrated.

## Remaining checks

1. Verify Windows capture, English OCR and HDR during live play. Include four-frame recovery from an overstated reference low, a room change and a rough estimate without hit probabilities.
2. Record the last bidding frame, settlement, actual bids and personal spending together. Check eligibility on seats that abstain. Obtain more independent Rising Star labels before adjusting priors.
3. Investigate sparse evidence and fallback frequency. The archived synthetic Tycoon comparison still shows 55.3% MAPE for sparse boards. Repeat the timed check before drawing conclusions about small changes. Verify net profits on observed bid sequences before tuning policy.

---

# Historical branch notes

The following sections preserve the original state of each branch, including earlier conclusions superseded above.

# Handoff: settlement dataset from screenshots (first Rising Star data)

**Describes:** branch `claude/project-thread-46iy12` at commit **`e7e7468`**, the parent of the commit that updates this file. That commit adds only `tools/settlement_dataset/`. **No app code changed** since `23d7da9`.

**Staleness check:**

```sh
git log --oneline e7e7468..HEAD -- . ':!HANDOFF.md'
```

If that prints any commit, things have changed since this was written. If `e7e7468` is not an ancestor of `HEAD`, this file does not describe your branch.

## What this change is

`tools/settlement_dataset/` holds a compact dataset of 27 settlement screens from the event's first day (2026-12-06), 15 Rising Star and 12 Tycoon. It also holds the script that read them with the app's own reader, and an analysis against the priors. **Start with its README.** The data is in `data/` as JSON (one board per line) and two CSVs. No images are stored.

- All 27 receipts were read. 26 boards have items whose catalog prices sum to the box value: 10 from sprite matches alone, and 16 with a few cells filled from the receipt. 1 board is partial.
- Inferred items carry `inferred_from_receipt`. On boards marked `inferred_ambiguous`, trust the value and grade, not the item ids.

## Findings to act on

1. **Rising Star prior.** Real boxes are worth more than `calculator-50000.npz` expects: median 2.76M against 1.77M, PIT 0.69. They occupy about 103 cells against 60 in the bank. Z is rare (2 of 14 boards, never 2), while the bank has Z on 50% of boards. The `ROOMS[50000]` clamps (S 2–10, Z 0–1) contain every board. Feeds PLAN P1.2; keep Z tight in Rising Star.
2. **Tycoon prior.** PIT is 0.87 here and 0.76 on the Wuwang logs. The bank is too low there as well.
3. **No board exceeds `USUAL_TOP`** (8M and 12M) in this sample.
4. **F9 is answered by the receipts.** Each losing seat gets floor(0.25 × (winning bid − box value)), not split. Its displayed net also subtracts its own entry fee and clue spend. Three of 33 loser nets have uncertain eligibility. `clue_value.final_payoff` subtracts one bid step before taking 25%, and the receipts contradict that. Fix it (with a test) before unblocking F1.
5. The solver benchmark cannot run on settlement screens, which lack the pre-final-bid state. Capture final-auction screens to benchmark Rising Star.

## Do not do

- Do not treat 14 and 12 boards from one day as final priors. Use them to validate or weight the banks, and re-check after balance changes.
- Do not touch the `english-ocr` branch.

---

# Handoff: zzzauctioncalc.com comparison

**Describes:** branch `claude/project-thread-is8q1c` at commit **`70c281b`** (the tip of `claude/project-thread-0iwh3b`, PR 5), the parent of the commit that adds this section. Research only: it adds `tools/solver_comparison/zzzcalc/` and `tools/solver_comparison/results/zzzcalc/`. No app code changed. The older handoff below still describes the rest of the branch.

Staleness check: `git log --oneline 70c281b..HEAD -- . ':!HANDOFF.md' ':!tools/solver_comparison'` should print nothing.

Summary (details in `tools/solver_comparison/zzzcalc/README.md`): the site's hidden screen-share Monte Carlo solver, run on the 63 clean Tycoon boards with its "bourgeois" seat priors, gives an estimate on only 38. On those it ties the fork (19.3% vs 19.5% MAPE, CI −5.4 to +4.7). It fails on 23 of 36 boards with a per-item average clue, because it keeps at most 192 sampled geometries and needs one to fit every clue exactly. Its manual tab is a combination finder, not an estimator. Nothing here calls for an app change.

---

# Handoff: benchmark reconciliation and revised improvement plan

**Describes:** `integration/evidence-ui` at commit **`e93285c`**, the parent of the commit that updates this file. App code is unchanged since `23d7da9`. This change is research only. It adds `docs/improvement-plan/RECONCILIATION.md` and `tools/solver_comparison/reconcile.py`, adds Tycoon-room results, revises PLAN.md, and adds a `TIER` override to the two bench scripts. No app code changed. Branch: `claude/project-thread-0iwh3b`.

**Staleness check before using this file:**

```sh
git log --oneline e93285c..HEAD -- . ':!HANDOFF.md' ':!docs/improvement-plan' ':!tools/solver_comparison'
```

If that prints any commit, code has changed since this handoff was written. Re-verify the file and line references in the plan before acting on them. If `e93285c` is not an ancestor of `HEAD`, this file does not describe your branch.

## What this change is

An independent Codex review found four problems in the solver benchmark behind PLAN.md. All four were confirmed:

1. The 68 logs labelled New Money all show Tycoon signals: a 500,000 bid step and 6,000 shop clues. Every engine had been run with New Money priors. The set is now treated as Tycoon. Luke confirmed on 2026-12-12 that Rising Star's bid step is not +500,000, so these boards are not Rising Star. The only other room in these logs is Tycoon, so they are treated as Tycoon. Nobody directly observed the Tycoon step itself; that rests on both codebases' rules.
2. Board 173619's settlement record contradicts its own pre-auction board. It is excluded.
3. Nine fork results were bounds, not distributions, and had counted as coverage hits. Coverage now uses probabilistic outputs only.
4. Board 162126 was captured in round 3, not at the final bid. It is excluded.

With the Tycoon room, on 63 clean boards: the fork has 17.9% MAE, zzz-gavel 20.6%, Nerou2 20.0% and the Wuwang777 port 23.2%. Fork minus gavel is −2.6 points, CI −7.4 to +2.2, so there is no significant difference. The earlier finding that gavel leads by 9 points because the fork's sampler fails is withdrawn. On sparse synthetic Tycoon boards, the fork overestimates by about 50% (55.3% MAE against gavel's 28.0%). Details are in RECONCILIATION.md.

## State of the code at e93285c (app code as at 23d7da9)

- Tests: `OPENBLAS_NUM_THREADS=1 xvfb-run -a python -m unittest discover -s tests` runs **82 tests, OK, 1 expected failure** (F1). Use Python 3.12 with `python3-tk` and `xvfb`, and install numpy 2.5.5, opencv-python-headless, highspy 1.16.1, onnxruntime 1.32.0 and tesserocr 2.13.0.
- Everything in REPORT.md still holds:
  - Evidence store.
  - Lobby-misread guard.
  - EV-change attribution.
  - Replay streams.
  - Clue EVOI ceiling.
  - Clue de-duplication.
- `23d7da9` labels the game reference as advisory in the display and reports forecast weight inside it. The model paths listed in PLAN P1.3 still treat the reference high as a cap.

## Key findings to act on (details and evidence in PLAN.md and RECONCILIATION.md)

1. **The Tycoon prior overshoots when little is visible.** On sparse synthetic boards the median estimate is 1.52 times the true value. (P1.2)
2. **The reference range is handled as a box range.** L is a hard, monotone minimum and held on all 66 clean boards. Drops in L are OCR errors. U is advisory only (truth exceeded U on 8 of 66) and must leave the whole-box logic. (P1.3)
3. **Fallbacks are still common.** 28 grouped-fallback and 7 bounds-only results out of 63, but only 1 collapse. (P1.1, lower priority than before)
4. **Bands are overconfident.** 80% bands cover 63% of probabilistic outputs. (P2.1)
5. **Any backtest must carry room evidence.** Without the bid step in the replay state, the adapter silently falls back to the `mid` label. Report results by room. (P0)

## Do not do

- Do not soften exact clue facts to fix sampling. Temper only the prior-shape terms (PLAN section 3).
- Do not adopt auto-click, gamepad, auto-loop, LLM or MCP control from the other repos.
- Do not promote F2/F3 (`AUCTION_SELECTION_EXPERIMENT`).
- Do not fix F1 until F9 is confirmed from the game's settlement screen. Wuwang777's `rebate` field is computed, not observed.
- Do not hide EV moves with smoothing.
- Do not touch the `english-ocr` branch.

## Suggested first steps

1. Build the backtest command (PLAN P0). `tools/solver_comparison/` holds the scripts and raw per-board results from the comparison; see its README. Use the `*_vip` files in `results/` as the board-by-board reference when checking a new benchmark. The files without `_vip` used the wrong room.
2. Apply the reference fix (P1.3), then the Tycoon sparse-prior fix (P1.2), then the fallback paths (P1.1). Re-measure after each, with `TIER=vip` and `reconcile.py`.
