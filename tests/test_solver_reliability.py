"""Guard against changing reference semantics, fake precision and label leakage."""
import unittest
from unittest.mock import patch

import numpy as np

import calculator_live as live
import calculator_model as model
from benchmark import scores, split
from gameplay_log import verified_value
from interval_calibration import calibrated_band, fit_margins
from match import Match
from test_remediation import two_item_board


class BenchmarkTests(unittest.TestCase):
    def test_label_requires_independent_item_sum(self):
        board = dict(status='complete', box_value=250, items=[dict(exact_value=100), dict(exact_value=150)])
        row = dict(settle=dict(box_value=250), settled_board=board)
        self.assertEqual(verified_value(row), 250)
        board['items'][0]['exact_value'] = 99
        self.assertIsNone(verified_value(row))
        board.update(status='partial', items=[dict(exact_value=250)])
        self.assertIsNone(verified_value(row))

    def test_errors_and_failures_have_explicit_denominators(self):
        rows = [dict(estimate=120, truth=100, low=100, high=140, seconds=1, method='sample'),
                dict(estimate=90, truth=100, low=80, high=95, seconds=2, method='quick'),
                dict(error='failure', seconds=3)]
        summary = scores(rows)
        for key, value in dict(mape=15, median=15, bias=5, coverage=50, width=27.5, seconds=2,
                               failure=100/3, fallback=1).items():
            self.assertAlmostEqual(summary[key], value)

    def test_fit_never_uses_evaluation_truth_or_combines_paths(self):
        rows = [dict(key=str(i), split='calibration', method='sample', path='live',
                     low=100, high=200, truth=201+i) for i in range(10)]
        held_out = dict(rows[0], key='new', split='evaluation', truth=10**10)
        self.assertEqual(split('match_20261208_173619'), 'evaluation')
        self.assertEqual(fit_margins(rows+[held_out]), {'sample': 9})
        bank = [dict(r, method='bank', path='bank', truth=500) for r in rows]
        self.assertEqual(fit_margins(rows+bank), {'sample': 9, 'bank': 300})
        with self.assertRaises(ValueError):
            fit_margins(rows+rows)

    def test_fitted_intervals_require_explicit_offline_opt_in(self):
        import csv
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from benchmark import report

        rows = [dict(key=str(i), method='sample', path='live', low=90, high=110,
                     estimate=100, truth=130, minimum=30, maximum=300, seconds=0,
                     split='calibration' if i < 9 else 'evaluation') for i in range(10)]
        with TemporaryDirectory() as folder, patch('builtins.print'):
            out = Path(folder)/'output.csv'
            with patch('benchmark.fit_margins', side_effect=AssertionError):
                report(rows, out)
            with out.open() as f:
                self.assertEqual(list(csv.DictReader(f))[-1]['high'], '110')
            report(rows, out, experimental_calibration=True)
            with out.open() as f:
                row = list(csv.DictReader(f))[-1]
            self.assertEqual((row['raw_high'], row['high']), ('110','130'))
            self.assertEqual(rows[-1]['high'], 110)

    def test_calibration_preserves_exact_totals_and_catalog_bounds(self):
        margins = dict(sample=50, rough=40)
        self.assertEqual(calibrated_band('sample', 100, (90,110), (80,130), margins), (80,130))
        self.assertEqual(calibrated_band('exact', 90, (90,90), (90,90), margins), (90,90))
        self.assertEqual(calibrated_band('quick', 100, (0,300), (0,300), margins), (60,140))
        self.assertEqual(calibrated_band('grid', 100, (50,150), (0,300), margins), (50,150))


