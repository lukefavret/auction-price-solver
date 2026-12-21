"""Clue-auction ceilings from expected value of information: analytic and simulated checks."""
import unittest
from unittest.mock import patch

import numpy as np

from clue_value import DENIAL_BASIS, final_payoff, information_value, max_clue_bid
from calculator_model import clue_bid, offers_for, state_for, final_quote
from clue_context import payoff as context_payoff
from match import Match

ROOM = 100_000
STEP = 500_000


def perfect_binary_clue(high=1_000_000.):
    truth = np.array([0., high])
    return np.ones(2), ((1., np.full(2, high/2), truth, truth),)


class AnalyticTests(unittest.TestCase):
    def test_perfect_clue_is_worth_half_the_threshold(self):
        weights, paths = perfect_binary_clue()
        for threshold in (80_000., 300_000., 450_000.):
            with self.subTest(threshold=threshold):
                value, error = information_value(weights, [threshold], STEP, paths, compensation=0)
                self.assertAlmostEqual(value, threshold/2)
                result = max_clue_bid(weights, [threshold], STEP, paths, compensation=0)
                self.assertEqual(result.ceiling, int(threshold/2)-100)
                self.assertGreater(result.information_value-result.ceiling, 0)
                self.assertLessEqual(result.information_value-(result.ceiling+100), 0)

    def test_compensation_for_losing_enters_both_branches(self):
        # Threshold above the uninformed estimate: without the clue we never
        # win and are compensated on the zero warehouse; with it we win the
        # valuable one and still collect on the zero warehouse.
        weights, paths = perfect_binary_clue()
        threshold = 600_000.
        value, _ = information_value(weights, [threshold], STEP, paths, compensation=.25)
        self.assertEqual(value, 200_000.)

    def test_f9_receipts_and_wallet_forced_loss(self):
        # Settlement 144300 and 143144. Both premiums are smaller than
        # two ticks. The second share has a fractional coin to discard.
        for bid, truth, step, share in [(2_802_600, 2_345_200, 250_000, 114_350),
                                        (5_067_000, 4_630_850, STEP, 109_037)]:
            with self.subTest(bid=bid):
                for payoff in (final_payoff, context_payoff):
                    np.testing.assert_array_equal(
                        payoff([0, bid, 0, 0], [truth, truth, bid, bid+1], [bid], step),
                        [share, truth-bid, 0, 0])
                self.assertEqual(final_payoff([bid], [truth], [bid], step, budget=bid-1)[0], share)

    def test_f9_round_each_loss_before_averaging(self):
        # The two shares are 0 and 1, not 0.75 and 1.75.
        self.assertEqual(final_payoff([0], [100], [103, 107], STEP)[0], .5)

    def test_f9_final_quote_floors_before_averaging(self):
        final = dict(highest=4_100_000, leading=False, left=3, seconds=10, step=STEP)
        values = np.array([4_099_997, 4_099_989])
        # Floor each outcome (0 and 2) before averaging. Rounding 1.75
        # after taking the mean would display two coins instead of one.
        quote = final_quote((min(values), max(values)), '', ROOM, final, 0, 10_000_000,
                            4_099_993, samples=(values, np.ones(2), None))
        self.assertTrue(quote.text.endswith('补偿 1'), quote.text)

    def test_f9_clue_can_avoid_overpay_and_collect_share(self):
        weights, paths = perfect_binary_clue()
        # Half the time a 300k loss becomes a 75k payout.
        result = max_clue_bid(weights, [300_000.], STEP, paths)
        self.assertEqual(result.information_value, 187_500)
        self.assertEqual(result.ceiling, 187_400)

    def test_uninformative_clue_has_zero_ceiling(self):
        truth = np.array([0., 1_000_000.])
        paths = ((1., np.full(2, 500_000.), np.full(2, 500_000.), truth),)
        result = max_clue_bid(np.ones(2), [300_000.], STEP, paths)
        self.assertEqual((result.ceiling, result.information_value), (0, 0.))

    def test_remaining_budget_after_the_clue_limits_its_price(self):
        weights, paths = perfect_binary_clue()
        threshold = 300_000.
        # Unconstrained, the clue is worth 150,000. With 400,000 coins left,
        # paying more than 100,000 leaves too little to win at 300,000.
        free = max_clue_bid(weights, [threshold], STEP, paths, compensation=0)
        tight = max_clue_bid(weights, [threshold], STEP, paths, wallet=400_000, compensation=0)
        self.assertEqual(free.ceiling, 149_900)
        self.assertEqual(tight.ceiling, 100_000)
        self.assertTrue(tight.budget_limited)
        self.assertFalse(free.budget_limited)
        # Paying 100,100 would forfeit the final bid entirely.
        self.assertLess(information_value(weights, [threshold], STEP, paths, wallet=400_000,
                                          price=100_100, compensation=0)[0], 0)
        # When the wallet cannot cover the threshold either way, the clue is worthless.
        broke = max_clue_bid(weights, [threshold], STEP, paths, wallet=250_000, compensation=0)
        self.assertEqual(broke.ceiling, 0)

    def test_ceiling_matches_exhaustive_search_including_non_monotone_value(self):
        rng = np.random.default_rng(5)
        unit = 10_000
        for case in range(40):
            n = 12
            truth = rng.uniform(0, 2_000_000, n)
            before = truth+rng.normal(0, 700_000, n)
            after = truth+rng.normal(0, 200_000, n)
            thresholds = np.sort(rng.uniform(200_000, 1_800_000, 4)).round(-4)
            wallet = int(rng.uniform(300_000, 2_200_000)//unit*unit)
            paths = ((1., before, after, truth),)
            weights = rng.uniform(.5, 1.5, n)
            expected = max([price for price in range(0, wallet+unit, unit)
                            if information_value(weights, thresholds, STEP, paths, wallet=wallet,
                                                 price=price)[0] > price], default=0)
            with self.subTest(case=case):
                self.assertEqual(max_clue_bid(weights, thresholds, STEP, paths, wallet=wallet,
                                              unit=unit).ceiling, expected)

    def test_ceiling_is_monotone_in_wallet(self):
        weights, paths = perfect_binary_clue()
        thresholds = [100_000., 300_000., 500_000.]
        ceilings = [max_clue_bid(weights, thresholds, STEP, paths, wallet=w).ceiling
                    for w in (100_000, 350_000, 600_000, 1_000_000, None)]
        self.assertEqual(ceilings, sorted(ceilings))

    def test_denial_value_is_reported_separately_and_not_added(self):
        weights, paths = perfect_binary_clue()
        result = max_clue_bid(weights, [300_000.], STEP, paths, compensation=0)
        self.assertIsNone(result.denial_value)
        self.assertEqual(result.denial_basis, DENIAL_BASIS)
        self.assertEqual(result.ceiling, 149_900)


class SimulatedAuctionTests(unittest.TestCase):
    """Repeated auctions with a Gaussian prior and a noisy clue.

    The posterior mean is analytic, so the paired-sample ceiling can be
    checked against fresh, independently simulated auctions."""

    mean, sd, noise = 3_000_000., 1_000_000., 600_000.
    thresholds = np.array([2_000_000., 2_500_000., 3_000_000., 3_500_000., 4_000_000.])

    def world(self, n, seed):
        rng = np.random.default_rng(seed)
        truth = rng.normal(self.mean, self.sd, n)
        signal = truth+rng.normal(0, self.noise, n)
        gain = self.sd**2/(self.sd**2+self.noise**2)
        after = self.mean+gain*(signal-self.mean)
        return truth, np.full(n, self.mean), after

    def realized_gain(self, price, wallet, seed=99):
        truth, before, after = self.world(200_000, seed)
        bought = final_payoff(after, truth, self.thresholds, STEP, wallet-price)
        skipped = final_payoff(before, truth, self.thresholds, STEP, wallet)
        return float(np.mean(bought-skipped))-price, float(np.std(bought-skipped)/np.sqrt(len(truth)))

    def test_buying_below_the_ceiling_raises_net_profit_and_above_lowers_it(self):
        truth, before, after = self.world(20_000, 7)
        for wallet in (10_000_000, 3_300_000):
            with self.subTest(wallet=wallet):
                result = max_clue_bid(np.ones(len(truth)), self.thresholds, STEP,
                                      ((1., before, after, truth),), wallet=wallet)
                self.assertGreater(result.ceiling, 0)
                margin = 4*result.standard_error+5_000
                below, below_error = self.realized_gain(max(0, result.ceiling-margin), wallet)
                above, above_error = self.realized_gain(result.ceiling+margin, wallet)
                self.assertGreater(below, -3*below_error)
                self.assertLess(above, 3*above_error)
                self.assertGreater(below, above)

    def test_tighter_wallet_lowers_the_ceiling(self):
        truth, before, after = self.world(20_000, 11)
        paths = ((1., before, after, truth),)
        rich = max_clue_bid(np.ones(len(truth)), self.thresholds, STEP, paths, wallet=10_000_000)
        poor = max_clue_bid(np.ones(len(truth)), self.thresholds, STEP, paths, wallet=3_300_000)
        self.assertLess(poor.ceiling, rich.ceiling)


class OfferIntegrationTests(unittest.TestCase):
    def setUp(self):
        clue_bid.cache_clear()
        self.addCleanup(clue_bid.cache_clear)
        self.state = state_for([], [], 8, entry=ROOM, turn=2)
        self.frame = dict(stage='线索拍卖', offers=[dict(id=16001, slot=1, cost=20_000)])

    def ceiling(self, wallet, spent=None):
        session = Match()
        session.turn, session.wallet, session.spent = 2, wallet, spent
        row, = offers_for(self.frame, session, self.state, (0, 8_000_000))
        return row

    def test_sunk_costs_do_not_change_the_clue_ceiling(self):
        rows = [self.ceiling(5_000_000, spent) for spent in (0, 120_000, 900_000)]
        self.assertEqual(len({row['clue_bid_ceiling'] for row in rows}), 1)

    def test_live_ceiling_respects_the_remaining_wallet_and_reports_its_error(self):
        free, poor = self.ceiling(None), self.ceiling(2_500_000)
        self.assertGreater(free['clue_bid_ceiling'], 0)
        self.assertLess(poor['clue_bid_ceiling'], free['clue_bid_ceiling'])
        self.assertTrue(poor['clue_budget_limited'])
        self.assertGreaterEqual(free['clue_value_error'], 0)
        self.assertIsNone(free['clue_denial_value'])
        self.assertLess(free['clue_bid_ceiling'], free['clue_information_value']+1)


if __name__ == '__main__':
    unittest.main()
