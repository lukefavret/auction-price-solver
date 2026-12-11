"""Regression coverage for the canonical evidence state across frames, rounds and auctions."""
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_evidence_ui import live, offer, total
from test_remediation import CLUE_CATALOG, Calculator


class EvidenceStateTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=folder, AUCTION_GAMEPLAY_LOG='1'))
        self.app = Calculator()

    def confirm(self, fact, **fields):
        frame = live(stats=[fact], **fields)
        self.app.feed_capture(frame, None)
        self.app.feed_capture(frame, None)

    def change(self, action, row=None, **fields):
        self.app.evidence_requests.put((self.app.evidence.auction, action, row.id if row else None, fields))
        self.app.apply_evidence_requests()
        self.assertIsNone(self.app.evidence_error)

    def test_missing_ocr_reads_do_not_remove_accepted_clues(self):
        app = self.app
        self.confirm(total(1_000_000), turn=2)
        auction = app.evidence.auction
        for _ in range(4):
            app.feed_capture(live(turn=2), None)
            app.feed_capture(live('线索拍卖', 2), None)
        self.assertEqual(app.evidence.auction, auction)
        self.assertEqual([fact['value'] for fact in app.evidence.active_facts()], ['1000000'])
        self.assertIn(('全部', '总价'), app.session.stats)
        self.assertEqual(app.output.amount, '1,000,000')

    def test_single_menu_misread_keeps_locked_evidence_and_two_reads_reset(self):
        app = self.app
        self.confirm(total(1_000_000), turn=2)
        row, = app.evidence.rows.values()
        self.change('lock', row)
        auction = app.evidence.auction
        for menu in ('角色选择', '选场'):
            with self.subTest(menu=menu):
                app.feed_capture(live(menu, 0), None)
                app.feed_capture(live(turn=2), None)
                self.assertEqual(app.evidence.auction, auction)
                self.assertTrue(app.evidence.rows[row.id].locked)
                self.assertEqual(app.session.turn, 2)
        # Interleaved single misreads do not accumulate into a reset.
        app.feed_capture(live('角色选择', 0), None)
        app.feed_capture(live('线索拍卖', 2), None)
        app.feed_capture(live('角色选择', 0), None)
        self.assertEqual(app.evidence.auction, auction)
        app.feed_capture(live('角色选择', 0), None)
        self.assertNotEqual(app.evidence.auction, auction)
        self.assertFalse(app.evidence.rows)

    def test_duplicate_reads_from_several_channels_form_one_clue(self):
        app = self.app
        text, fact = CLUE_CATALOG.parse_entry(8201, ('20',))
        clue = dict(fact, owner='1P', clue_text=text)
        for _ in range(3):
            self.confirm(clue, turn=2)
        record = dict(clue, source='线索记录', record_source='个人')
        for _ in range(2):
            app.feed_capture(live('线索记录', 0, stats=[record], verified_stats=[record]), None)
        self.assertEqual(len([row for row in app.evidence.rows.values() if row.fact]), 1)
        self.assertEqual(len(app.evidence.active_facts()), 1)
        accepted = [event for event in app.evidence.observations if event['result'] == 'accepted']
        self.assertEqual(len(accepted), 1)

    def test_contradiction_holds_established_value_and_is_reported_once_per_reading(self):
        app = self.app
        self.confirm(total(1_000_000), turn=2)
        for _ in range(3):
            self.confirm(total(1_300_000), turn=2)
        row, = app.evidence.rows.values()
        self.assertEqual(row.fact['value'], '1000000')
        self.assertEqual([conflict[0] for conflict in row.conflicts], ['1300000'])
        self.assertEqual(app.output.amount, '1,000,000')

    def test_manual_lock_survives_round_transitions_and_record_reads(self):
        app = self.app
        self.confirm(total(1_000_000), turn=2)
        row, = app.evidence.rows.values()
        self.change('edit', row, fact=total(1_200_000, '手动'))
        record = total(1_000_000, '线索记录')
        for stage, turn in (('线索拍卖', 2), ('线索购买', 3), ('公共线索', 3), ('线索记录', 0)):
            frame = live(stage, turn, stats=[record], verified_stats=[record])
            app.feed_capture(frame, None)
            app.feed_capture(frame, None)
        row = app.evidence.rows[row.id]
        self.assertTrue(row.locked and row.edited)
        self.assertEqual(row.fact['value'], '1200000')
        self.assertEqual(app.output.amount, '1,200,000')
        self.assertEqual(app.session.turn, 3)


    def test_manual_edit_move_is_attributed_to_evidence(self):
        app = self.app
        self.confirm(total(1_000_000), turn=2)
        row, = app.evidence.rows.values()
        self.change('edit', row, fact=total(1_400_000, '手动'))
        change, = app.evidence.ev_changes
        self.assertEqual(change['cause'], 'evidence')
        self.assertEqual(app.evidence.ev_trace, [change])

    def test_personal_card_read_again_on_public_or_auction_frames_stays_one_clue(self):
        app = self.app
        text, _ = CLUE_CATALOG.parse_entry(5001, ('珠宝饰品',))
        for _ in range(2):
            app.feed_capture(live(turn=2, offers=[offer(5001, True)]), None)
        row, = app.evidence.rows.values()
        self.assertEqual(row.source, '个人')
        for stage in ('公共线索', '线索拍卖'):
            for _ in range(3):
                app.feed_capture(live(stage, 2, confirmed_text=[text]), None)
        self.assertEqual([(r.id, r.source) for r in app.evidence.rows.values()], [(row.id, '个人')])
        # Excluding the clue also blocks the same card read on another channel.
        self.change('exclude', row)
        self.assertNotIn('珠宝饰品', app.category_reveals.promised)
        for _ in range(2):
            app.feed_capture(live('公共线索', 2, confirmed_text=[text]), None)
        self.assertNotIn('珠宝饰品', app.category_reveals.promised)
        self.assertEqual(len(app.evidence.rows), 1)

    def test_card_text_needs_two_frames_of_the_same_stage(self):
        app = self.app
        text, _ = CLUE_CATALOG.parse_entry(5001, ('珠宝饰品',))
        app.feed_capture(live('公共线索', 2, confirmed_text=[text]), None)
        app.feed_capture(live('线索拍卖', 2, confirmed_text=[text]), None)
        self.assertFalse(app.evidence.rows)
        app.feed_capture(live('公共线索', 3, confirmed_text=[text]), None)
        app.feed_capture(live('公共线索', 3, confirmed_text=[text]), None)
        row, = app.evidence.rows.values()
        self.assertEqual((row.source, row.round), ('公共', 3))
        # The same card in a later round is a new public clue.
        for _ in range(2):
            app.feed_capture(live('公共线索', 4, confirmed_text=[text]), None)
        self.assertEqual(sorted(r.round for r in app.evidence.rows.values()), [3, 4])