class ReliabilityTests(unittest.TestCase):
    def test_dropped_low_is_logged_and_resets_per_auction(self):
        match = Match()
        self.assertTrue(match.observe_reference([5386450, 9000000]))
        self.assertFalse(match.observe_reference([5386, 7000000]))
        self.assertEqual(match.rejected_reference[0], 5386)
        self.assertEqual(match.ref[0], 5386450)
        self.assertTrue(match.observe_reference([5386450, 8000000]))
        self.assertTrue(Match().observe_reference([100, 200]))

    def test_recovery_requires_consecutive_valid_lower_observations(self):
        match = Match()
        high, low = [8000000,9000000], [800000,9000000]
        match.observe_reference(high)
        for interruption in (None, high, [700000,9100000], [0,9000000]):
            for reading in (low,low,interruption):
                self.assertFalse(match.observe_reference(reading))
            self.assertEqual(match.ref, high)
        for reading in (low,low):
            self.assertFalse(match.observe_reference(reading))
        self.assertTrue(match.observe_reference(low))
        self.assertEqual(match.reference_recovery, dict(previous=high, corrected=low))
        self.assertTrue(match.observe_reference([850000,9000000]))

    def test_high_cannot_trim_support_or_downweight_samples(self):
        self.assertEqual(model.board_hit_estimate((100,500), (150,200), mean=450).support, (100,500))
        self.assertIsNone(model.board_hit_estimate((100,None), (150,200)))
        values = np.array([100,200,500])
        weights = model.reference_weight(values, (150,200))
        self.assertGreater(weights[0], 0)
        np.testing.assert_array_equal(weights[1:], [1.,1.])
        state, _, _ = two_item_board()
        for turn in (1, 3):
            first = state._replace(turn=turn, reference=(50,100))
            second = first._replace(reference=(50,10000000))
            self.assertEqual(model.valuation(first), model.valuation(second))
            np.testing.assert_array_equal(model.situation(first)[1], model.situation(second)[1])
            self.assertGreater(model.valuation(first)[2][0], 100)
        exact = model.state_for([dict(scope='全部', kind='总价', value=2280950)],
                                [], 10, (3162450,11259900), turn=4)
        self.assertEqual(model.valuation(exact)[1], (2280950,2280950))

    def test_guard_uses_layout_mass_and_unique_price_mass(self):
        values = np.arange(10)*100
        self.assertEqual(live.support_warning(values, np.ones(10), 1), 'low layout ESS')
        self.assertEqual(live.support_warning(values[:7], np.ones(7), 7), 'too few draws')
        self.assertEqual(live.support_warning(values, np.zeros(10), 7), 'invalid weights')
        self.assertEqual(live.support_warning(np.ones(10), np.ones(10), 10), 'collapsed interval')
        self.assertEqual(live.support_warning(values, np.array([100]+[1]*9), 9), 'collapsed interval')
        self.assertFalse(live.support_warning(values, np.ones(10), 10))

    def test_collapsed_batches_and_grouped_fallback_publish_no_probability(self):
        state, _, _ = two_item_board()
        limits = model.valuation(state, preview=True)[2]
        job = live.BoardSearch(limits, float('inf'))
        draws = (np.full(8, 50000), np.arange(8), np.ones(8), np.zeros(8))
        group = ((1,), np.array([50000]), np.ones(1), np.zeros(1))
        with patch('calculator_live.partial_trials', return_value=draws), \
             patch('calculator_live.grouped_price_draws', return_value=group), \
             patch.object(job, 'publish', wraps=job.publish) as publish:
            live.sample_board(state, job, job.deadline)
            publish.assert_not_called()
        self.assertIsNone(job.result.distribution)
        self.assertIsNone(job.result.samples)
        self.assertEqual(job.result.warning, 'collapsed interval')
        self.assertEqual(job.result.temper, 1)
        self.assertEqual(job.result.rough_mean, 50000)
        self.assertEqual(job.result.band, limits)
        self.assertEqual(job.result.stop, 'fallback')

    def test_empty_proposals_cannot_relax_exact_clues(self):
        state, _, _ = two_item_board()
        job = live.BoardSearch(None, float('inf'))
        with patch('calculator_live.partial_trials', return_value=None) as trials, \
             patch('calculator_live.grouped_price_draws', return_value=None):
            live.sample_board(state, job, job.deadline)
        self.assertTrue(all(set(state.facts) <= set(call.args[3]) for call in trials.call_args_list))
        self.assertIsNone(job.result.distribution)
        self.assertEqual(job.result.warning, 'no accepted draws')


