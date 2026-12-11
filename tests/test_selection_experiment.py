import json
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch

import numpy as np

from calculator_live import BoardSearch, sample_board
from calculator_model import TEXT, bounds, selection_hypothesis, state_for
from calculator_space import ITEMS
from calculator_trials import WITNESS_MODEL, trial_selection_weights
from selection_reveal import SelectionReveal
from test_remediation import Calculator


def mark(index, x):
    item=ITEMS[index]
    return dict(x=x,y=1,w=item['w'],h=item['h'],q=item['q'],cat=item['cat'],id=item['id'])


def offer(slot, cid, acquired=False):
    return dict(slot=slot,id=cid,obtained=acquired,buy_enabled=not acquired,cost=6000)


class RevealTrackerTests(unittest.TestCase):
    def setUp(self):
        self.tracker=SelectionReveal(TEXT)
        self.old=mark(352,2)
        self.target=mark(326,1)

    def market(self, at, marks, offers, complete=True, role=''):
        self.tracker.observe(dict(stage='线索购买',captured=at,offers=offers),2,marks,complete,role)

    def test_isolated_purchase_waits_for_complete_after_board_and_reattaches(self):
        self.market(0,[self.old],[offer(1,16001)])
        self.market(1,[self.old],[offer(1,16001,True)],False)
        self.market(2,[self.target,self.old],[offer(1,16001,True)])
        self.assertEqual([event['status'] for event in self.tracker.events],['identified'])
        after=[dict(self.old),dict(self.target)]
        annotated=self.tracker.annotate(after)
        self.assertEqual(annotated[1]['selected_by'],('最高价值',))
        self.assertNotIn('selected_by',after[1])
        state=state_for([],after,3)
        corrected,reason=selection_hypothesis(state,annotated)
        self.assertIsNone(reason)
        self.assertIn(('全部/单件最高价',180_000,180_000),corrected.facts)
        self.assertLess(bounds(corrected.tiles,corrected.facts,3)[1],bounds(state.tiles,state.facts,3)[1])

    def test_offered_card_and_simultaneous_receipt_do_not_prove_a_reveal(self):
        self.market(0,[self.old],[offer(1,16001),offer(2,3005)])
        self.assertEqual(self.tracker.events,[])
        self.market(1,[self.target,self.old],[offer(1,16001,True),offer(2,3005,True)])
        self.assertEqual(self.tracker.events[0]['status'],'missing_isolated_baseline')
        self.assertEqual(self.tracker.annotate([self.target,self.old]),[self.target,self.old])

    def test_public_baseline_can_identify_outline_but_multiple_changes_cannot(self):
        finished=[offer(1,3005,True)]
        self.market(0,[self.old],finished)
        self.market(3,[self.old],finished)
        event=dict(stage='公共线索',captured=4,confirmed_reveals=[TEXT[15001]])
        self.tracker.observe(event,2,[self.old,self.target,mark(324,3)],True,'')
        self.assertEqual(self.tracker.events[0]['status'],'ambiguous')
        self.assertIsNone(self.tracker.events[0]['target'])

    def test_ambiguous_maximum_requires_no_new_cap(self):
        self.market(0,[self.old,self.target],[offer(1,16001)])
        self.market(1,[self.old,self.target],[offer(1,16001,True)])
        self.tracker.finish()
        self.assertEqual(self.tracker.events[0]['status'],'unresolved')
        self.assertEqual(self.tracker.events[0]['before'],self.tracker.events[0]['after'])
        self.assertEqual(self.tracker.annotate([self.old,self.target]),[self.old,self.target])


class SelectionLikelihoodTests(unittest.TestCase):
    def test_witness_ratio_is_gated_and_supports_both_selectors(self):
        grade_prices=np.array([[263,263,263],[263,266,324],[266,266,324]])
        facts=(('全部/最高品质单价',1_100_000,1_100_000),)
        self.assertEqual(trial_selection_weights(grade_prices,facts),1)
        np.testing.assert_allclose(trial_selection_weights(grade_prices,(*facts,WITNESS_MODEL)),[2/3,1/3,1])
        self.assertEqual(ITEMS[326]['w']*ITEMS[326]['h'],ITEMS[352]['w']*ITEMS[352]['h'])
        area_prices=np.array([[326],[352]])
        np.testing.assert_allclose(trial_selection_weights(area_prices,(('全部/占格最多单价',180_000,180_000),
                                                                         WITNESS_MODEL)),[0.5])

    def test_real_live_witness_path_uses_ratio_only_with_marker(self):
        clue=dict(scope='全部',kind='最高品质单价',value=1_100_000)
        baseline=state_for([clue],[mark(352,1)],4,turn=2)
        corrected,_=selection_hypothesis(baseline,[mark(352,1)])
        distributions=[]
        for state in (baseline,corrected):
            end=monotonic()+15
            job=BoardSearch(None,end)
            sample_board(state,job,end)
            self.assertIsNotNone(job.result.distribution)
            distributions.append(job.result.distribution)
        self.assertGreater(distributions[0].mean,distributions[1].mean)
        self.assertGreater(distributions[1].reliability_pct,0)

    def test_duplicate_tile_keys_keep_position_across_selectors(self):
        left=dict(mark(326,1),selected_by=('最高价值',))
        right=dict(mark(326,2),selected_by=('最高品质',))
        state=state_for([],[right,left],3)
        self.assertIn(('选中/最高价值',0,0),state.facts)
        self.assertIn(('选中/最高品质',1,1),state.facts)

    def test_contradictory_reveal_is_dropped_from_inference(self):
        low=dict(mark(326,1),selected_by=('最高价值',))
        high=mark(263,2)
        state=state_for([],[mark(326,1),high],4)
        corrected,reason=selection_hypothesis(state,[low,high])
        self.assertEqual(corrected,state)
        self.assertEqual(reason,'infeasible_reveal')


