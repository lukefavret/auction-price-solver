"""Regression coverage for the canonical evidence state across frames, rounds and auctions."""
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_evidence_ui import live, total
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


if __name__ == '__main__':
    unittest.main()
