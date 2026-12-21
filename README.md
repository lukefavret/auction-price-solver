# Auction Price Calculator

A Windows overlay for the auction mode in *Zenless Zone Zero*. It reads the items, grades, and acquired clues visible in the game window and estimates their total value before bidding. You buy clues and place bids in the game.

The overlay uses English. This branch adds local English clue recognition through Tesseract and keeps the bundled OCR reader for other game text and as a clue fallback. The game reader accepts Simplified Chinese and has English recognition for supported auction labels and clue formats. English labels and clue formats are based on the supplied gameplay screenshots. The full clue table still uses a Chinese template. Live Windows capture has yet to be verified in English.

## Run from source

Use Windows x64, Python 3.13, and PowerShell. English Windows works without a Chinese language pack or region setting. The repository includes the local OCR model and auction catalog.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --index-url https://pypi.org/simple --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe auction_calculator.py
```

Open the auction in the game and keep its window visible. The overlay reads the board as information becomes available. It captures the game window for local OCR and saves settings and recent auction results under `%LOCALAPPDATA%\Auction Price Calculator`. Run it with your normal user account.

## HDR capture

You can keep Windows HDR enabled. By default the overlay checks the monitor containing the game window. On HDR it captures that window in linear, 16-bit floating-point scRGB, then tone-maps it to 8-bit sRGB before OCR, color matching, or screenshot saving. SDR uses the existing 8-bit capture path. The overlay checks for display mode changes while running.

After updating a source checkout, rerun the requirements install command above to get the HDR capture dependencies. If auto-detection misses your setup, set `$env:AUCTION_CAPTURE_COLOR = 'hdr'` before launching. Use `'sdr'` to force the existing 8-bit path or remove the variable to return to auto. HDR uses the Windows SDR white level when available, with a 203-nit fallback. You can override it with `$env:AUCTION_HDR_SDR_WHITE_NITS = '203'`. Increase the value if captures still look too bright or decrease it if they look too dim.

**Ctrl+Shift+F9** writes a normalized PNG and a text file with a **Capture color** line showing the active format and reference white. If the floating-point backend is unavailable in auto mode, the line reports the 8-bit fallback. Forced HDR reports a startup error if the floating-point backend cannot be opened.

## Using the estimate

- An average value per cell gives candidate totals based on possible occupied-cell counts and the catalog’s price increment.
- The game reference is advisory. A settled lot can fall outside it. The overlay shows the accepted reference separately from the model’s valuation range and, when weighted samples are available, shows the forecast weight inside the game reference. The probability beside **Expected value ±10%** uses the window around the model mean.
- From round two onward, the calculator simulates layouts and values consistent with visible items and acquired clues. The overlay can show the expected value, probable price bands, and the estimated chance of landing within 10% of the expected value. Complex combinations can produce a rough estimate.
- By default, the occupied-cell estimate starts from the rightmost visible item on the lowest visible occupied row and treats preceding rows as full. Use **Confirm cell count** when you know the actual count. **Reset to auto** restores automatic estimation. Explicit game clues take precedence.
- **Red items** accepts **Auto**, **0**, **1**, **2**, or a typed count. Manual settings apply to the current auction. Auto leaves the count open when no clue or board observation establishes it.
- During final bidding, the calculator uses its most complete verified board and continues reading bids and settlement status. If clues conflict, open the game’s acquired-clues history and scroll through the entries so the overlay can check them again.
- Settlement shows the actual item value and compares it with the estimate from before bidding. The signed difference is actual value minus the pre-auction reference value.

## Manage clues during play

Open **Evidence** or press **F6**. The **Clues** tab shows parsed values, their source, and the acquisition round when known. Offered cards have their own status. An offered red clue can still provide the existing red-grade signal. The row shows **Offered · Signal** when it does.

- Select an acquired clue to **Lock**, **Unlock**, **Exclude**, or **Restore** it. Double-click to edit the value. An edit locks the correction. The overlay holds the established value when OCR reports a conflict and shows the competing reading when you select the row.
- Use **+ Add clue** to search the catalog by text or clue ID. Enter the value or category if prompted. Choose the source and round when known, then select **Add & lock**. Leave the round blank to use the current round for a new clue. Drawer reads with no live match show an unknown acquisition round.
- **Forecast changes** shows effective derived inputs and records EV moves of at least 10% and 10,000 coins. Each move names its cause: **Evidence** (accepted clues or reveal signals changed), **Board/settings** (board read, reference range, round, room or a manual override changed), **Estimator** (the same inputs are now valued by a different method, such as the quick estimate giving way to the sampler) or **Sampling** (same inputs and estimator, more seeded sample batches). Sampling moves show the batch counts and the layout-clustered standard error. Select a move to see the input changes since the previous displayed estimate. Every smaller move is kept in the gameplay log as `evidence_ev_trace`.
- Move or resize the overlay using the window frame. It remembers the size for the next launch. Estimates and recommendations occupy fixed space, and longer details scroll.

Capture and valuation continue automatically. Evidence is cleared when the next auction starts. The existing gameplay log stores `automatic_clue_observations`, `manual_clue_corrections`, and `evidence_ev_changes` in separate arrays for each auction. The F2/F3 modes continue to use the `AUCTION_SELECTION_EXPERIMENT` setting. [Experiment documentation](docs/remediation/f2-f3/INTEGRATION.md)

## Build Windows executables

```powershell
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm auction-calculator.spec
```

The standard and compatibility builds appear in `dist`. The compatibility build uses Windows’ default capture border, cursor, and update interval. See [notices](notices/) for third-party and catalog sources.


## Collect gameplay data

Start the overlay as above, leave the game window visible, and play normally. Let the settlement warehouse finish revealing and wait for the overlay to show the settlement value before pressing **Next**. Collection starts automatically. There is no capture hotkey to press.

- **Data** — `%LOCALAPPDATA%\Auction Price Calculator\diagnostics\gameplay\auctions.jsonl`
- **Receipt and final bid images** — the `receipts` subfolder beside the data file. Each JSON record links its images by auction ID.

The log stores OCR observations, forecasts and bid inputs separately. The `capture_color_modes` field lists the capture formats reported during the auction. Unread fields remain unknown. Grade counts still need review from the automatically saved warehouse image. If the winning bid or a transfer is missing from both the log and its images, use the diagnostic hotkey below on the relevant game screen when available. The images can contain in-game identifiers. To disable automatic collection for a source run, set `$env:AUCTION_GAMEPLAY_LOG = '0'` before launching.

## Replay an auction offline

Each logged auction also saves its complete calculator input stream as `replays\<auction id>.json.gz` beside `auctions.jsonl`, linked from the record's `replay_file`. The stream holds every recognized frame in order, with consecutive identical frames stored as a repeat count and the capture clock of each repeat. Reveal trackers time animations from that clock. It also holds manual clue corrections and overlay settings (room, red count, cell count, selection mode) at the point they were applied. Set `$env:AUCTION_REPLAY_LOG = '0'` to keep the gameplay log without streams.

```powershell
.\.venv\Scripts\python.exe session_replay.py "$env:LOCALAPPDATA\Auction Price Calculator\diagnostics\gameplay\auctions.jsonl" --out replay-report.json
```

The replay feeds the stream to a headless calculator. It solves each board forecast to completion with the seeded sampler and no time limit, so the same stream and code always give the same evidence transitions and EV trace. The report lists every evidence state transition, the displayed estimate for each frame and every EV move with its cause. It also flags the first evidence, input or estimator move that differs from the live record. The live overlay shows time-limited intermediate samples, so sampling moves and exact values can differ from the live record. Replaying a stream with two code revisions separates model changes from evidence changes. Each live forecast logs its sampler `attempts`, and `BoardSearch(..., max_attempts=attempts)` reproduces that intermediate result exactly. The grouped fallback is time-bounded and is marked `reproducible: false`.

The [inference hardening report](docs/inference-hardening/REPORT.md) covers the audit, the EV-move attribution, replay and the clue ceiling model, and lists the remaining assumptions.

## Capture diagnostics

Focus the overlay and press **Ctrl+Shift+F9** whenever you want to capture an issue. Each press saves a separate PNG of the last analyzed game frame and a text file with its OCR results and overlay state. Press **Ctrl+Shift+F10** to export the current overlay session as a ZIP. PowerShell prints the ZIP path under `%LOCALAPPDATA%\Auction Price Calculator\diagnostics`. Large sessions split into multiple ZIPs so they can be uploaded separately. Captures are saved locally and can contain in-game names or identifiers.


## English OCR model

The bundled `eng.traineddata` is the [Tesseract tessdata_fast 4.1.0 English model](https://github.com/tesseract-ocr/tessdata_fast/blob/4.1.0/eng.traineddata), under Apache 2.0. Its SHA-256 is `7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2`. The app reads the model locally without downloading files at runtime.

## Clue bids and warehouse bids

During the public clue auction, **Next bid** is the price read from the game. **Est. max clue bid** is the highest bid, in steps of 100 coins, at which buying the clue still raises expected net profit. The overlay computes it from the expected value of information. It compares the final warehouse decision with and without the clue on the same sampled warehouses: `EVOI(p) = E[payoff with clue, wallet − p] − E[payoff without clue, wallet]`. Buying at price `p` changes expected profit by `EVOI(p) − p`, and the ceiling is the highest price where that is still positive. A tie is not a purchase.

- **Remaining budget.** Paying for the clue leaves less for the final bid. If your wallet is too small to win at some final prices after the clue, those wins drop out of the with-clue payoff. Then the ceiling is marked **wallet-limited**. An unread wallet gives the unconstrained value.
- **Sunk costs.** Entry and earlier clue spending are paid either way, so they never change the ceiling.
- **Uncertainty.** The details table shows **Info value ± s.e.**, the information value at the ceiling and its paired sampling error. The ceiling uses the expected value without shading for risk.
- **Denial value is not included.** Winning a clue also keeps it from a rival. In this payoff model rival final bids are fixed thresholds that do not react to clues, so the modeled denial value is zero. A real denial value needs a model of how rivals respond, which has not been verified. It is recorded as unmodeled (`clue_denial_value: null`) and is never added to the ceiling.

A dash means no supported ceiling is available, for example sparse training support, a clue conflict or an unmodeled room. A zero means no positive price is justified. Redundant clues and clues for an already known total get zero. Learned ranking adjustments and prediction-error scores stay out of the ceiling.

**Mechanics the rest of the overlay already relies on.** The wallet limits the final bid, entry and earlier clue costs are sunk, and the final bid moves on a fixed grid. Each eligible loser receives one quarter of any overpayment, rounded down to whole coins before averaging. See the [settlement receipts](tools/settlement_dataset/README.md#loser-payout-audit-f9-read-from-the-receipts).

**Model assumptions.** The solver assumes every loss qualifies. It uses fixed thresholds from comparable warehouse values as representative winning bids. The before and after estimates are cross-fitted regressions on the room's synthetic bank. The model does not roll out later rounds, so it ignores the value of waiting for a later clue. See `clue_value.py`.

The **final warehouse bid** comes from the final bidding model, which uses the warehouse valuation, costs already incurred, the available bid steps, and the payoff from passing.


## Solver regression

See [the benchmark protocol and results](docs/improvement-plan/BENCHMARK.md) for the pinned match logs, verification rules and calibration split. Run `python benchmark.py ../auction-logs ../real.csv --check` to compare the current solver against recorded predictions. The live calculator uses raw intervals. The optional `--experimental-calibration` flag applies only to offline benchmark reports.
