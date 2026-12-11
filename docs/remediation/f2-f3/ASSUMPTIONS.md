# F2/F3: documented assumptions

The F2/F3 corrections are exact *given* the assumptions below. Game-mechanics assumptions (M*) cannot be settled from source code; implementation assumptions (I*) can be settled by the listed checks.

## Unverified game mechanics

| ID | Assumption | Used by | Impact if false | How to verify |
|---|---|---|---|---|
| **M1** | "最高价值 / highest value" means catalog price | Cap fact `全部/单件最高价`, `选中/最高价值`, bank alias `16001[:,1]` | Cap applied to the wrong field | A captured 16001 reveal on a board whose items all become known later: the revealed item must have the maximum catalog price |
| **M2** | Random-selection cards and witness clues choose from **all** items on the board, including already revealed or marked ones | `S_σ(b)` in `selection_weights`; the board-wide cap | **Highest risk.** `RevealCoverage.prefers_unmarked` (`auction_calculator.py:325–375`) shows the original developer believed random reveals prefer unmarked items. If the scope is "unrevealed only", tiles identified before the card must be excluded from S and from the cap | Captures in which the highest-value item was already fully visible before a 16xxx card: does the card ever re-select it? Contingency: add an eligible-row mask to `selection_weights`, and cap only the eligible rows |
| **M3** | Ties at the maximum are broken uniformly at random | `1/|S|` terms | A deterministic tie-break changes tie weights (affects 4–13% of lots) | Repeated captures with known ties |
| **M4** | A reveal visibly changes exactly one item, and the animation completes within observed frames | Tracker identifiability (not yet implemented) | Falls back to the cap-only fact; information lost, no bias | Replay captures (`calculator_replay.py`) |
| **M5** | Separate cards/clues are independent draws given the board | Product of likelihoods | If drawn without replacement, the second draw excludes the first pick | Captures with two selection cards in one auction |
| **M6** | 8401/8106/8402 choose uniformly among the top items | Witness ratio | If the game reports e.g. the most expensive top-grade item, the likelihood is `1[max field ∈ range]` | Captures where the board is later fully known |
| **M7** | 14xxx/15xxx/16xxx choose uniformly among the top items | `选中` likelihood | As M3 | As M3 |

Related, out of scope: generic random reveals 2001–2706 ("随机显示N件") have likelihood `1/C(n,N)` and depend on the unknown item count. They are not modelled.

## Implementation assumptions

| ID | Assumption | Status |
|---|---|---|
| **I1** | `picks` rows follow sorted `state.tiles` order, then hidden items | True in P2–P4/P6 at `7ff1ae8`; the prototype enforces it in P5 |
| **I2** | `SubtotalSampler.draw` returns mass normalised within the group passed to it, so the truncation factor composes correctly | Supported: P4 truncation equals rejection within 0.08%. Keep the regression check |
| **I3** | Bank column `16001[:,1]` is the lot's maximum item price | Verified on all four shipped `.npz` banks (3072×3); ≥ max top-grade price in 100% of lots |
| **I4** | The value-tie count is not available per lot in the bank, so the round-1 tie weight is approximated as 1 | Documented limitation |
| **I5** | `Match.store` de-duplicates identical stat values, so repeated equal witness draws collapse to one fact | Conservative (under-counts evidence); not changed |
| **I6** | `known_state` passes an unknown stat kind through as a `(key, lo, hi)` fact | **Unverified.** Needed only for the tracker's ambiguous-case cap stat (spec §4.5, check V7) |
| **I7** | The existing `receipt_candidates` / no-Z pool pre-filter in `sample_board` biases the layout prior | Latent and out of scope. The F2/F3 fix does not copy this pattern |
