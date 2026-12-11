"""Regression cases from acquired-clue OCR and anonymized final-bid strips."""
from pathlib import Path
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from test_remediation import CLUE_CATALOG, Calculator
from auction_evidence import AuctionEvidence
from calculator_model import state_for

Vision = Calculator.feed.__globals__['CalculatorVision']
parse_stat = CLUE_CATALOG.parse


class AverageClueTests(unittest.TestCase):
    def test_logged_game_wording_and_exact_decimal_values(self):
        cases = (
            ('The average item value of Audio-Visual Files items Is 254,166.67.', '音像文件', '254166.67'),
            ('The average item value of Jewelry & Accessories items is 7,304.55.', '珠宝饰品', '7304.55'),
            ('The average value of all items that take up exactly 2 tiles Is 260,846.15.', '2格', '260846.15'),
            ('The average value of Clothing and Daily Goods is 219,300.', '日用服饰', '219300'),
            ('The average item value of Collectibles & Commemorative items is 980,000.', '收藏纪念', '980000'),
            ('The average value per item in Industrial Supplies is 12, 345.60.', '工业物资', '12345.60'),
        )
        for text, scope, value in cases:
            with self.subTest(text=text):
                fact = parse_stat(text)
                self.assertEqual((fact['scope'], fact['kind'], fact['value']), (scope, '单件均价', value))
                self.assertIn((scope+'/单件均价',float(value),float(value)),state_for([fact],[],None).facts)

    def test_suffix_keeps_display_precision_as_an_interval_and_cell_units_distinct(self):
        ledger = AuctionEvidence(CLUE_CATALOG)
        text = 'The average value per occupied cell of all items is 1.234M.'
        fact = parse_stat(text)
        ledger.use_fact(fact, 3, '公共线索')
        self.assertEqual(state_for(ledger.active_facts(),[],None).facts,
                         (('全部/每格均价',1_233_500.,1_234_500.),))
        category = parse_stat('The average value of Tactical Equipment is 980.0K.')
        self.assertEqual((category['scope'], category['kind'], category['value'], category['upper']),
                         ('战术装备', '单件均价', '979950.0', '980050.0'))
        for text in ('The average value of Jewelry & Accessories is 7,30.55.',
                     'The average value of Jewelry & Accessories is -7,304.55.',
                     'The average value of Jewelry & Accessories is ?.',
                     'The average value of some unknown category is 980K.'):
            self.assertIsNone(parse_stat(text))

    def test_single_acquired_frame_requires_an_independent_agreeing_read(self):
        vision = object.__new__(Vision)
        text = '占格数恰好为6格的藏品的平均单件价值为219,300'
        fact = parse_stat(text)
        image = np.zeros((30, 80, 3), np.uint8)
        frame = {}
        with patch.object(vision, 'evidence', create=True) as evidence:
            evidence.read_clue_card.return_value = (text, .90)
            vision.verify_fact(image,fact,frame)
            evidence.read_clue_card.return_value = (text.replace('219,300','219,800'), .94)
            vision.verify_fact(image,fact,frame)
        self.assertEqual(frame['verified_stats'],[fact])

    def test_reused_shop_slot_keeps_locked_clue_and_admits_new_numeric_receipt(self):
        ledger = AuctionEvidence(CLUE_CATALOG)
        stage = '线索购买'
        ledger.observe_cards(dict(stage=stage,offers=[dict(slot=1,id=7006,obtained=True)]),2,0)
        past, = ledger.rows.values()
        ledger.correct('lock',past.id,turn=2,index=0)
        ledger.observe_cards(dict(stage=stage,offers=[dict(slot=1,id=8513,buy_enabled=True)]),2,1)
        text = CLUE_CATALOG.texts[8513].format('980,000')
        fact = dict(parse_stat(text),clue_text=text,clue_slot=1)
        ledger.use_fact(fact,2,stage)
        self.assertTrue(ledger.rows[past.id].locked)
        self.assertEqual(ledger.active_facts(),[fact])
        self.assertFalse(any(row.conflicts for row in ledger.rows.values()))


class FinalBidCaptureTests(unittest.TestCase):
    def test_saved_hdr_session_bid_count_strips(self):
        vision = Vision()
        for expected in (0, 2, 5):
            with self.subTest(expected=expected):
                path = Path(__file__).with_name('fixtures') / f'bids-remaining-{expected}.png'
                strip = cv2.imread(str(path))
                frame = np.zeros((800,1280,3),np.uint8)
                frame[639:677,777:1188] = strip
                self.assertEqual(vision.evidence.final_controls(frame).get('left'),expected)

    def test_saved_capture_final_investment_digits_fit_the_crop(self):
        vision = Vision()
        frame = np.zeros((800,1280,3),np.uint8)
        path = Path(__file__).with_name('fixtures') / 'final-investment-17400.png'
        frame[148:178,929:1170] = cv2.imread(str(path))
        self.assertEqual(vision.read_final_bid(frame,{})['spent'],17_400)
