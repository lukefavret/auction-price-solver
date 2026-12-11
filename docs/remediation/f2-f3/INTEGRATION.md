# F2 and F3 integration review

The prototype artifacts were reviewed at `d335c6c7ed1ccf6a35cb4817d48641eb118b0ae0`. The integration worktree starts from `english-ocr` at `562aa60`, including the F7 and F8 changes and automatic settlement logging. The prototype patch was reproduced in a separate detached checkout.

## Findings

For a board with eligible maximum set S, a uniformly sampled witness matches with probability `matches / |S|`. The likelihood of an identified tile is `1[tile ∈ S] / |S|`. An existence test and the fraction agree whenever no eligible item matches or all eligible items match, including the single-item case. With mixed matches, the indicator overweights the board by `|S| / matches`. The resulting change in expected total can have either sign across different board populations. The toy example and supplied bank illustrations show specific upward shifts.

The caps follow from a confidently matched selected item under the all-items selection assumption. Candidate extrema give valid outer bounds, and the sampler still tests the drawn identity against every eligible item. For each fixed layout, restricting each slot pool and multiplying by the product of its retained prior mass fractions restores the joint mass of the accepted proposals. The conditional witness proposal keeps its existing probability of finding a witness and applies the fraction once to its accepted draw. The combined likelihood for multiple distinct observations assumes conditional independence. Existing deduplication loses multiplicity for repeated equal receipts or identical tile-selector pairs. The observation log retains the underlying events where captured.

Three prototype details required changes:

- The grouped fallback drew from singleton pools and advanced the RNG even with no new evidence. On the fixture the original no-selection mean was 2,764,321 and the prototype mean was 2,883,499. The integration restores 2,764,321 in the original path. Its experimental grouped path splits by selector field, enforces actual selected-slot dominance at each candidate level, and rejects incompatible draws before publishing. Group selection still uses the existing MIP catalog preference and yields a heuristic distribution.
- Indexed facts now share the anchor sort order even for identical tile keys with different selector events. Category feasibility tests consider all applicable positions when identical tile keys obscure which position was queried.
- An ambiguous reveal does not establish an exhaustive candidate set. The tracker records the before and after boards and the unresolved attribution without inferring a restrictive cap. A positively associated target is reattached by position on each forecast. Infeasible hypotheses are dropped or routed to the ordinary fallback. No inference is added for an offer alone.

The bank path can use the `16001[:,1]` alias as a synthetic maximum proxy and the existing `peak_items` data for grade witnesses. In each shipped bank the proxy is at least the largest observed top-grade price. This consistency check does not independently prove the alias against a full item list. The bank does not provide value-tie multiplicity or a usable largest-item witness likelihood. The experiment routes largest-item evidence to board sampling when the comparable-bank path cannot represent it. The located, counted, partial and grouped catalog paths apply the trial likelihood. F7 still requires weighted draws for a probability. F8 still uses the ordinary valuation-clue eligibility and ranking state. The F1 quote formula is unchanged.

## Reproduction

Run this from the integration worktree with the project's Python environment. On Linux the same commands can use the Windows-independent dependencies installed in the sibling checkout.

```sh
PYTHONPATH=. OPENBLAS_NUM_THREADS=1 python docs/remediation/f2-f3/f2_f3_synthetic_tests.py
OPENBLAS_NUM_THREADS=1 python -m unittest discover -s tests -v
```

All seven prototype analytic tests passed on the original patched artifact and on the integration. The integration suite ran 23 tests with one expected failure for F1. Reproduced means for the supplied no-clue, truncation, and rejection comparisons:

| Path | Original without reveal | Truncation | Rejection | Difference |
| --- | ---: | ---: | ---: | ---: |
| Live sampler | 2,557,736 | 329,093 | 328,751 | 0.10% |
| Counted enumeration | 623,833 | 276,863 | 276,642 | 0.08% |
| Retained non-conditional simulator | 2,728,531 | 325,173 | 327,436 | 0.69% |

The six-row 180k maximum fixture had ordinary bank means of 6.31M (generic) and 3.06M (Tycoon). Neither bank yielded an accepted corrected comparable forecast after enforcing the hard maximum filter and the existing effective-sample threshold. The integration uses board sampling in this case.

The prototype witness harness reproduced 5,977,276 versus 5,076,030 at 1.1M and 5,824,832 versus 5,156,457 at 1.5M for indicator versus ratio. The grouped prototype's 1.1M fixture produced 3,204,834 in this run compared with the reported 3,349,130. Its timed MIP can return different legal scenarios. The integrated grouped maximum fixture produced 412,739 across nine scenarios after enforcing selected-slot support. The prototype produced 554,810 across twelve. These are synthetic fixtures and do not establish game mechanics or improved gameplay accuracy.

## Collecting empirical evidence

Launch the integration worktree with the normal Windows command and one of these environment settings:

| Setting | Behavior |
| --- | --- |
| Unset | Original valuation and bid behavior. Automatic selection observations are collected with gameplay logging. |
| `AUCTION_SELECTION_EXPERIMENT=shadow` | Original displayed estimate. When a final board has usable selection evidence, attempt one paired forecast per auction. |
| `AUCTION_SELECTION_EXPERIMENT=1` | Use the experimental inference for applicable forecasts and attempt the same paired run. This can change the valuation used as input to the existing bid rule. |

Play with the game visible and wait for the verified receipt before pressing **Next**. The existing local `auctions.jsonl` contains the pre-solver OCR observations, before and after marks for attributable reveals, card IDs and receipt status, witness values and sources, and settlement image references. The selection records label ambiguous, unobserved and concurrent changes explicitly. A `selection_pair` contains both input states, the observation checkpoint, methods, means, bands, hit percentages, draw counts, and completion and fallback status. Each paired search has the normal time budget and runs asynchronously. A changing board or early settlement can leave one result missing or incomplete. Filter scoring to matching conditioning branches and usable completed predictions. The displayed estimate, shadow predictions, and settlement observations are distinct records.

For M1 and M2, look for cards awarded after the maximum item has already been exposed and compare the selected target with all items visible at settlement. For M3, M6 and M7, record tied maxima and which item or field was selected. For M4, compare confirmed before and after observations and note missed animations or concurrent skills. For M5, use auctions with multiple awards and keep repeat selections distinguishable. Final grade and item-identity review can still require the saved warehouse crop, especially for ambiguous artwork. No real Windows gameplay capture was available in this environment.
