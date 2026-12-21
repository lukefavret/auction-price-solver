# zzzauctioncalc.com on the benchmark boards (2026-12-12)

[zzzauctioncalc.com](https://zzzauctioncalc.com/) is a Korean fan calculator. It runs fully in the browser and has two tools:

1. **Manual tab** (all languages). You type numeric clues (count, total value, per-item average or total cells, scoped by grade, type or cell count) and an "in-game estimated value floor". It lists up to 8 item combinations that fit the clues and shows a range: the floor plus the min and max value of the clued items. It does not use the board.
2. **Screen-share tab** (Korean page only, hidden on `/en/` and `/ja/`). It reads the game window by screen capture, then runs a Monte Carlo estimator: layouts sampled with shape priors, items drawn with grade and type frequencies per seat ("premium" or "bourgeois"), conditioned exactly on the numeric clues. It reports mean and p10 to p90. It ignores the in-game reference range.

This adapter skips the capture step. It feeds each clean Tycoon board's pre-auction board and parsed clues straight into the screen-share solver (`simulateAutomatic`, seat `bourgeois`, the site's own cell-count estimate) and into the manual tab's search, then scores both against the settled box value.

## Run

```sh
sh tools/solver_comparison/fetch_inputs.sh
sh tools/solver_comparison/zzzcalc/fetch_site.sh  > /tmp/site_sha   # compare with zzzcalc/SITE_SHA256
T=tools/solver_comparison; S=~/.cache/solver_comparison/zzzcalc; O=$T/results/zzzcalc
python3 -I $T/zzzcalc/convert.py $T/results $S/catalog.json $O/boards.json
rm -f /tmp/zc_*.jsonl; for i in 0 1 2 3; do node $T/zzzcalc/run.mjs $S $O/boards.json /tmp/zc_$i.jsonl $i 4 & done; wait
cat /tmp/zc_*.jsonl | sort > $O/site_runs.jsonl
python3 -I $T/zzzcalc/score.py $O/boards.json $O/site_runs.jsonl
python3 -I $T/zzzcalc/cluecheck.py $O/boards.json $O/site_runs.jsonl   # parsed clues against settlement
```

Node 22. About 3 minutes on 4 cores. The site's sampler has a fixed seed, but its layout and draw stages are time-bounded, so results vary a little with CPU load. The site is unversioned. `SITE_SHA256` holds the hashes of the files used for the published run.

## Results on the 63 clean Tycoon boards

| | Boards with an estimate | MAPE | Median APE | Bias | p10 to p90 coverage |
| --- | --- | --- | --- | --- | --- |
| Site, screen-share solver | 38 of 63 | 19.3% | 17.2% | +7.7% | 61% |
| Fork, same 38 boards | 38 | 19.5% | 18.9% | +4.2% | 66% |
| zzz-gavel, same 38 boards | 38 | 21.1% | 14.2% | −15.0% | 68% |
| Fork, all 63 | 63 | 17.9% | 16.0% | +4.7% | 67% |

- Fork minus site on the 38 shared boards: +0.2 points, 95% CI −5.4 to +4.7. No difference.
- **The site returns no estimate on 25 of 63 boards.** 23 of the 25 have a per-item average clue (23 of the 36 boards with one fail). The parsed clues all match the settled boards (144 of 144), so the clues are not the cause. The solver keeps at most 192 sampled geometries (8 passes of 24) and needs at least one to satisfy every numeric clue exactly. An average clue fixes the item count in its scope, and none of the 192 geometries fit. A larger time budget gives the same 192. The fork scores 15.5% MAPE on those 25 boards.
- Its cell-count estimate equals the true count on 42 boards and is low on 21. Using the true count does not help (20.0% MAPE).
- The manual tab's range (floor + clued-item range) contains the truth on 16 of 52 boards, and its midpoint is 58.5% off. It is a combination finder, not a box estimator.

All settled items (2,154) exist in the site's catalog with the same grade, type, shape and price, so the item table matches the fork's data.
