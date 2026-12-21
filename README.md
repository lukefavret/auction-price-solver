# Zenless Zone Zero Auction Solver

I worked on this fork for fun, largely because I found the underlying problem more interesting than the minigame itself. Ironically, I have a higher success rate playing without a solver. I do think these tools can be useful for learning to reason probabilistically about incomplete information, though.


**[Luke Favret](https://github.com/lukefavret) maintains this English fork of [Nerou2’s Auction Price Calculator (拍卖价格计算)](https://github.com/Nerou2/auction-price-solver).** Nerou2 built the original Windows overlay, board recognition, and valuation engine. [原版中文说明](https://github.com/Nerou2/auction-price-solver/blob/06f729ce0f24a28b5867949737fe49e2df873a78/README.md)

The overlay reads the visible items and clues in a *Zenless Zone Zero* auction, estimates the warehouse value, and suggests how much to spend on clues. You place every bid in the game.

[Run on Windows](#run-on-windows) · [User guide](docs/USER_GUIDE.md) · [How the solver works](#how-the-solver-works) · [Credits](#credits)

![The English Evidence panel with five clues, including a locked item count of 24](docs/evidence-panel.png)

*The Evidence panel in a simulated Tycoon auction. Press F6 to inspect the readings behind an estimate.*

## What this fork adds

- **English recognition and controls.** A local Tesseract model reads supported English clues alongside the original OCR reader. The capture pipeline handles SDR and HDR input.
- **Editable clues.** If the overlay reads 24 items as 29, double-click the value to correct it. The correction stays locked while capture continues.
- **Forecast history.** See whether a price change came from a new clue, a revised board reading, a change in estimation method, or another batch of samples.
- **Clue bid limits.** Compare the expected payoff with and without a clue, accounting for how much money the purchase leaves for the final bid.
- **Offline replay.** Run a recorded auction through two solver revisions to trace where their estimates diverge.

## Run on Windows

Use **Windows x64**, **Python 3.13**, and PowerShell. Clone this fork with Git or [download the source ZIP](https://github.com/lukefavret/auction-price-solver/archive/refs/heads/main.zip). If you downloaded the ZIP, extract it, open PowerShell in the folder containing `auction_calculator.py`, and skip the first two commands.

```powershell
git clone https://github.com/lukefavret/auction-price-solver.git
cd auction-price-solver
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe auction_calculator.py
```

Open an auction and keep the game window visible. Check the room and press **F6** to review acquired clues. At settlement, wait for the overlay to display the actual value before advancing.

**Local data.** The overlay saves auction logs, replay inputs, and selected screenshots under `%LOCALAPPDATA%\Auction Price Calculator`. Images can include player identifiers. To disable automatic gameplay logging, set `$env:AUCTION_GAMEPLAY_LOG = '0'` before launching. See [recording and replay](docs/USER_GUIDE.md#collect-gameplay-data) for details.

## How the solver works

A clue can narrow the set of possible warehouses without revealing the total. For example, an average price per cell yields several candidate totals if the occupied area is uncertain. The solver combines those constraints with visible item shapes, grades, and catalog prices, then samples compatible layouts to estimate a value distribution.

A more precise estimate only helps if it changes a decision. The clue model compares the same sampled warehouses twice, once with the clue and once without it. **Est. max clue bid** is the highest price at which the expected gain still exceeds the cost. A zero means the model found no profitable price. A dash means it could not establish a ceiling.

| Explore | Implementation |
| --- | --- |
| English OCR and clue corrections | [Recognition](english_ocr.py) · [Evidence tracking](auction_evidence.py) |
| Board valuation | [Live sampling](calculator_live.py) · [Valuation model](calculator_model.py) |
| Bid decisions | [Clue value](clue_value.py) · [Bidding assumptions](docs/USER_GUIDE.md#clue-bids-and-warehouse-bids) |
| Reproducibility | [Session replay](session_replay.py) · [Test suite](tests/) · [Engineering report](docs/inference-hardening/REPORT.md) |

## Validation and limitations

The English baseline on `main` passed 81 of 82 tests under Linux with a virtual display. The remaining test documents a known final-bid issue. Run the suite from the repository root with `.\.venv\Scripts\python.exe -m unittest discover -s tests`.

- Live Windows capture and HDR still need end-to-end validation on the English client. Some screens retain Chinese templates.
- Sparse boards can produce unreliable probabilities. Some estimates still use the game's reference high as a cap even when the actual value can exceed it.
- The clue model can underestimate loser compensation. The final-bid rule can also pass on a bid that would reduce a loss after entry and clue costs. Treat both suggestions as estimates.
- The original benchmark used incorrect room labels. See the [corrected analysis](https://github.com/lukefavret/auction-price-solver/pull/5) before interpreting archived results. [PR #8](https://github.com/lukefavret/auction-price-solver/pull/8) tracks the experimental reliability and payout changes separately.

## Credits

- **[Nerou2](https://github.com/Nerou2)** created the [original calculator](https://github.com/Nerou2/auction-price-solver). This fork retains the [upstream source history](https://github.com/Nerou2/auction-price-solver/commit/06f729ce0f24a28b5867949737fe49e2df873a78) and third-party notices.
- **[Wuwang777](https://github.com/Wuwang777/zzz-auction)** published the auction logs and adapter used in the comparison work. **[JohnathanT55](https://github.com/JohnathanT55/zzz-gavel)** created the independent solver used for comparison.
- **[Tesseract](https://github.com/tesseract-ocr/tessdata_fast)** provides the [English recognition model](docs/USER_GUIDE.md#english-ocr-model). See [notices](notices/) for component licenses and [catalog sources](notices/藏品图鉴来源.txt).
- This is an unofficial fan project. *Zenless Zone Zero* and its artwork belong to their respective rights holders. This fork has no affiliation with HoYoverse.
