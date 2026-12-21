"""Headless valuation baselines and known failures for F1, F7 and F8."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from time import monotonic
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from calculator_live import BoardSearch, sample_board
from calculator_model import (
    clue_bid,
    comparable_price_samples,
    current_distribution,
    final_quote,
    offers_for,
    price_distribution,
    state_for,
    summarize_trials,
)
from calculator_replay import Display, load_replay, write_replay
from hud_theme import clue_priority
from match import Match

if sys.platform == 'win32':
    from auction_calculator import CLUE_CATALOG, Calculator, Panel, settled_band, shop_rows
else:
    # Only the desktop adapters need Windows. Exercise the real preview and
    # shop row builders without starting the capture thread or opening Tk.
    windows_adapters = {
        'calculator_backdrop': SimpleNamespace(CalculatorBackdrop=None),
        'source': SimpleNamespace(GameSource=None, find_game=None, u=None),
    }
    with patch.dict(sys.modules, windows_adapters):
        from auction_calculator import CLUE_CATALOG, Calculator, Panel, settled_band, shop_rows


ROOM = 100_000
FINAL = dict(highest=4_100_000, leading=False, left=3, seconds=10, step=500_000)


def two_item_board():
    clues = [dict(scope='全部', kind=kind, value=2) for kind in ('件数', '占格')]
    marks = [dict(x=1, y=1, w=1, h=1, q='A')]
    return state_for(clues, marks, 3, entry=ROOM, turn=2), clues, marks


class FinalBidTests(unittest.TestCase):
    @unittest.expectedFailure
    def test_f1_bid_improves_expected_result_after_sunk_costs(self):
        value = 4_700_000
        quote = final_quote((value, value), '线索已确定', ROOM, FINAL, 60_000, 50_000_000, value)
        self.assertEqual(quote.bid, 4_600_000)

    def test_f1_tied_pass_and_unaffordable_bids_stay_blocked(self):
        values = np.array([2_500_000, 7_100_000])
        weights = np.array([0.5, 0.5])
        # At 4.6M the win and pass both return 200k before the common costs.
        quote = final_quote((2_500_000, 7_100_000), '本盘组合推演', ROOM, FINAL, 0,
                            50_000_000, 4_800_000, samples=(values, weights, None))
        self.assertIsNone(quote.bid)
        for wallet, expected in ((4_599_999, None), (4_600_000, 4_600_000)):
            with self.subTest(wallet=wallet):
                quote = final_quote((4_800_000, 4_800_000), '线索已确定', ROOM, FINAL,
                                    60_000, wallet, 4_800_000)
                self.assertEqual(quote.bid, expected)


class HitProbabilityTests(unittest.TestCase):
    def test_f7_quick_preview_has_no_probability_from_bounds(self):
        state, clues, marks = two_item_board()
        view, _ = Calculator.initial_view(SimpleNamespace(clue_notice=''), state, marks, clues,
                                          {'stage': '公共线索'}, ROOM, '', None)
        self.assertIsNone(view.reliability_pct)

    def test_f7_trial_summary_uses_outcome_mass(self):
        # Both sets span 100 to 300 and have mean 200. The common +/-10% window
        # contains 62/64 outcomes in one sample and zero in the other.
        weights = np.full(64, 1 / 64)
        samples = ((np.array([100] + [200] * 62 + [300]), 96.875),
                   (np.array([100, 300] * 32), 0.0))
        observed = [summarize_trials((values, weights, None), (100, 300))[1].reliability_pct
                    for values, _ in samples]
        self.assertEqual(observed, [probability for _, probability in samples])

    def test_f7_replay_keeps_weighted_grid_probability_and_hides_legacy_tick_share(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'last-settlement.json'
            common = dict(reliability_pct=20.0, reliability_tolerance_pct=10, hit_window=(180, 220))
            write_replay(path, [Display('最终拍卖', reliability_source='盘面格均候选', **common),
                                Display('结算', reliability_source='盘面区间等权粗估',
                                        action='拍前期望 200 · 盘面区间等权粗估 20.0%', **common)])
            grid, legacy = load_replay(path)
            self.assertEqual(grid.reliability_pct, 20.0)
            self.assertIsNone(legacy.reliability_pct)
            self.assertNotIn('20.0%', legacy.action)

    def test_f7_exact_settlement_reports_match_without_probability(self):
        state = state_for([dict(scope='全部', kind='总价', value=3_000_000)], [], 8, entry=ROOM)
        exact = price_distribution(state, prior_only=True)
        self.assertEqual(settled_band(exact, 3_000_000), '实价与拍前确定值一致')

    def test_f7_round_one_and_live_sampling_use_weighted_hits(self):
        prior_state = state_for([], [], 8, entry=ROOM, turn=1)
        prior = price_distribution(prior_state, prior_only=True)
        self.assertEqual(prior.reliability_source, '首轮盘面推估')
        prior_values, prior_weights, _ = comparable_price_samples(prior_state)

        state, _, _ = two_item_board()
        deadline = monotonic() + 14
        job = BoardSearch(None, deadline)
        sample_board(state, job, deadline)
        live = job.result.distribution
        self.assertEqual(live.reliability_source, '本盘组合推演')
        live_values, live_weights, _ = job.result.samples

        for distribution, values, weights in ((prior, prior_values, prior_weights),
                                               (live, live_values, live_weights)):
            with self.subTest(source=distribution.reliability_source):
                hit = np.abs(values - distribution.mean) <= 0.10 * distribution.mean
                self.assertAlmostEqual(distribution.reliability_pct, 100 * weights[hit].sum())

    def test_f7_weighted_hit_is_not_the_unweighted_sample_fraction(self):
        values = np.array([100, 200, 300])
        distribution = current_distribution(values, [1, 8, 1], 'sample')
        self.assertEqual(distribution.mean, 200)
        self.assertAlmostEqual(distribution.reliability_pct, 80)


class ClueRankingTests(unittest.TestCase):
    def test_f8_paid_clues_for_a_known_total_are_not_recommended(self):
        offers = [dict(id=cid, slot=slot, cost=cost)
                  for slot, (cid, cost) in enumerate(((16001, 300_000), (3005, 250_000),
                                                      (8206, 200_000)), 1)]
        session = Match()
        session.turn = 1
        state = state_for([dict(scope='全部', kind='总价', value=3_000_000)], [], 8, entry=ROOM, turn=1)
        quotes = offers_for(dict(stage='线索购买', offers=offers), session, state, (3_000_000, 3_000_000))
        rows = shop_rows(offers, quotes)
        promoted = [row['slot'] for row in rows if clue_priority(row['rank'])]
        self.assertEqual(promoted, [])

    def test_f8_stale_paid_rank_is_suppressed_and_free_offer_remains(self):
        paid = dict(cid=16001, slot=1, cost=300_000, eligible=True, rank='首选')
        free = dict(id=3005, slot=2, cost=0)
        quote = dict(cid=3005, slot=2, cost=0, eligible=True, gross=0, gain=0)
        rows = shop_rows([free], [quote], [paid], suppress_paid=True)
        self.assertEqual([row['slot'] for row in rows if clue_priority(row['rank'])], [2])
        self.assertFalse(clue_priority(shop_rows([], [], [paid], suppress_paid=True)[0]['rank']))

    def test_auction_ceiling_uses_supported_coin_payoff_before_the_ranking_blend(self):
        offer = dict(id=16001, slot=1, cost=20_000)
        frame = dict(stage='线索拍卖', offers=[offer])
        session = Match()
        session.turn = 2
        state = state_for([], [], 8, entry=ROOM, turn=2)
        # Two equally likely warehouses worth 0 or 1,000,000, one rival threshold
        # of 80,000 and a clue that reveals which. On the empty warehouse
        # the clue converts an 80k loss to a 20k share. EVOI = 0.5 * 100k.
        truth = np.array([0., 1_000_000.])
        paths = ((1., np.full(2, 500_000.), truth, truth),)
        analytic = (np.ones(2), np.array([80_000.]), 500_000, np.zeros(2), paths, False)
        clue_bid.cache_clear()
        self.addCleanup(clue_bid.cache_clear)
        with patch('calculator_model.sequence_returns', return_value={16001: (180_000, 1)}), \
                patch('calculator_model.decision_paths', return_value=analytic):
            for sparse in (False, True):
                with self.subTest(sparse=sparse), patch('calculator_model.marginal_outcome',
                                                      return_value=(300_000, 40_000, sparse)):
                    row, = offers_for(frame, session, state, (0, 4_000_000))
                    self.assertGreater(row['gross'], 40_000)
                    self.assertEqual(row.get('clue_bid_ceiling'), None if sparse else 49_900)
                    conflict, = offers_for(dict(frame, clue_conflict=True), session, state, (0, 4_000_000))
                    self.assertNotIn('clue_bid_ceiling', conflict)
                    personal, = offers_for(dict(frame, stage='线索购买'), session, state, (0, 4_000_000))
                    self.assertNotIn('clue_bid_ceiling', personal)
            known, = offers_for(frame, session, state, (4_000_000, 4_000_000))
            self.assertEqual(known['clue_bid_ceiling'], 0)
            rows = shop_rows([offer], [known])
            self.assertIsNone(shop_rows([], [], rows)[0]['clue_bid_ceiling'])
