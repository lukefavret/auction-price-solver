# Settlement dataset from screenshots (event day 2026-12-06)

A compact, machine-readable record of 27 settlement screens, 15 from Rising Star and 12 from Tycoon, read with this app's own screen reader. No images are stored here.

Rising Star is the English name of New Money (`新贵场`, entry 50,000, `ROOMS[50000]`). Tycoon is `富豪场` (entry 100,000). **This is the first real Rising Star data in the repo.** The 68 Wuwang777 logs labelled New Money show Tycoon signals (see `docs/improvement-plan/RECONCILIATION.md`).

## Files

| File | What it holds |
| --- | --- |
| `data/settlements_2026-12-06.json` | One board per line: receipt (box value, winning bid, winner net, seat nets), grid, and every item with catalog id, grade, size, position and price |
| `data/settlements_2026-12-06_boards.csv` | One row per board, with grade counts |
| `data/settlements_2026-12-06_items.csv` | One row per item (940 items) |
| `extract.py` | Screenshots to dataset |
| `analyze.py` | Comparison with the room priors and the loser-payout (F9) check below |

## Source and timing

- Screenshots taken by Luke from the English client, both rooms, sorted into `new_money/` and `tycoon/` folders. Room comes from the folder name only, never guessed from the image.
- The folders are labeled `12.06.2026`, which Luke says is the event's first day. The file names carry a later capture date (2026-12-11). **Stats may have changed since the first day.** One check holds for that day: on every board read in full, this repo's catalog prices (`auction-data-3.4.json`) sum to the game's box value exactly. So the catalog prices for the items seen were still right then.
- The captures include a stream overlay (chat panel and an avatar in the corner). On one Rising Star board the avatar covers two cells.
- One Tycoon image (`unknown_resolution/`) shows the game letterboxed and zoomed. `extract.py` finds that view from the "Winning Bidder Earnings" label and reads it like the others.
- The reference range (L/U) is behind the settlement dialog and cannot be read, so it is not recorded. These boards have no pre-auction state either.

## How it reads a board

1. It trims letterbox bars and maps the 16:9 game view to the app's 1280x720 coordinates with `vision.normalize`.
2. It reads the receipt with `Vision.inspect` and `Evidence.settlement`. That gives the box value, winning bid, winner net, and the other three seats' nets. All 27 receipts were read, and in all 27 the box value minus the winning bid equals the winner net. On one board (144651) one loser amount did not read.
3. It finds the 12x10 warehouse grid and marks the empty cells. Then it scores every catalog item at every placement against its sprite (`gold-icons.npz`), using the same matching as `GoldArt.identify_art`.
4. An integer program (highspy) picks the exact cover of the occupied cells with the lowest sprite error. Each board gets one of these statuses:
   - `complete`: the sprite matches alone sum to the receipt's box value, to the coin.
   - `complete_inferred`: some cells had no sprite match. Their shapes and prices are chosen from the catalog to fill the unread cells and close the gap to the box value. The fill must match the tile's grade tint, and it prefers fewer items and seams that agree with the image. These items carry `inferred_from_receipt: true`. If several catalog items share a grade, size and price, the item carries `candidate_ids`. `inferred_ambiguous: true` means another fill also fits. In that case, trust the box value and the grade tint, but not the individual ids.
   - `partial`: some cells remain unread (`unread_cells`).

The cells with no sprite match are mostly the 980,000-coin S mascot ornaments (the pineapple, broccoli, eggplant, corn, tomato and coconut "布摆件" items). Their in-game art no longer matches the catalog sprite. The other unmatched cells are Z items without sprites, and tiles covered by a hover tooltip. 29 of 940 items are inferred.

| Room | Images | complete (art only) | complete_inferred | partial | other |
|---|---|---|---|---|---|
| Rising Star (New Money, 50k) | 15 | 8 | 6 | 1 | 0 |
| Tycoon (100k) | 12 | 2 | 10 | 0 | 0 |

