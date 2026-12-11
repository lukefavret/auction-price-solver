"""Regression fixtures transcribed from the Turn 4 gold-item screenshot."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from test_remediation import Calculator, CLUE_CATALOG
from test_evidence_ui import live
from calculator_model import current_distribution, expectation_window, price_distribution, state_for
from test_selection_experiment import SimpleForecast

REFERENCE = [1_708_550, 2_919_300]
DISPLAYED_EV = 1_627_747


class ReferenceDiagnosticsTests(unittest.TestCase):
    def test_reference_ocr_uses_two_reads_and_retains_last_confirmed_range(self):
        vision_class = Calculator.feed.__globals__['CalculatorVision']
        vision = object.__new__(vision_class)
        image = np.zeros((800,1280,3),np.uint8)
        with patch.object(vision,'reader',create=True) as reader:
            reader.read.return_value = ('1,708,550–2,919,300',.95)
            reference = vision.reference(image)
        self.assertEqual(reference,REFERENCE)
        with TemporaryDirectory() as folder, patch.dict(
                'os.environ',LOCALAPPDATA=folder,AUCTION_GAMEPLAY_LOG='1'):
            app = Calculator(Path(folder) / 'settlement.json')
            app.live = SimpleForecast()
            app.room_choice = 50_000
            mark = dict(x=1,y=1,w=1,h=1,q='S')
            frame = live('线索拍卖',4,marks=[mark],rows=4,board_complete=True,reference=reference)
            app.feed_capture(frame,None)
            self.assertIsNone(app.session.ref)
            app.feed_capture(frame,None)
            view = app.feed_capture(dict(frame,reference=None),None)
            self.assertEqual(app.session.ref,reference)
            self.assertIn('Game reference (advisory) 1,708,550',view.space)
            self.assertEqual(app.gameplay.auction['forecasts'][-1]['reference_interval'],reference)
            self.assertIn('0.0% of forecast weight inside',view.space)
            self.assertIn('estimate outside',view.space)
            self.assertEqual(app.gameplay.auction['forecasts'][-1]['reference_mass_pct'],0)

    def test_weighted_outcomes_can_miss_the_window_around_their_own_mean(self):
        values = np.array([1_450_000,1_805_500])
        p = (DISPLAYED_EV-values[0])/(values[1]-values[0])
        dist = current_distribution(values,[1-p,p],'Board fixture')
        self.assertEqual(dist.mean,DISPLAYED_EV)
        self.assertEqual(expectation_window(dist.mean),(1_464_973,1_790_521))
        self.assertEqual(dist.reliability_pct,0)

    def test_verified_total_can_exceed_reference_high(self):
        # The archived 742d25c4 auction verified this total after eight
        # final-stage OCR reads agreed on the lower game reference range.
        total = 6_639_700
        fact = dict(scope='全部',kind='总价',value=str(total))
        state = state_for([fact],[],None,(2_027_950,3_555_550),turn=4)
        self.assertEqual(price_distribution(state).mean,total)

    def test_stable_gold_conflicts_with_verified_grade_a_and_preserves_both(self):
        with TemporaryDirectory() as folder, patch.dict(
                'os.environ',LOCALAPPDATA=folder,AUCTION_GAMEPLAY_LOG='1'):
            app = Calculator()
            app.live = SimpleForecast()
            app.room_choice = 50_000
            text,cap = CLUE_CATALOG.parse_entry(8001,('A',))
            cap = dict(cap,source='线索记录',record_source='个人',clue_text=text)
            gold = dict(x=1,y=1,w=1,h=1,q='S')
            frame = live('线索拍卖',4,marks=[gold],rows=4,board_complete=True,reference=REFERENCE,
                         stats=[cap],verified_stats=[cap])
            app.feed_capture(frame,None)
            view = app.feed_capture(frame,None)
            self.assertEqual(view.caption,'已读线索冲突')
            self.assertEqual(view.amount,'—')
            self.assertIsNone(view.reliability_pct)
            self.assertIn('stable S-grade item',view.risk_notice)
            self.assertIn('S',[mark['q'] for mark in app.board_memory])
            evidence = next(row for row in app.evidence.rows.values() if row.fact)
            self.assertEqual(evidence.fact['value'],'2')
            app.evidence_requests.put((app.evidence.auction,'exclude',evidence.id,{}))
            app.apply_evidence_requests()
            self.assertNotEqual(app.output.caption,'已读线索冲突')