class EvAttributionTests(unittest.TestCase):
    def setUp(self):
        from auction_evidence import AuctionEvidence
        self.evidence = AuctionEvidence(CLUE_CATALOG)
        self.inputs = (('Board observations', 'b0'), ('Round', 2))

    def show(self, mean, facts=(), inputs=None, method='EV · sampler', attempts=None, error=None, rows=()):
        self.evidence.forecast(mean, facts, inputs or self.inputs, rows, (),
                               dict(method=method, attempts=attempts, standard_error=error))

    def test_unchanged_evidence_and_estimate_records_nothing(self):
        for _ in range(5):
            self.show(1_000_000, attempts=10, error=40_000)
        self.assertEqual(self.evidence.ev_trace, [])
        self.assertEqual(self.evidence.ev_changes, [])

    def test_moves_are_attributed_to_sampling_method_inputs_and_evidence(self):
        fact = ('全部/件数', 9., 9.)
        self.show(600_000, attempts=2, error=60_000)
        self.show(700_000, attempts=18, error=64_000)
        self.show(650_000, method='EV · grouped fallback')
        self.show(640_000, method='EV · grouped fallback', inputs=(('Board observations', 'b1'), ('Round', 2)))
        self.show(500_000, facts=(fact,), method='EV · grouped fallback',
                  inputs=(('Board observations', 'b1'), ('Round', 2)))
        causes = [entry['cause'] for entry in self.evidence.ev_trace]
        self.assertEqual(causes, ['sampling', 'method', 'inputs', 'evidence'])
        sampling = self.evidence.ev_trace[0]
        self.assertEqual(sampling['attempts'], [2, 18])
        self.assertAlmostEqual(sampling['z'], 100_000/(60_000**2+64_000**2)**.5, places=2)
        self.assertIn('Board observations', self.evidence.ev_trace[2]['changes'])
        self.assertTrue(any('全部/件数' in change for change in self.evidence.ev_trace[3]['changes']))
        # Only moves of at least 10% and 10,000 coins enter the headline list.
        self.assertEqual([entry['cause'] for entry in self.evidence.ev_changes], ['sampling', 'evidence'])

    def test_input_change_is_credited_to_the_later_move_it_causes(self):
        self.show(600_000, attempts=48, error=10_000)
        # A new board read restarts the search; the old value stays on screen.
        changed = (('Board observations', 'b1'), ('Round', 2))
        self.show(600_000, inputs=changed, attempts=48, error=10_000)
        self.show(680_000, inputs=changed, attempts=3, error=50_000)
        self.show(690_000, inputs=changed, attempts=6, error=40_000)
        self.assertEqual([entry['cause'] for entry in self.evidence.ev_trace], ['inputs', 'sampling'])


if __name__ == '__main__':
    unittest.main()