Spot checks: I drew the reads over 10 boards and compared them by eye. Every sprite-matched item I checked had the right footprint and grade. Before the final run, two inferred fills had sliced one mascot into two items. A rule now hands weak matches next to unread cells back to the fill. One known wrong fill remains: on Tycoon 143525, the broccoli, eggplant and coconut are filled as other S items with the same 2.94M total. It is flagged `inferred_ambiguous`.

## Rising Star and Tycoon against the current priors

Box value is read from the receipt, so it is exact for every board with a read receipt. Cells, item counts and grade counts use boards whose items sum to the box value. "PIT" is the mean share of the prior bank below the real value: 0.50 means the bank is centred on reality, higher means real boxes are worth more than the bank expects. "Clamp misses" counts boards whose S or Z count falls outside `calculator_rooms.ROOMS`.

| Room | n | Median value | Range | In `VALUE_BANDS` | Above `USUAL_TOP` | PIT | Cells | Items | C | B | A | S | Z | Has Z | Clamp misses |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Rising Star (New Money, 50k), screenshots | 14 | 2.76M | 0.84M–6.78M | 13/14 | 0/14 | 0.69 | 103 | 34.1 | 8.5 | 9.8 | 10.6 | 5.1 | 0.1 | 2/14 | 0/14 |
| Rising Star (New Money, 50k), art-only boards | 8 | 2.51M | 0.84M–5.13M | 7/8 | 0/8 | 0.64 | 103 | 32.2 | 8.1 | 8.9 | 10.2 | 4.8 | 0.2 | 2/8 | 0/8 |
| Rising Star (New Money, 50k) | bank | 1.77M | p10–p90 0.71M–3.48M | 78% | 0% | 0.50 | 60 | 32.7 | 7.9 | 9.9 | 8.5 | 5.9 | 0.5 | 50% | – |
| Tycoon (100k), screenshots | 12 | 7.75M | 4.12M–11.68M | 10/12 | 0/12 | 0.87 | 106 | 36.0 | 5.8 | 5.2 | 13.3 | 10.6 | 1.1 | 11/12 | 0/12 |
| Tycoon (100k), art-only boards | 2 | 6.01M | 4.12M–7.90M | 2/2 | 0/2 | 0.77 | 108 | 32.5 | 4.5 | 7.0 | 9.0 | 11.0 | 1.0 | 2/2 | 0/2 |
| Tycoon, Wuwang777 logs | 69 | 5.08M | 2.28M–11.94M | 59/69 | 0/69 | 0.76 | 102 | 33.8 | 5.5 | 5.1 | 12.6 | 9.4 | 1.2 | 54/69 | 8/69 |
| Tycoon (100k) | bank | 3.61M | p10–p90 1.51M–6.83M | 60% | 0% | 0.50 | 62 | 33.4 | 6.5 | 8.4 | 7.1 | 9.9 | 1.5 | 75% | – |

Rising Star boards with a value but an incomplete item read: 142613 (2.05M)

The bank rows are the app's prior banks (`calculator-50000.npz`, `calculator-100000.npz`), weighted by `case_weight`. "Art-only" rows use only `complete` boards, with no inferred items.

What this says, with only 14 and 12 boards from one day:

- **Real boxes are worth more than the banks expect in both rooms.** The Rising Star median is 2.76M against 1.77M in the bank. The mean PIT is 0.69, and 0.64 on art-only boards. Tycoon is further off: PIT 0.87 on these boards and 0.76 on Wuwang777's 69 logs.
- **Real boxes fill about 103 cells; the banks average about 60.** Item counts are close (34 against 33), so real items are bigger. PLAN.md P1.2 already found this gap on the Tycoon logs, and it holds for Rising Star too.
- **Z is rare in Rising Star.** 2 of 14 boards have one Z, and none has two. The bank puts a Z in 50% of boards. The `ROOMS[50000]` clamp of Z 0–1 and S 2–10 contains every Rising Star board here. Treat that as weak support for keeping a tight Z prior in Rising Star, not as proof. This matches Luke's report that Z is rare there.
- **Tycoon has Z in 11 of 12 boards, with an average of 10.6 S.** That matches Wuwang777's Tycoon logs (1.2 Z, 9.4 S), which further supports that those logs are Tycoon.
- Rising Star has more A than the bank (10.6 against 8.5). C, B and S are close to the bank.
- **No board exceeds `USUAL_TOP`** (8M in Rising Star, 12M in Tycoon). The highest values are 6.78M and 11.68M. `VALUE_BANDS` (1–7M and 3–10M) contains 13 of 14 and 10 of 12 boards. The misses are 0.84M in Rising Star, and 10.35M and 11.68M in Tycoon.

