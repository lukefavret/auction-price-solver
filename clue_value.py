"""Maximum rational bid for an auctioned clue from its expected value of information.

The clue is worth what it changes in the final warehouse decision, measured
in expected coins on the same sampled warehouses with and without it:

    EVOI(p) = E[payoff(after-clue estimate, budget W - p)]
              - E[payoff(before-clue estimate, budget W)]

Buying at price ``p`` changes expected net profit by ``EVOI(p) - p``. The
maximum rational bid is the highest legal price at which that change is
strictly positive. Coins already spent on entry or earlier clues are paid in
both branches and never enter the comparison. Paying for the clue reduces the
wallet available for the final bid, which is why EVOI depends on ``p``.

Mechanics used here that the final-bid code already relies on: the wallet
limits the final bid, entry and earlier purchases are sunk, and the final
bid moves on a fixed grid.

Settlement receipts (tools/settlement_dataset, F9) support a whole-coin
share of the positive overpayment for each eligible loser. Three seats
had unexplained nets. The model assumes eligibility on every loss.

Model assumptions:

* Rival final bids are represented by fixed thresholds taken from the
  quantiles of comparable warehouse values (``calculator_model``), and they do
  not react to who holds the clue.
* The player wins at a threshold when the estimate reaches it and the wallet
  covers it. The same threshold represents the winning price on a loss.
* The estimates before and after the clue are cross-fitted regressions on
  the room's synthetic bank, standing in for posterior means.

Denial value: winning a clue also keeps it from a rival. Under the threshold
model rival bids are exogenous, so denying them the clue changes nothing and
the modeled denial value is zero by construction. Any positive denial value
needs an opponent-response model that has not been verified. It is reported
separately as unmodeled and never added to the ceiling.
"""
from dataclasses import dataclass

import numpy as np

LOSER_COMPENSATION = .25
DENIAL_BASIS = 'unmodeled: rival bids are exogenous thresholds in the payoff model'


def loser_share(bid, truth, compensation=LOSER_COMPENSATION):
    """Gross coins per eligible loser, rounded separately for each outcome."""
    return np.floor(compensation * np.maximum(0, bid - truth))


def final_payoff(estimate, truth, thresholds, step, budget=None, compensation=LOSER_COMPENSATION):
    """Mean final-auction payoff over the representative thresholds.

    Keep step for caller compatibility. The price grid has already been
    applied to the thresholds and does not reduce the settlement premium.
    """
    thresholds = np.asarray(thresholds, dtype=float)
    win = np.asarray(estimate, dtype=float)[:, None] >= thresholds
    if budget is not None:
        win &= thresholds <= budget
    truth = np.asarray(truth, dtype=float)[:, None]
    share = loser_share(thresholds, truth, compensation)
    value = np.where(win, truth - thresholds, share)
    return value.mean(1)


def information_value(weights, thresholds, step, paths, *, wallet=None, price=0,
                      compensation=LOSER_COMPENSATION):
    """Expected coin improvement from the clue at a given price, and its paired error."""
    w = np.asarray(weights, dtype=float)
    w = w/w.sum()
    after_budget = None if wallet is None else wallet-price
    difference = sum(p*(final_payoff(after, truth, thresholds, step, after_budget, compensation) -
                        final_payoff(before, truth, thresholds, step, wallet, compensation))
                     for p, before, after, truth in paths)
    mean = float(w@difference)
    return mean, float(np.sqrt(np.sum((w*(difference-mean))**2)))


@dataclass(frozen=True)
class ClueValue:
    ceiling: int
    information_value: float
    standard_error: float
    unconstrained_value: float
    budget_limited: bool
    denial_value: float | None = None
    denial_basis: str = DENIAL_BASIS


def max_clue_bid(weights, thresholds, step, paths, *, wallet=None, unit=100,
                 compensation=LOSER_COMPENSATION):
    """Highest multiple of ``unit`` whose expected net gain ``EVOI(p) - p`` is positive.

    A zero ceiling means no positive price is justified. Ties are not bought."""
    def value(price, budget):
        return information_value(weights, thresholds, step, paths, wallet=budget,
                                 price=price, compensation=compensation)

    def search(budget):
        # EVOI(p) is a step function: a threshold t stays winnable while
        # p <= budget - t. Within each step EVOI is constant and EVOI - p
        # falls, but a step down in EVOI can also remove an unprofitable win,
        # so EVOI need not fall monotonically. Check every step.
        if budget is None:
            uppers = [None]
        else:
            if budget < unit:
                return 0
            uppers = sorted({budget-t for t in np.asarray(thresholds, dtype=float).ravel()
                             if 0 <= budget-t < budget} | {budget})
        best, lower = 0, -1.
        for upper in uppers:
            top = None if upper is None else int(upper//unit)*unit
            if top is not None and top <= lower:
                lower = upper
                continue
            gain = value(top if top is not None else 0, budget)[0]
            affordable = int(np.ceil(gain/unit))*unit-unit if gain > 0 else 0
            price = affordable if top is None else min(top, affordable)
            if price > lower and price > best:
                best = price
            lower = upper
        return best

    ceiling = search(wallet)
    at_ceiling, error = value(ceiling, wallet)
    unconstrained = value(0, None)[0]
    limited = wallet is not None and ceiling < search(None)
    return ClueValue(ceiling, at_ceiling, error, unconstrained, budget_limited=limited)
