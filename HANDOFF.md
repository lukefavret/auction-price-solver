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

# Previous handoff (still valid for app code)

# Handoff: improvement plan from the real-data solver comparison

**Describes:** `integration/evidence-ui` at commit **`db976f1`**, the parent of the commit that updates this file. App code is unchanged since `23d7da9`. Since then, PR #2 added `docs/improvement-plan/PLAN.md`. This change adds `tools/solver_comparison/`, the benchmark scripts and raw results behind the plan. No app code changed. Branch: `claude/project-thread-0iwh3b`.

**Staleness check before using this file:**

```sh
git log --oneline db976f1..HEAD -- . ':!HANDOFF.md' ':!docs/improvement-plan' ':!tools/solver_comparison'
```

If that prints any commit, code has changed since this handoff was written. Re-verify the file and line references in the plan before acting on them. If `db976f1` is not an ancestor of `HEAD`, this file does not describe your branch.

## What this change is

It adds `docs/improvement-plan/PLAN.md`, a prioritized plan with evidence for each item. No code changed.

The plan is based on two sources:

- `docs/inference-hardening/REPORT.md`: the earlier hardening work, merged as PR #1.
- A benchmark of this fork, Nerou2, Wuwang777/zzz-auction and JohnathanT55/zzz-gavel. It ran on 69 real settled matches from Wuwang777's published logs and on 136 synthetic boards built from them.

## State of the code at db976f1 (app code as at 23d7da9)

- Tests: `OPENBLAS_NUM_THREADS=1 xvfb-run -a python -m unittest discover -s tests` runs **82 tests, OK, 1 expected failure** (F1). Use Python 3.12 with `python3-tk` and `xvfb`, and install numpy 2.5.5, opencv-python-headless, highspy 1.16.1, onnxruntime 1.32.0 and tesserocr 2.13.0.
- Everything in REPORT.md still holds:
  - Evidence store.
  - Lobby-misread guard.
  - EV-change attribution.
  - Replay streams.
  - Clue EVOI ceiling.
  - Clue de-duplication.
- `23d7da9` labels the game reference as advisory in the display and reports forecast weight inside it. The model paths listed in PLAN P1.3 still treat the reference high as a cap.

## Key findings to act on (details and evidence in PLAN.md)

1. **The sampler collapses or falls back on well-revealed boards.** On 7 of 65 real boards the layout ESS was 1.0 and the range had zero width. On 22 more, the grouped fallback ran. This is not caused by time limits, and it is most of the error gap to zzz-gavel. The visible footprints are already fixed during sampling, so the next step is to find which later stage rejects the proposals. (P1.1)
2. **The New Money prior is unrealistic.**
   - `ROOMS[50000]` clamps Z to 0–1 and S to 2–10.
   - The bank averages 60 occupied cells against 102 on real boxes.
   - Real boxes hold 2 or more Z in 28% of matches.

   Z must be possible in both rooms. (P1.2)
3. **The reference range is handled as a box range.** L is a hard, monotone minimum; drops in L are OCR errors. U is advisory only and must leave the whole-box logic. (P1.3)
4. **The `tail_weight` 8M penalty contradicts real data.** 31% of real New Money boxes settled above 8M. (P1.4)
5. **Bands are overconfident.** 80% bands cover about 54% of outcomes. (P2.1)

## Do not do

- Do not soften exact clue facts to fix sampling. Temper only the prior-shape terms (PLAN section 3).
- Do not adopt auto-click, gamepad, auto-loop, LLM or MCP control from the other repos.
- Do not promote F2/F3 (`AUCTION_SELECTION_EXPERIMENT`).
- Do not fix F1 until F9 is confirmed from the game's settlement screen. Wuwang777's `rebate` field is computed, not observed.
- Do not hide EV moves with smoothing.
- Do not touch the `english-ocr` branch.

## Suggested first steps

1. Build the backtest command (PLAN P0). `tools/solver_comparison/` holds the scripts and raw per-board results from the comparison; see its README. Use `results/` as a board-by-board reference when checking a new benchmark: the same inputs should give the same baseline numbers.
2. Apply the reference fix (P1.3), then the never-collapse sampler (P1.1). Re-measure after each.