## Loser payout (audit F9), read from the receipts

| Board | Room | Overpay (bid − box) | 25% share | Loser nets | Implied own spend (share − net) |
|---|---|---|---|---|---|
| 2.06-2 | rising_star | 1,380,250 | 345,062 | +254,062, +275,262, +272,862 | 91,000, 69,800, 72,200 |
| 12.06 | rising_star | 1,090,200 | 272,550 | +109,350, -50,000, +138,350 | 163,200, 322,550, 134,200 |
| 142525 | rising_star | 2,722,750 | 680,687 | +477,687, -56,000, +622,887 | 203,000, 736,687, 57,800 |
| 143018 | rising_star | 2,765,450 | 691,362 | -50,000, +633,162, +486,962 | 741,362, 58,200, 204,400 |
| 144300 | rising_star | 457,400 | 114,350 | +42,350, +64,350, +45,150 | 72,000, 50,000, 69,200 |
| 144344 | rising_star | 2,500 | 625 | -60,575, -52,375, -182,975 | 61,200, 53,000, 183,600 |
| 144549 | rising_star | 844,850 | 211,212 | +150,812, +153,012, +5,212 | 60,400, 58,200, 206,000 |
| 143144 | tycoon | 436,150 | 109,037 | -5,963, +9,037, -6,963 | 115,000, 100,000, 116,000 |
| 143356 | tycoon | 1,145,850 | 286,462 | +159,462, +147,462, +132,462 | 127,000, 139,000, 154,000 |
| 143610 | tycoon | 3,104,500 | 776,125 | +356,125, +661,125, +664,125 | 420,000, 115,000, 112,000 |
| 145114 | tycoon | 554,550 | 138,637 | +8,637, +8,637, -114,363 | 130,000, 130,000, 253,000 |

"Implied own spend" is the 25% share minus the displayed net. It is consistent with entry fee plus clue purchases:

- Its minimum is exactly the entry fee: 50,000 in Rising Star (144300) and 100,000 in Tycoon (143144).

So the observed rule is that **each losing seat receives floor(0.25 × (winning bid − box value)), not split, and its displayed net also subtracts its own entry fee and clue spend.** The winner's displayed net is only box value minus winning bid.

Three loser slots (12.06, 142525, 143018) show exactly −50,000 or −56,000. These nets could reflect ineligible seats or additional spending. The screenshots alone cannot distinguish them. This table covers 11 overpayments with complete receipts. A twelfth (144651) lacks one loser net.

The old step deduction would imply spending below the entry fee on 144300. The integrated solver uses `clue_value.loser_share` for clue valuation, ranking and the final quote. It assumes eligibility on every loss. The separate F1 decision about sunk costs remains open.

## Benchmark

The solver benchmark in `tools/solver_comparison/` replays the board *before* the final bid, with its clues and reference range. Settlement screenshots show only the end state, so it cannot run on this data. To benchmark Rising Star, capture the final-auction screen as well, or log games with the app's gameplay log. The value and grade comparison above uses everything a settlement screen provides.

## Reproduce

```sh
unzip new_settlements.zip -d /tmp/settle   # folders new_money/ and tycoon/
OPENBLAS_NUM_THREADS=1 xvfb-run -a python -I tools/settlement_dataset/extract.py /tmp/settle /tmp/settlements.json --jobs 4
python -I tools/settlement_dataset/analyze.py /tmp/settlements.json --wuwang ~/.cache/solver_comparison/zzz-auction
```

This uses the same environment as the app tests: Python 3.12 with numpy 2.5.5, opencv-python-headless, highspy 1.16.1, onnxruntime 1.32.0 and tesserocr 2.13.0. Each image takes about 50 s on one core. `--wuwang` needs `tools/solver_comparison/fetch_inputs.sh`.