class ReplayLabelTests(unittest.TestCase):
    def test_verified_native_replay_stops_before_settlement(self):
        import csv
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from benchmark import replay_auctions
        from session_replay import load_stream, replay
        from test_evidence_ui import live as frame, total
        from test_remediation import Calculator
        import json

        with TemporaryDirectory() as folder, patch.dict(
                'os.environ', LOCALAPPDATA=folder, AUCTION_GAMEPLAY_LOG='1'):
            app = Calculator()
            app.room_choice = 100_000
            pre = frame('公共线索', 4, stats=[total(4700000)], rows=3,
                        marks=[dict(x=1,y=1,w=1,h=1,q='A')], board_complete=False)
            for _ in range(2):
                app.feed_capture(pre, None)
            app.feed_capture(frame('最终拍卖', 0, final=dict(
                highest=4100000, step=500000, seconds=10, left=3, leading=False)), None)
            board = dict(status='complete', box_value=5000000,
                         items=[dict(exact_value=3000000),dict(exact_value=2000000)])
            app.feed_capture(dict(stage='结算', final_ready=True, total=5000000,
                                  settled_board=board), None)
            log = app.gameplay.path
            record = json.loads(log.read_text(encoding='utf8'))
            self.assertEqual(record['verified_value'], 5000000)
            result = replay(load_stream(log, record), before_settlement=True)
            self.assertNotIn('结算', [view['stage'] for view in result['displays']])
            out = Path(folder)/'bench.csv'
            with patch('builtins.print'):
                replay_auctions(log, out)
            with out.open(encoding='utf8') as f:
                row, = csv.DictReader(f)
            self.assertEqual(row['estimate'], '4700000')
            self.assertEqual(row['truth'], '5000000')

    def test_native_receipt_needs_independent_annotation_only_in_log_copy(self):
        import csv
        import json
        from tempfile import TemporaryDirectory
        from benchmark import replay_auctions
        from test_evidence_ui import live as frame, total
        from test_remediation import Calculator

        with TemporaryDirectory() as folder, patch.dict(
                'os.environ', LOCALAPPDATA=folder, AUCTION_GAMEPLAY_LOG='1', AUCTION_REPLAY_LOG='1'):
            app = Calculator()
            app.room_choice = 100_000
            for _ in range(2):
                app.feed_capture(frame('公共线索', 4, stats=[total(4700000)], rows=3,
                                       marks=[dict(x=1,y=1,w=1,h=1,q='A')]), None)
            app.feed_capture(frame('最终拍卖', 0, final=dict(
                highest=4100000, step=500000, seconds=10, left=3, leading=False)), None)
            app.feed_capture(dict(stage='结算', final_ready=True, total=5000000,
                                  warehouse_visible=True, warehouse_mask=[[1,1]],
                                  settlement_readings=dict(winner_expense=4100000,
                                                           winner_gain=900000)), None)
            log = app.gameplay.path
            original = log.read_text(encoding='utf8')
            record = json.loads(original)
            out = log.with_name('report.csv')
            self.assertIsNone(record['verified_value'])
            with self.assertRaisesRegex(ValueError, 'verified item sums'):
                replay_auctions(log, out)
            record['settled_board'] = dict(status='complete', box_value=5000000,
                                           items=[dict(exact_value=3000000),dict(exact_value=2000000)])
            annotated = log.with_name('reviewed.jsonl')
            annotated.write_text(json.dumps(record)+'\n', encoding='utf8')
            with patch('builtins.print'):
                replay_auctions(annotated, out)
            with out.open(encoding='utf8') as f:
                row, = csv.DictReader(f)
            self.assertEqual((row['estimate'],row['truth']), ('4700000','5000000'))
            self.assertEqual(log.read_text(encoding='utf8'), original)

    def test_nonexact_collapsed_bank_is_withheld(self):
        state, _, _ = two_item_board()
        model.comparable_price_samples.cache_clear()
        self.addCleanup(model.comparable_price_samples.cache_clear)
        with patch.object(model, '_comparable_price_samples',
                          return_value=(np.full(64, 50000), np.full(64, 1/64), None)):
            self.assertIsNone(model.comparable_price_samples(state))


