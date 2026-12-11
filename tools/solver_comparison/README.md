# Solver comparison benchmark (2026-12-11)

These scripts produced the numbers in `docs/improvement-plan/PLAN.md`. They compare this fork's estimator with three other solvers on real settled auctions. Raw outputs are in `results/`.

The scripts are analysis tools, not part of the app. Nothing in the app imports them.

## Inputs

`fetch_inputs.sh` clones the three comparison repos at pinned commits into `$INPUTS`, which defaults to `~/.cache/solver_comparison`. It does not touch this repo.

| Name | Repo | Commit | Used for |
| --- | --- | --- | --- |
| `nerou2` | Nerou2/auction-price-solver | `06f729c` | Upstream estimator |
| `zzz-auction` | Wuwang777/zzz-auction | `e2a8569` | 79 match logs in `backtest_data/`, its vision-to-solver adapter, and its port of the engine |
| `zzz-gavel` | JohnathanT55/zzz-gavel | `738748f` | Its independent Monte Carlo engine |

Ground truth: 69 logs have `settled_board.status == "complete"`, meaning the recognized settlement items sum exactly to the game's box value.

## Environment

The scripts need Python 3.12 with these packages:

```sh
pip install mss==10.2.0 numpy==2.5.5 Pillow==13.0.0 rapidocr-onnxruntime==1.4.4 onnxruntime ortools==9.15.6755 highspy==1.16.1 opencv-python-headless
```

The Wuwang777 adapter imports these packages, even though the benchmark does no capture. Run every script with `OPENBLAS_NUM_THREADS=1` and `python -I`.

## Scripts

| Script | What it does |
| --- | --- |
| `fetch_inputs.sh [dir]` | Clones the inputs at their pinned commits |
| `bench.py BACKEND WUWANG_ROOT FORK_ROOT NEROU2_ROOT BUDGET_S OUT.jsonl [noref] [files...]` | Replays each settled log's pre-final-bid board through Wuwang777's adapter (`exact_calc_engine.evaluate_exact_calc`). `BACKEND` is `w`, `luke` or `nerou2`; it chooses whose `calculator_model`, `calculator_live` and `calculator_space` modules are swapped in. `noref` drops the reference range. Writes one JSON line per board. |
| `gavel_bench.py GAVEL_ROOT DATA_ROOT OUT.json` | Runs zzz-gavel's `engine.estimate` on the same boards, with parsed clues and the reference range |
| `synth.py WUWANG_ROOT OUT_DIR` | Builds 136 synthetic observations, sparse and rich, from the real settled layouts. Pass `OUT_DIR` to `gavel_bench.py` as `DATA_ROOT`. For `bench.py`, keep the real Wuwang777 root and list the generated logs as `files...` (for example `$OUT_DIR/backtest_data/*/*_log.json`). |
| `wlogs.py DATA_ROOT` | Summarizes the logs: calibration of the logged predictions and reference-range containment. Writes `results/wrows.json`. |
| `settle.py DATA_ROOT` | Hammer price against box value. Note that `rebate` in the logs is computed by Wuwang777's code, not read from the game. |
| `an.py FILE.jsonl...` | Error, bias, 10–90% coverage and sources for one or more result files |
| `pair.py real\|syn` | Paired comparison on the boards every engine completed, with bootstrap intervals |
| `audit.py` | Splits the fork's extra error over zzz-gavel by sampler outcome (collapsed, fallback, none or sampler) and by Z count |
| `diag.py WUWANG_ROOT FORK_ROOT LOGS...` | Instruments `solve_board` on chosen boards: layouts, draws, layout ESS, attempts, stop reason, room limits |
| `prior.py` | Compares the fork's 50,000-room bank with real settled boards: grade counts, cells and sizes |
| `base.py` | Naive baselines (room median, leave-one-out mean) |

`RESULTS` sets the results directory; it defaults to `results/`. `INPUTS` sets the input directory. `FORK` sets this repo's root.

## Reproduce

```sh
sh tools/solver_comparison/fetch_inputs.sh
I=~/.cache/solver_comparison; T=tools/solver_comparison
for b in w luke nerou2; do
  OPENBLAS_NUM_THREADS=1 python -I $T/bench.py $b $I/zzz-auction . $I/nerou2 8 /tmp/real_$b.jsonl
done
python -I $T/gavel_bench.py $I/zzz-gavel $I/zzz-auction /tmp/gavel.json
python -I $T/an.py /tmp/real_*.jsonl
```

Copy outputs into `results/` under the same names before running `pair.py` or `audit.py`.

## Known limits

- The zzz-gavel results were refreshed on 2026-12-11 after a review fix to `gavel_bench.py`. It now passes fully revealed items as catalog ids, gives dashed items unknown dimensions, and turns "show all items of a category or grade" clues into `full_categories` and `full_qualities`. gavel's real-board MAE went from 21.8% to 20.4%. The synthetic results did not change.

- The inputs come from Wuwang777's vision pipeline and adapter, not from this fork's evidence builder.
- Four boards with a whole-box per-cell average clue fail in the adapter for `luke` and `nerou2`. The adapter's `current_distribution` call has a different signature, so paired comparisons use 65 boards.
- Some fallback paths are time-bounded, so results vary with CPU load. The published runs used an 8 s budget with 4 jobs on 4 cores.
- The data covers one player over two days, and 68 of the 69 settled boards are from New Money. Board 173619 has a misread board, with 2 phantom Z items, and an inconsistent L.
