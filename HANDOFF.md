# Handoff: inference hardening, replay and clue economics

**Describes:** branch `claude/project-thread-l0884p`, code up to commit **`ecb6495`** (the parent of the commit that adds this file). Base: `integration/evidence-ui` at `5aea01c`. Pull request: lukefavret/auction-price-solver#1.

**Staleness check before using this file:**

```sh
git log --oneline ecb6495..HEAD -- . ':!HANDOFF.md'
```

If that prints any commit, code has changed since this handoff was written. Treat this file as history and re-verify against the code. If `ecb6495` is not an ancestor of `HEAD`, this file does not describe your branch.

Full detail is in `docs/inference-hardening/REPORT.md`.

## What was done (all committed, tests pass)

| Commit | Change | Key files |
| --- | --- | --- |
| `7391368` | A lobby or Agent Selection frame seen during an auction needs a second consecutive read before `next_game()`. One misread used to wipe every clue, including locked and manual ones. | `auction_calculator.py` (`menu_candidate`, `IN_AUCTION`) |
| `0187246` | `SearchResult` records `attempts`, `stop`, `reproducible`, `layout_ess` and a layout-clustered `mcse`. `BoardSearch(max_attempts=n)` reproduces any displayed intermediate result exactly. Gameplay forecasts log these values. | `calculator_live.py` |
| `849dc2d` | Every displayed EV change is attributed to `evidence`, `inputs`, `method` or `sampling`. The full list is logged as `evidence_ev_trace`, and Forecast changes shows the cause. No smoothing. | `auction_evidence.py` (`forecast`), `evidence_panel.py` |
| `4da8c05`, `a84d311` | Replayable per-auction input streams in `gameplay/replays/<auction_id>.json.gz`. Each holds frames with repeat counts and capture clocks, manual evidence requests and settings changes. `session_replay.py` replays a stream deterministically and is also a CLI. Set `AUCTION_REPLAY_LOG=0` to disable recording. | `session_replay.py`, `auction_calculator.py` hooks |
| `62f2052` | Clue-auction ceiling = highest price `p`, in steps of 100, where `EVOI(p) − p > 0`, with `wallet − p` left for the final bid. Sunk costs are excluded. Denial value is `None` (unmodeled, never added). Every step of the step-function is checked. `marginal_outcome` was refactored into `decision_paths`, with byte-identical outputs. | `clue_value.py`, `calculator_model.py` (`decision_paths`, `clue_bid`, `offers_for`) |
| `e1b7f14` | The details text shows the sampled EV's standard error and effective layout count, with a warning below 8. | `auction_calculator.py`, `english_ui.py` |
| `c5db5ed` | A personal clue is no longer duplicated as a Public or Auction clue. Card text needs two same-stage, same-round frames, and the same card from another channel in the same round resolves to the existing row, so exclusions apply to the copies. | `auction_evidence.py` (`observe_cards`, `find_card`) |
| `cb65c8d`, `ecb6495` | Report and README docs. | `docs/inference-hardening/REPORT.md`, `README.md` |

## How to test

The container's Python 3.13 has no tkinter. Use Python 3.12 with `python3-tk` and `xvfb`, then install numpy 2.5.5, opencv-python-headless, highspy 1.16.1, onnxruntime 1.32.0 and tesserocr 2.13.0.

```sh
OPENBLAS_NUM_THREADS=1 xvfb-run -a python -m unittest discover -s tests
```

Expected at `ecb6495`: **71 tests, OK, 1 expected failure** (F1 `test_f1_bid_improves_expected_result_after_sunk_costs`, intentionally left as is). New test files: `test_evidence_state.py`, `test_reproducibility.py`, `test_session_replay.py`, `test_clue_value.py`.

## Do not do

- Do not promote F2/F3 (`AUCTION_SELECTION_EXPERIMENT`) out of experiment or shadow mode. It is unverified.
- Do not "fix" F1 until F9 (loser compensation, winner charges) is confirmed from receipts.
- Do not hide EV moves with smoothing. They are attributed on purpose.
- Do not treat the clue ceiling's opponent model as verified (see below).

## Open risks and unverified assumptions

- **Sampling noise on sparse boards.** The layout ESS can be about 3, giving roughly 10% EV moves on unchanged evidence. This is measured and shown but not reduced. Any fix should be validated by replaying real streams.
- **Live and replay differ in sampling.** The live overlay shows time-limited intermediate results, while replay solves to completion. `attempts` in the logs reproduces a live number exactly.
- **Clue ceiling assumptions.**
  - Rival final bids are fixed thresholds from synthetic-bank quantiles.
  - Loser compensation is 0.25 (F9, unverified).
  - The estimates are cross-fitted regressions.
  - There is no rollout of later rounds.
  - The clue-bid increment is assumed to be 100, not read from the game.
  - Denial value is unmodeled.
- **F15 is still present but unreachable.** `simulated_hit_rate` → `simulate_board` has no caller, and that path also raises a shape `ValueError` on 6-row boards.
- **Minor known items.**
  - A personal numeric clue on a frame misclassified as public enters `Match.shared`, which only the legacy `analyze` path uses.
  - `Match.ingest(restart=None)` re-initialises without the evidence store. This path is dormant because the overlay always passes `restart=False`.
- **Not run in live Windows gameplay.** Everything above was verified headlessly.

## Suggested next steps

1. Play a few sessions on Windows and run `python session_replay.py <auctions.jsonl> --out report.json`. Confirm the evidence, inputs and method causes match the live trace. Measure how often sampling moves of 10% or more occur.
2. Use the logged `layout_ess` and `mean_standard_error` to decide whether to give low-ESS boards more batches or better proposals. Compare candidates by replaying the same streams.
3. Settle F9 from receipts. That unblocks F1 and the clue ceiling's compensation term.
4. Read the clue-auction bid increment from the game and use it as the ceiling step.
