# F15 independent review

**Confirmed in the retained non-conditional sampler. No current overlay impact was found.**

The non-conditional branch of `partial_trials` builds `layout_mass` but discards it when assigning mass from `condition_prices`. I ran the same seeded board twice with a replacement bottom-edge weight of 0.05 for odd-occupancy layouts and 1.0 for even layouts. Non-conditional totals and masses were identical. Conditional totals were identical and their masses changed. This reproduces the missing correction independently of either F2 or F3.

The prototype's reachability claim predates the current F7/F8 baseline. A repository-wide search finds only the definition of `simulated_hit_rate`. The live worker and reachable live simulation callers use conditional sampling. The missing factor remains relevant if a caller restores or reuses the non-conditional branch. This branch retains the F2 cap factor separately. A future F15 patch must apply each factor once and verify a layout-dependent history case, plus unchanged conditional results. F15 was left unchanged in this integration.