class SimpleForecast:
    seconds=14.

    def __init__(self,seconds=14.):
        self.requests=[]

    def request(self,state,limits,started,observed=None,cases=()):
        self.requests.append(state)
        if state is None:return None
        job=BoardSearch(limits,started+self.seconds,observed,cases)
        center=4_000_000 if WITNESS_MODEL in state.facts else 5_000_000
        job.publish(np.array([center-1000,center+1000]),np.array([.5,.5]),
                    '本盘组合推演',2,np.array([1,1]))
        return job

    def clear(self):
        pass


class SelectionOverlayTests(unittest.TestCase):
    def test_original_default_and_same_input_shadow_pair(self):
        for mode,display in (('off','5,000,000'),('shadow','5,000,000'),('1','4,000,000')):
            with self.subTest(mode=mode), TemporaryDirectory() as folder, patch.dict(
                    'os.environ',LOCALAPPDATA=folder,AUCTION_GAMEPLAY_LOG='1',AUCTION_SELECTION_EXPERIMENT=mode), patch.dict(
                        Calculator.feed.__globals__,LiveForecast=SimpleForecast):
                self.check_pair(mode,display)

    def check_pair(self,mode,display):
        app=Calculator()
        app.room_choice=100_000
        app.manual_red=1
        app.live=SimpleForecast()
        common=dict(offers=[],text=[],wallet=50_000_000,spent=60_000,reference=(2_000_000,6_000_000),
                    captured=monotonic())
        clue=dict(scope='全部',kind='最高品质单价',value='1100000',owner='公共')
        public=dict(common,stage='公共线索',turn=4,stats=[clue],rows=4,marks=[mark(352,1)],board_complete=True)
        app.feed_capture(public,None)
        app.feed_capture(public,None)
        final=dict(common,stage='最终拍卖',turn=0,stats=[],marks=None,rows=None,
                   final=dict(highest=4_100_000,step=500_000,seconds=10,left=3,leading=False))
        view=app.feed_capture(final,None)
        self.assertEqual(view.amount,display)
        app.feed_capture(dict(stage='结算',final_ready=True,total=4_700_000,net=-160_000,own_won=False),None)
        row=json.loads(app.gameplay.path.read_text(encoding='utf-8'))
        pair=row.get('selection_pair')
        if mode=='off':
            self.assertIsNone(pair)
            self.assertIsNone(app.selection_shadow)
            return
        self.assertEqual(pair['original']['mean'],5_000_000)
        self.assertEqual(pair['corrected']['mean'],4_000_000)
        baseline=pair['original_state']
        corrected=pair['corrected_state']
        self.assertEqual(corrected.pop('facts'),[*baseline.pop('facts'),list(WITNESS_MODEL)])
        self.assertEqual(baseline,corrected)

    def test_auto_keeps_red_count_open_without_a_red_clue(self):
        from test_evidence_ui import live

        with TemporaryDirectory() as folder, patch.dict(
                'os.environ', LOCALAPPDATA=folder, AUCTION_GAMEPLAY_LOG='1'):
            app = Calculator()
            app.room_choice = 50_000
            app.live = SimpleForecast()
            board = live(turn=4,marks=[mark(352,1)],rows=4,board_complete=True)
            app.feed_capture(board,None)
            app.feed_capture(board,None)
            final = live('最终拍卖',0,final=dict(highest=1_000_000,step=250_000,seconds=5,left=2,leading=False))
            app.feed_capture(final,None)
            forecast = app.gameplay.auction['forecasts'][-1]
            self.assertIsNone(forecast['requested_red'])
            self.assertNotIn(['Z/件数',0,0],forecast['solver_state']['facts'])
            app.manual_red = 0
            app.feed_capture(final,None)
            forecast = app.gameplay.auction['forecasts'][-1]
            self.assertEqual(forecast['requested_red'],0)
            self.assertIn(['Z/件数',0,0],forecast['solver_state']['facts'])
