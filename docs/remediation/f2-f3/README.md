# F2 / F3 remediation research

This folder holds the research package for audit findings **F2** (revealed-maximum constraints are missing) and **F3** (random-selection witness clues are scored with an indicator instead of a ratio), from `audits/2026-12-11-english-ocr-audit.md`.

* Branch: `research/f2-f3`, created from the audited commit `7ff1ae8`.
* **No production code is changed on this branch.** The fix exists only as a patch file.
* The reveal tracker (spec §4.5) is specified but **not implemented**.

| File | Contents |
|---|---|
| `f2-f3-spec.md` | Implementation specification: traced paths, maths, analytic examples, code changes, interactions, measured validation, checklist |
| `f2-f3-prototype.diff` | Prototype patch against `7ff1ae8` (`calculator_trials.py`, `calculator_model.py`, `calculator_groups.py`); `git apply`-able |
| `f2_f3_synthetic_tests.py` | 7 unit/analytic tests. They pass only on a patched tree. The name avoids pytest auto-discovery |
| `e2e.py`, `e2e_w.py`, `e2e_c.py`, `e2e_g.py`, `e2e_nc.py` | End-to-end harnesses for live paths P3, P3 (witness), P4, P5 and P6 |
| `ASSUMPTIONS.md` | Unverified game mechanics (M1–M7) and implementation assumptions (I1–I7) |
| `F15-layout-weight-defect.md` | Proposed separate finding F15, found during this work |

## Reproduction

Use a throwaway detached worktree, so that neither this branch nor `english-ocr` is modified. Requirements: `numpy` and `highspy`, as in `requirements.txt`.

```bash
git worktree add --detach /tmp/f2f3-proto research/f2-f3
```

```bash
cd /tmp/f2f3-proto && git apply docs/remediation/f2-f3/f2-f3-prototype.diff
```

```bash
cd /tmp/f2f3-proto && PYTHONPATH=. python3 docs/remediation/f2-f3/f2_f3_synthetic_tests.py
```

Expected: 7 lines, each starting with `PASS`.

Run the end-to-end harnesses from the worktree root. Each takes up to ~25 s, because the live sampler runs to its deadline:

```bash
cd /tmp/f2f3-proto && for m in none trunc reject; do python3 docs/remediation/f2-f3/e2e.py $m | tail -1; done
```

Clean up afterwards:

```bash
git worktree remove --force /tmp/f2f3-proto
```

To obtain the unpatched baselines (the `none` mode and `old` witness numbers on the original code), run the same harnesses in a second worktree without applying the diff. Note that `f2_f3_synthetic_tests.py` fails on an unpatched tree by design.

## Expected outputs (measured; fixed seeds)

Board: S jewelry 1×1 180k (catalog index 326) and A clothing 1×1 20.5k (index 352), 3 rows unless noted.

| Harness | Command args | Expected |
|---|---|---|
| P3 live `sample_board`, 16001 reveal | `e2e.py none` / `trunc` / `reject` | mean 2,557,736 (72 layouts) / 329,093 (208) / 328,751 (139) |
| P4 counted enumeration | `e2e_c.py none` / `trunc` / `reject` | 623,833 / 276,863 (n 512) / 276,642 (n 301) |
| P6 non-conditional | `e2e_nc.py none` / `trunc` / `reject` | 2,728,531 / 325,173 / 327,436 |
| P3 witness, 4 rows | `e2e_w.py old 1100000` / `new 1100000` | 5,977,276 / 5,076,030 |
| | `e2e_w.py old 1500000` / `new 1500000` | 5,824,832 / 5,156,457 |
| P5 MIP fallback | `e2e_g.py nosel` / `sel` / `1100000` | 2,883,499 / 554,810 / 3,349,130 |

Acceptance criteria:

* truncation (`trunc`) and rejection (`reject`) agree within 1%;
* `none` on the patched tree is bit-identical to the unpatched tree.

Numbers can move slightly if the time-sliced sampler is starved of CPU, because it publishes when its deadline expires. The `trunc`/`reject` agreement is the meaningful check, not the last digit.

## Scope notes

* F15 is documented only. The prototype keeps the `7ff1ae8` behaviour of that branch, and multiplies only the F2/F3 truncation factor there.
* Out of scope:
  * the tracker implementation;
  * generic N-item random reveals (2001–2706);
  * the latent `receipt_candidates` pre-filter bias (I7 in `ASSUMPTIONS.md`).