class OverlayRegressionTests(unittest.TestCase):
    def test_cached_final_recovers_high_ocr_and_keeps_raw_sample_bid(self):
        from tempfile import TemporaryDirectory
        from test_evidence_ui import live as frame
        from test_remediation import Calculator
        from test_selection_experiment import SimpleForecast

        with TemporaryDirectory() as folder, patch.dict(
                'os.environ', LOCALAPPDATA=folder, AUCTION_GAMEPLAY_LOG='1'), patch.dict(
                    'interval_calibration.FINAL_MARGINS', sample=99999999):
            app = Calculator()
            app.room_choice = 50000
            app.live = SimpleForecast()
            high = [8000000,9000000]
            for _ in range(2):
                app.feed_capture(frame('公共线索', 4, marks=[dict(x=1,y=1,w=1,h=1,q='A')],
                                       rows=4, board_complete=True, reference=high), None)
            controls = dict(highest=100000, seconds=10, step=250000, left=3, leading=False)
            for i in range(4):
                if i == 2:
                    app.feed(frame('最终拍卖', 0, final=controls, _settings_only=True))
                low = [800000,9000000+i]
                app.feed_capture(frame('最终拍卖', 0, reference=low, final=controls), None)
                self.assertEqual(app.session.ref, high if i < 3 else low)
            final = app.gameplay.auction['forecasts'][-1]
            self.assertEqual(final['reference_interval'], low)
            self.assertEqual(final['reference_recovery']['previous'], high)
            self.assertFalse(final['calibrated'])
            self.assertEqual(final['raw_interval'], final['bid_basis']['interval'])
            self.assertEqual(list(app.forecast[0]), final['raw_interval'])
            self.assertTrue(final['bid_basis']['uses_weighted_samples'])
            self.assertLess(final['interval'][1] - final['interval'][0], 10000)
            app.next_game()
            self.assertIsNone(app.session.ref)
            self.assertIsNone(app.session.reference_recovery)

    def test_rough_final_estimate_above_high_keeps_bounds_without_probability(self):
        from tempfile import TemporaryDirectory
        from test_evidence_ui import live as frame
        from test_remediation import Calculator
        from test_selection_experiment import SimpleForecast

        class RoughForecast(SimpleForecast):
            def request(self, *args, **kwargs):
                job = super().request(*args, **kwargs)
                if job:
                    job.result = live.SearchResult(rough_mean=500000, warning='low layout ESS',
                                                   finished=True, stop='fallback')
                return job

        with TemporaryDirectory() as folder, patch.dict(
                'os.environ', LOCALAPPDATA=folder, AUCTION_GAMEPLAY_LOG='1'):
            app = Calculator()
            app.room_choice = 50000
            app.live = RoughForecast()
            pre = frame('公共线索', 4, marks=[dict(x=1,y=1,w=1,h=1,q='A')],
                        rows=4, board_complete=True, reference=[10000,20000])
            for _ in range(2):
                app.feed_capture(pre, None)
            view = app.feed_capture(frame('最终拍卖', 0, final=dict(
                highest=100000, seconds=10, step=250000, left=3, leading=False)), None)
            self.assertEqual(view.amount, '500,000')
            self.assertIn('Rough', view.caption)
            self.assertIsNone(view.reliability_pct)
            self.assertIsNone(app.operator.live_samples)
            self.assertIn('low layout ESS', view.evidence)
            final = app.gameplay.auction['forecasts'][-1]
            self.assertEqual(final['method'], 'grouped')
            self.assertFalse(final['calibrated'])
            self.assertEqual(final['interval'], final['raw_interval'])
            self.assertGreater(final['interval'][1], 500000)
            self.assertNotIn('Estimated 80%', view.evidence)
            self.assertEqual(final['bid_basis']['interval'], final['limits'])
