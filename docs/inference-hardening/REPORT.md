# Inference hardening, replay and clue economics (2026-12-11)

Baseline: `origin/integration/evidence-ui` at `5aea01c` ("Capture HDR game windows in scRGB and tone-map before recognition"). It contains `origin/main` and `origin/integration/f2-f3`. The only commit on `english-ocr` that the baseline lacks (`2acd22f`) has the same diff as `9f29a3b`, which is already in the baseline. `research/f2-f3` (`d335c6c`) adds no findings beyond the remediation package already integrated as `1d959c9`. Work branch: `claude/project-thread-l0884p`.

## Audit findings

| Question | Finding at baseline |
| --- | --- |
| Accepted clues as a canonical evidence state | `AuctionEvidence.rows` is the single store. `Match.sync_evidence` rebuilds `session.stats` from `active_facts()` every frame. OCR facts need two consecutive identical reads or a verified record. Duplicates merge by fact key, or by value for witness kinds. Overlapping intervals narrow the row, and non-overlapping ones are kept as conflicts. |
| Manual locks | Locked, edited and excluded rows are never overwritten by OCR. Competing reads are recorded as conflicts and stay visible. Existing tests covered this. |
| Clues disappearing | **Defect, reproduced.** A single frame classified as the lobby (`选场`) or Agent Selection (`角色选择`) during an auction called `next_game()`. That replaced `AuctionEvidence` and discarded every clue, including locked and manual ones. Round regressions already needed two frames. Missing OCR reads alone never removed rows. |
| Round and stage transitions | A round-number regression needs two consecutive frames. Settlement keeps the evidence until the next auction. The new-auction path in `Match.ingest(restart=None)` re-initialises without the evidence store. The overlay always passes `restart=False`, so that path is dormant. |
| Reproducibility | The board sampler is seeded (53073 and 43081+batch), but it runs under a wall-clock budget. The live overlay displays every intermediate batch result. On hard boards, the method (combinatorial sampler or grouped fallback) and the batch count depend on CPU time. Results were neither logged nor reproducible. |
| EV fluctuations without new information | Three sources, measured on a 6-row, 4-mark, turn-3 fixture. (1) **Progressive sampling.** Published means went 647k → 703k → 612k → 649k as batches accumulated on unchanged evidence. (2) **Weight degeneracy.** The layout-level effective sample size was 3.0, with a layout-clustered standard error of ±63.7k (about 10% of the mean). The old ±10% change log could not tell this from real information. (3) **Estimator switches.** The display moves between the quick estimate, prior, grid weights, sampler and reference midpoint as jobs start and finish. The change log labelled (1) and (3) only as "Estimate refinement". |
| Clue maximum purchase price | `clue_bid_ceiling` already used the paired payoff difference with and without the clue (an EVOI). It ignored the remaining wallet after paying, reported no sampling error and did not state its treatment of denial value. Personal-shop prices are handled separately by F8. |
| Logs for deterministic replay | Not sufficient. `observations` deduplicates frames, which removes the repeats that confirmation and debouncing depend on. It omits fields such as `record_marks` and `captured`, and it does not record when manual corrections or settings were applied. Forecasts did not log sampler batches or stop reasons. |
| F15 | Still present in `partial_trials` (non-conditional branch drops `layout_mass`). The only caller chain (`simulated_hit_rate` → `live_price_samples` → `simulate_board`) has no caller. That chain also raises a shape `ValueError` on a 6-row board before reaching the defect. It is left deferred, not patched blind. |

## Changes (one commit each)

1. **Require a second menu read before resetting auction evidence** (`7391368`). Seen from an in-auction stage, a lobby or Agent Selection frame now needs to repeat on the next frame. Any other stage in between cancels the candidate. Behaviour after settlement is unchanged.
2. **Sampler diagnostics** (`0187246`). `SearchResult` gains `attempts`, `stop` (converged, exhausted, deadline, attempt cap, fallback, superseded), `reproducible`, `layout_ess` and a layout-clustered `mcse`. `BoardSearch(max_attempts=n)` reproduces any published intermediate result exactly. The grouped fallback is marked not reproducible because its inner search is time-bounded. Gameplay forecasts log these fields and the seeds.
3. **EV move attribution** (`849dc2d`). Each change of the displayed EV gets one cause. **evidence** covers accepted facts, clue rows and reveal signals. **inputs** covers the board read, reference, round, room and manual overrides. **method** is an estimator switch with the same inputs. **sampling** means the same inputs and estimator, with batch counts and standard errors attached. Input changes are credited to the move they eventually cause. The full trace is logged as `evidence_ev_trace`, and the Forecast changes tab shows the cause. Nothing is smoothed.
4. **Replayable input streams and offline replay** (`4da8c05`, `a84d311`). Each auction's ordered inputs are saved to `gameplay/replays/<auction id>.json.gz`. They include frames with repeat counts and capture clocks, manual evidence requests and setting changes. `session_replay.py` feeds a stream to a headless calculator with synchronous, deadline-free seeded forecasts. It reports evidence transitions, per-frame displays and the attributed EV trace, and flags the first non-sampling divergence from the live trace. Replaying one stream with two revisions isolates model changes.
5. **Budget-aware clue ceiling** (`62f2052`). `clue_value.max_clue_bid` returns the highest price in steps of 100 for which `EVOI(p) − p > 0`. Here `EVOI(p)` gives the with-clue branch `wallet − p` to bid with. EVOI is a step function of `p` and not always monotone, because a smaller wallet can also prevent a bad win. So every step is checked, and an exhaustive-search test confirms the result. Sunk costs never enter. Denial value is `None` with an explicit basis. The information value, its paired standard error and a wallet-limited flag are logged and shown. `marginal_outcome` was split into `decision_paths` plus the payoff difference, with byte-identical outputs on an 84-case sweep.
6. **Sampling error in the details text** (`e1b7f14`). The details text shows the sampled EV's standard error and effective layout count, and warns below 8 effective layouts.
7. **Personal clues duplicated as public** (follow-up). A shop card read again on a frame classified as the public-clue or clue-auction stage was filed as a second clue under that source. Card text also became a clue on its first frame. Reproduced: one personal card turned into three rows (Personal, Public, Auction), and excluding the personal row did not block the copies. Card text now needs two consecutive frames of the same stage and round, as numeric clues already did. The same card from another acquisition channel in the same round now resolves to the existing clue, so exclusions apply to it too. Numeric clues were already de-duplicated by fact key.

