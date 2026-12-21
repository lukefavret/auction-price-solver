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
4. **F9 is answered by the receipts.** Each losing seat gets floor(0.25 × (winning bid − box value)), not split. Its displayed net also subtracts its own entry fee and clue spend. 3 of 33 loser slots got nothing, for a reason the screen does not show. `clue_value.final_payoff` subtracts one bid step before taking 25%, and the receipts contradict that. Fix it (with a test) before unblocking F1.
5. The solver benchmark cannot run on settlement screens, which lack the pre-final-bid state. Capture final-auction screens to benchmark Rising Star.

## Do not do

- Do not treat 14 and 12 boards from one day as final priors. Use them to validate or weight the banks, and re-check after balance changes.
- Do not touch the `english-ocr` branch.

---

# Handoff: zzzauctioncalc.com comparison (latest)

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
