# Proposed F15: the non-conditional `partial_trials` branch drops `layout_mass`

Status: **proposed**. This finding is not part of the F2/F3 fix, and the F2/F3 prototype deliberately leaves the behaviour as it is. It was found while validating the F2/F3 truncation factor. The finding extends the audit in `audits/2026-12-11-english-ocr-audit.md` (F1–F14).

| | |
|---|---|
| Category | Confirmed defect (importance weights discarded) |
| Severity | Low as reached today (confidence/hit-rate display in rounds 0–1); Medium if the branch is reused |
| Confidence | High that the weights are dropped; magnitude not quantified |
| Files | `calculator_trials.py` (`partial_trials`), `calculator_model.py` (`simulated_hit_rate`, `live_price_samples`, `board_price_trials`, `simulate_board`) at `7ff1ae8` |

## Evidence

In `partial_trials` (`calculator_trials.py`, around lines 691–810 at `7ff1ae8`), each proposed layout accumulates a correction factor `layout_mass`:

| Line (approx.) | Factor | Active when |
|---|---|---|
| 704 | `bottom_empty_weight(board, history)`: halves the weight per 12 cell-rounds of contrary dark-cell evidence | always |
| 744 | `completion_mass(...)` | `guide`, which requires `conditional` |
| 761 | `need_peak` keep-ratio `sum(kept)/sum(probabilities)` | `peak`, which requires `board_only` |
| 771 | biased-choice correction `p·Σbiased/(biased·Σp)` | `board_only and not guide` |
| 792 | `sum(odds)` (peak split) | `peak and conditional` |

The two branches then use it differently:

```python
if conditional:
    ...
    mass*=layout_mass/per_layout          # applied
else:
    picks=...; mass=condition_prices(picks,slots,clues,options,item_weights,rng)   # layout_mass never used
```

In the `else` branch, any factor accumulated at lines 704, 761 or 771 is discarded. The samples then follow the *proposal* distribution rather than the target.

## Reachability (traced)

* `conditional=False` reaches `partial_trials` only through `simulate_board ← board_price_trials ← live_price_samples`.
* The only caller passing a value that can be `False` is `simulated_hit_rate` (`calculator_model.py:1491`):
  `conditional = state.turn>=2 or comparable_price_samples(state) is None`.
* So the non-conditional branch runs only when `turn < 2` and the round-1 ABC estimate exists.
* `simulate_board` passes `board_only=state.turn>=2`, which is `False` in that case. As a result, `peak` (line 645, `... if board_only else None`) is `None`, and the biased-choice correction is inactive.

**Live effect today:** only the `bottom_empty_weight(board, history)` factor is lost. The dark-cell history is ignored when computing the simulated hit rate shown for rounds 0–1. This affects displayed confidence, not the valuation interval or bids.

**Latent effect:** if any future caller uses `conditional=False` with `turn >= 2`, the `need_peak` and biased-choice proposals become uncorrected. Those proposals deliberately deviate from the catalog law, so that would bias valuations directly.

## Proposed remediation

Minimal change, in the `else` branch:

```python
mass=condition_prices(picks,slots,clues,options,item_weights,rng)*layout_mass
```

`per_layout` normalisation is not needed here. Every layout in this branch contributes exactly `per_layout` draws, so dividing by it rescales all samples equally.

Compatibility with the F2/F3 prototype: once F15 is fixed, the prototype's `*cap_mass` on that line becomes redundant, because `layout_mass` already contains `cap_mass`. Replace it with `*layout_mass`; do not multiply both.

## Verification

1. **Proposal-correctness check.** Build a turn-2 state, call `partial_trials(..., conditional=False, board_only=True)` and the same with `conditional=True`, on a board that has no price clues. The weighted means should agree within Monte-Carlo error after the fix, and differ before it.
2. **History check.** Build a turn-0/1 state with a non-empty `space.bottom_history` that marks some bottom cells dark over several rounds. Before the fix, `simulated_hit_rate` is independent of the history; after the fix, layouts occupying those cells are down-weighted.
3. **No change elsewhere.** `sample_board` and every `conditional=True` call must be bit-identical before and after.

Magnitude was not measured in this research pass. It depends on how much dark-cell history accumulates in rounds 0–1.
