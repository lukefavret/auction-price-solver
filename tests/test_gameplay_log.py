import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from capture_archive import CaptureArchive
from evidence import Evidence
from gameplay_log import GameplayLog
from test_remediation import Calculator


class GameplayLogTests(unittest.TestCase):
    def test_observations_are_frozen_and_final_ticks_are_deduplicated(self):
        with TemporaryDirectory() as tmp:
            log=GameplayLog(CaptureArchive(Path(tmp)), {'git_revision':'fixture'})
            frame=dict(stage='最终拍卖', final=dict(highest=4_100_000, seconds=8))
            log.observe(frame,4)
            log.forecast(dict(stage=frame['stage'],turn=4,actionable=True,mean=4_700_000))
            log.forecast(dict(stage=frame['stage'],turn=4,actionable=True,mean=4_800_000))
            frame['final']['seconds']=7
            log.observe(frame,4)
            frame['final']['seconds']=0
            log.observe(frame,4)
            log.finish('incomplete')
            row=json.loads(log.path.read_text(encoding='utf-8'))
            self.assertEqual([event['observations']['final']['seconds'] for event in row['observations']], [8,0])
            self.assertEqual([forecast['mean'] for forecast in row['forecasts']], [4_700_000,4_800_000])
            self.assertIsNone(row['observations'][0]['observations']['marks'])
            self.assertIsNone(row['final_grade_counts'])

    def test_verified_settlement_follows_auction_reset_and_writes_once(self):
        with TemporaryDirectory() as tmp, patch.dict('os.environ', LOCALAPPDATA=tmp, AUCTION_GAMEPLAY_LOG='1'):
            app=Calculator()
            app.gameplay.observe(dict(stage='公共线索',turn=4,stats=[]),4)
            receipt=dict(stage='结算',final_ready=True,total=4_700_000,net=-160_000,own_won=False,
                         settlement_readings=dict(winner_expense=4_800_000,loser_displayed_amounts={1:-160_000}))
            pixels=np.zeros((760,1280,3),dtype=np.uint8)
            app.feed_capture(dict(stage='结算',final_ready=False,total=None),pixels)
            for _ in range(2):
                app.feed_capture(receipt,pixels)
            lines=app.gameplay.path.read_text(encoding='utf-8').splitlines()
            self.assertEqual(len(lines),1)
            row=json.loads(lines[0])
            self.assertEqual(row['status'],'settled')
            self.assertEqual(row['observations'][0]['observations']['turn'],4)
            self.assertIsNone(row['receipt_attempts'][0]['observations']['total'])
            self.assertEqual(row['receipt_attempts'][-1]['observations']['settlement_readings']
                             ['loser_displayed_amounts'], {'1':-160_000})
            self.assertTrue((app.gameplay.path.parent/row['receipt_images']['verified']).is_file())

    def test_live_feed_freezes_final_display_and_bid_basis_before_settlement(self):
        with TemporaryDirectory() as tmp, patch.dict('os.environ', LOCALAPPDATA=tmp, AUCTION_GAMEPLAY_LOG='1'):
            app=Calculator()
            app.room_choice=100_000
            common=dict(offers=[],text=[],wallet=50_000_000,spent=60_000,reference=(4_000_000,5_500_000))
            clue=dict(scope='全部',kind='总价',value='4700000',owner='公共')
            public=dict(common,stage='公共线索',turn=4,stats=[clue],rows=3,
                        marks=[dict(x=1,y=1,w=1,h=1,q='A')],board_complete=False)
            app.feed_capture(public,None)
            app.feed_capture(public,None)
            final=dict(common,stage='最终拍卖',turn=0,stats=[],marks=None,rows=None,
                       final=dict(highest=4_100_000,step=500_000,seconds=10,left=3,leading=False,
                                  seats=[1],bids=[3_600_000],preview=3_600_000))
            final_view=app.feed_capture(final,np.zeros((760,1280,3),dtype=np.uint8))
            self.assertEqual(app.last_final[-1].action,'我的出价 3,600,000\n'+final_view.action)
            app.feed_capture(dict(stage='结算',final_ready=True,total=4_700_000,net=-160_000,own_won=False),None)
            row=json.loads(app.gameplay.path.read_text(encoding='utf-8'))
            forecast=row['forecasts'][-1]
            self.assertEqual(forecast['bid_basis']['projected'],4_700_000)
            self.assertEqual(forecast['entry_source'],'manual')
            self.assertIsNone(forecast['recommendation']['bid'])
            self.assertEqual(row['observations'][-1]['observations']['final']['highest'],4_100_000)
            self.assertIsNone(forecast['tracked_close'])
            self.assertEqual(forecast['tracked_own_bid'],3_600_000)
            self.assertTrue((app.gameplay.path.parent/row['receipt_images']['final-bid']).is_file())

    def test_receipt_ocr_keeps_displayed_loser_amounts_even_in_own_seat_mode(self):
        receipt=object.__new__(Evidence)
        receipt.reader=type('Reader',(),{'read':lambda self, image: ('下一步', .99)})()
        image=np.zeros((760,1280,3),dtype=np.uint8)
        for x,color in ((327,(0,0,200)),(417,(0,150,200)),(507,(180,130,0))):
            image[529:541,x-26:x+26]=color
        with patch('evidence.receipt_amount',return_value=4_200_000), \
             patch('evidence.receipt_signed',side_effect=[-200_000,20_000,30_000,40_000]):
            result=receipt.settlement(image,4_000_000,own_only=True)
        self.assertTrue(result['final_ready'])
        self.assertEqual(result['net'],20_000)
        self.assertIsNone(result['own_expense'])
        self.assertEqual(result['settlement_readings']['loser_displayed_amounts'],{1:20_000,2:30_000,4:40_000})

    def test_english_receipt_reaches_existing_verification_with_unread_upper_labels(self):
        vision = object.__new__(Calculator.feed.__globals__['CalculatorVision'])
        vision.assets = {}
        vision.reader = None
        vision.evidence = type('Evidence', (), {'extra': dict.fromkeys(
            ('settlement', 'settlementExpense', 'settlementGain'))})()
        vision.valuation_only = False
        vision.own_only = True
        vision.receipt_board = vision.receipt_candidate = None
        image = np.zeros((760, 1280, 3), dtype=np.uint8)
        image[233:578, 591:1004] = (255, 0, 0)
        readable = {(305, 402, 536, 423): '获拍者收益', (605, 615, 675, 644): '下一步'}

        def reads_label(im, box, *labels, **options):
            return readable.get(box) in labels

        receipt = dict(final_ready=True, net=2_361_800, own_won=True, own_expense=3_056_000)
        detector = type(vision).__mro__[1].inspect
        with (
            patch.object(vision, 'reads_label', side_effect=reads_label),
            patch.dict(detector.__globals__, score=lambda *args: 0,
                       receipt_amount=lambda *args: 5_417_800),
            patch.object(vision.evidence, 'settlement', return_value=receipt, create=True) as verify,
        ):
            for _ in range(2):
                self.assertFalse(vision.inspect(image, saved_board=True)['final_ready'])
            self.assertEqual(vision.inspect(image, saved_board=True)['total'], 5_417_800)
            self.assertEqual(verify.call_count, 2)