## Tests

`OPENBLAS_NUM_THREADS=1 xvfb-run -a python -m unittest discover -s tests` gives **71 tests, all pass, 1 expected failure** (F1, unchanged). The baseline had 43 tests. New files:

- `tests/test_evidence_state.py`: missing OCR reads, single and interleaved menu misreads, two-read reset, duplicate reads across channels, contradictions, manual lock across rounds and record reads, and EV attribution (unchanged evidence, sampling, method, inputs, evidence, delayed input credit).
- `tests/test_reproducibility.py`: identical state gives an identical distribution, every intermediate result is reproduced from its batch count, the clustered error formula is correct, and intermediate moves carry error estimates.
- `tests/test_session_replay.py`: record, serialize, gzip and replay twice. Checks identical evidence rows, EV trace and final display, manual-correction transitions, the CLI report, compression and the opt-out.
- `tests/test_clue_value.py`: analytic perfect-clue value (threshold / 2), loser compensation, an uninformative clue, wallet limits, the wallet monotone case, exhaustive search on random non-monotone cases, denial value excluded, simulated repeated auctions with an analytic Gaussian posterior (net profit rises below the ceiling and falls above it), sunk-cost invariance and live wallet limits.

## Performance

- Clue ceiling: about 1.2–1.4 ms per offer on a 282-sample bank, cached per state, clue and wallet. The paired paths are shared with the existing ranking (`decision_paths` cache).
- Sampler diagnostics: one clustered-error computation per published batch, about 0.13 ms for 5,000 draws.
- Replay recording: about 0.2 ms per frame. Streams are gzipped JSON, a few hundred bytes per distinct frame. Set `AUCTION_REPLAY_LOG=0` to disable.
- The menu debounce delays a genuine new-auction reset by one frame. There is no change to the forecast deadline or the solver.

## Remaining defects and unverified assumptions

- **High sampling error on sparse boards.** On some boards a handful of layouts carry the sampler's weight (layout ESS ≈ 3 in the fixture), so the EV can move about 10% on unchanged evidence. This is now measured, attributed and shown, but not fixed. A fix needs a better layout proposal or more batches within the latency budget, and that tuning should be validated by replay on real logs.
- **Live versus replay.** The live overlay still shows time-limited intermediate results. Replay solves to completion, so sampling moves and values can differ. The logged `attempts` allow exact reproduction of a displayed number.
- **Clue ceiling assumptions (unverified).** Rival final bids are fixed thresholds from synthetic-bank quantiles and do not react to clue ownership. The loser compensation rate is 0.25 (F9). Before and after estimates are cross-fitted regressions on synthetic banks. There is no rollout of later rounds, so the value of waiting is ignored. The clue-bid increment is not read from the game, so 100 coins is used. Denial value is unmodeled.
- **Unchanged audit items.** F1 is an expected failure, gated on F9 payout evidence. F2/F3 stay behind `AUCTION_SELECTION_EXPERIMENT` (not promoted). F4–F6 and F9–F14 still need evidence. F15 is deferred and its retained caller path also crashes.
- A personal numeric clue read on a frame classified as public also enters `Match.shared`, the public-knowledge set used by the legacy `analyze` path. The live valuation does not use it. Category-reveal awards are keyed by source, so a misclassification that persists for two or more frames can still log a second award notice. Inference is unaffected because promised fields merge.
- `Match.ingest(restart=None)` re-initialises without the evidence store. It is dormant because the overlay always passes `restart=False`.
- None of these changes have been run against live Windows gameplay. The UI was exercised headlessly (Tk under Xvfb).

## Recommended next steps

1. Collect a few real sessions, run `session_replay.py` over them and check that the live and replay non-sampling traces match. Then measure how often sampling moves of 10% or more occur on real boards.
2. Use the logged `layout_ess` and `mean_standard_error` to decide whether to raise the batch budget or improve proposals for low-ESS boards. Compare candidates by replay on the same streams.
3. Resolve F9 (loser compensation and winner charges) from receipts. That unblocks F1 and the compensation term in the clue ceiling.
4. Read the clue-auction increment from the game and use it as the ceiling's step.
5. If clue denial matters in practice, collect rival bids conditional on known clue ownership before modelling it.
