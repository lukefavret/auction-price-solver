"""Regression coverage for evidence decisions, valuation refresh and overlay layout."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
import unittest
from unittest.mock import patch

from test_remediation import CLUE_CATALOG, Calculator, Panel
from auction_evidence import AuctionEvidence
from calculator_replay import Display
from overlay_layout import dimensions


def total(value, source='实时消息'):
    return dict(scope='全部', kind='总价', value=str(value), owner='1P', source=source)


def live(stage='线索购买', turn=1, **fields):
    return dict(dict(stage=stage, turn=turn, stats=[], text=[], rows=None, marks=None, offers=[],
                     spent=0, wallet=None, reference=None), **fields)


def offer(cid, acquired=False, slot=1):
    return dict(id=cid, slot=slot, obtained=acquired, buy_enabled=not acquired, cost=6000)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.evidence = AuctionEvidence(CLUE_CATALOG)

    def test_duplicate_receipt_promotes_provenance_without_changing_round(self):
        text, fact = CLUE_CATALOG.parse_entry(8201, ('20',))
        self.evidence.observe_cards(live(offers=[offer(8201)]), 2, 0)
        self.assertTrue(self.evidence.offers[0].offered)
        self.assertEqual(self.evidence.active_facts(), [])
        self.evidence.observe_cards(live(offers=[offer(8201, True)]), 2, 1)
        self.evidence.use_fact(dict(fact, clue_text=text, clue_slot=1), 2, '线索购买')
        record = dict(fact, source='线索记录', record_source='个人', clue_text=text)
        for _ in range(3):
            self.evidence.use_fact(record, 4, '线索记录')
        self.assertEqual(len(self.evidence.rows), 1)
        row, = self.evidence.rows.values()
        self.assertEqual((row.round, row.source, row.acquisition, row.cid), (2, '个人', '线索记录', 8201))
        self.assertEqual(self.evidence.active_facts()[0]['value'], '20')

    def test_ocr_conflict_cannot_overwrite_locked_fact_or_resurrect_exclusion(self):
        self.evidence.use_fact(total(50_000), 1, '线索购买')
        row, = self.evidence.rows.values()
        self.evidence.correct('lock', row.id, turn=1, index=0)
        self.evidence.correct('exclude', row.id, turn=1, index=0)
        for _ in range(5):
            self.evidence.use_fact(total(95_000, '线索记录'), 2, '线索记录')
        row = self.evidence.rows[row.id]
        self.assertTrue(row.locked)
        self.assertEqual(row.fact['value'], '50000')
        self.assertEqual(len(row.conflicts), 1)
        self.assertEqual(self.evidence.active_facts(), [])
        self.assertEqual(self.evidence.provisional([total(95_000)]), [])
        self.assertEqual(sum(event['result'] == 'conflict' for event in self.evidence.observations), 1)
        self.evidence.correct('exclude', row.id, turn=2, index=0)
        self.evidence.correct('lock', row.id, turn=2, index=0)
        self.assertFalse(self.evidence.rows[row.id].locked)
        self.assertEqual(self.evidence.active_facts()[0]['value'], '50000')

    def test_incompatible_values_for_same_card_slot_are_flagged(self):
        first, fact = CLUE_CATALOG.parse_entry(8201, ('20',))
        second, clash = CLUE_CATALOG.parse_entry(8203, ('9',))
        self.evidence.use_fact(dict(fact, clue_text=first, clue_slot=1), 2, '线索购买')
        self.evidence.use_fact(dict(clash, clue_text=second, clue_slot=1), 2, '线索购买')
        self.assertEqual(len(self.evidence.active_facts()), 1)
        self.assertEqual(len(next(iter(self.evidence.rows.values())).conflicts), 1)

    def test_alternate_witnesses_deduplicate_by_value_and_edits_keep_original_alias(self):
        text, fact = CLUE_CATALOG.parse_entry(8401, ('1000',))
        self.evidence.use_fact(dict(fact, clue_text=text, clue_slot=1), 2, '线索购买')
        first = next(iter(self.evidence.rows))
        self.evidence.use_fact(dict(fact, value='2000'), 3, '线索购买')
        revised_text, revised = CLUE_CATALOG.parse_entry(8401, ('3000',))
        self.evidence.correct('edit', first, turn=2, index=1, cid=8401, text=revised_text, fact=revised)
        self.evidence.use_fact(fact, 4, '线索记录')
        self.assertEqual(sorted(f['value'] for f in self.evidence.active_facts()), ['2000', '3000'])
        self.assertTrue(self.evidence.rows[first].conflicts)

    def test_manual_catalog_validates_counts_grades_prices_and_categories(self):
        self.assertEqual(CLUE_CATALOG.parse_entry(8001, ('z',))[1]['value'], '4')
        self.assertEqual(CLUE_CATALOG.parse_entry(8201, ('14',))[1]['value'], '14')
        self.assertIn('珠宝饰品', CLUE_CATALOG.parse_entry(5001, ('珠宝饰品',))[0])
        self.assertEqual(CLUE_CATALOG.edit_value(total(500), ('2,000',))['value'], '2000')
        for cid, inputs in [(8201, ('3.5',)), (8001, ('X',)), (8401, ('27',)),
                            (5002, ('珠宝饰品', '珠宝饰品'))]:
            with self.subTest(cid=cid), self.assertRaises(ValueError):
                CLUE_CATALOG.parse_entry(cid, inputs)


class EvidenceIntegrationTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=folder, AUCTION_GAMEPLAY_LOG='1'))
        self.app = Calculator()

    def change(self, action, row=None, **fields):
        self.app.evidence_requests.put((self.app.evidence.auction, action, row.id if row else None, fields))
        self.app.apply_evidence_requests()
        self.assertIsNone(self.app.evidence_error)

    def test_manual_edits_reprice_final_without_a_new_capture_and_log_separately(self):
        app = self.app
        clue = total(1_000_000)
        frame = live(stats=[clue], verified_stats=[clue])
        self.assertEqual(app.feed_capture(frame, None).amount, '1,000,000')
        row, = app.evidence.rows.values()
        final = live('最终拍卖', 0, final=dict(highest=300_000, leading=False, left=1, seconds=10))
        app.feed_capture(final, None)
        capture_count = len(app.evidence_frames)
        self.change('edit', row, fact=total(1_400_000, '手动'))
        self.assertEqual(app.output.amount, '1,400,000')
        self.assertEqual(len(app.evidence_frames), capture_count)
        self.assertTrue(app.evidence.rows[row.id].locked)
        change, = app.evidence.ev_changes
        self.assertEqual((change['before'], change['after']), (1_000_000, 1_400_000))
        self.assertTrue(any('总价' in field for field in change['changes']))
        auction = app.evidence.auction
        app.feed_capture(dict(stage='结算', final_ready=True, total=1_500_000), None)
        self.assertEqual(app.evidence.auction, auction)
        self.assertTrue(app.evidence.rows[row.id].locked)
        log = json.loads(app.gameplay.path.read_text(encoding='utf8'))
        self.assertEqual(log['automatic_clue_observations'][0]['fact']['value'], '1000000')
        self.assertEqual(log['manual_clue_corrections'][0]['after']['fact']['value'], '1400000')
        self.assertEqual(log['evidence_ev_changes'][0]['after'], 1_400_000)
        app.feed_capture(live('角色选择', 0), None)
        self.assertNotEqual(app.evidence.auction, auction)
        self.assertFalse(app.evidence.rows)
        self.assertFalse(app.evidence.ev_changes)
        app.evidence_requests.put((auction, 'exclude', row.id, {}))
        app.apply_evidence_requests()
        self.assertIn('changed', app.evidence_error)

    def test_reveal_exclusion_removes_inference_and_restore_replays_capture(self):
        app = self.app
        app.feed_capture(live(offers=[offer(3004, True)]), None)
        row, = app.evidence.rows.values()
        self.assertIn('S', app.category_reveals.grade_fields)
        self.change('exclude', row)
        self.assertNotIn('S', app.category_reveals.grade_fields)
        self.change('exclude', row)
        self.assertIn('S', app.category_reveals.grade_fields)
        text, fact = CLUE_CATALOG.parse_entry(5001, ('珠宝饰品',))
        self.change('add', cid=5001, text=text, fact=fact, acquisition_round=1)
        self.assertIn('珠宝饰品', app.category_reveals.promised)
        self.assertTrue(any(row.manual and row.locked for row in app.evidence.rows.values()))

    def test_offered_red_card_can_be_excluded_without_marking_it_acquired(self):
        app = self.app
        app.feed_capture(live(offers=[offer(3005)]), None)
        row, = app.evidence.offers
        self.assertTrue(app.red_clue_seen)
        self.assertFalse(app.evidence.rows)
        self.change('exclude', row)
        self.assertFalse(app.red_clue_seen)
        app.feed_capture(live(offers=[offer(3005)]), None)
        self.assertFalse(app.red_clue_seen)

    def test_one_stale_round_read_does_not_discard_locked_clues(self):
        app = self.app
        clue = total(1_000_000)
        app.feed_capture(live(turn=3, stats=[clue], verified_stats=[clue]), None)
        row, = app.evidence.rows.values()
        self.change('lock', row)
        auction = app.evidence.auction
        app.feed_capture(live(turn=1), None)
        self.assertEqual((app.evidence.auction, app.session.turn), (auction, 3))
        self.assertTrue(app.evidence.rows[row.id].locked)
        app.feed_capture(live(turn=3), None)
        self.assertEqual(app.evidence.auction, auction)
        app.feed_capture(live(turn=1), None)
        app.feed_capture(live(turn=1), None)
        self.assertNotEqual(app.evidence.auction, auction)
        self.assertFalse(app.evidence.rows)

    def test_manual_random_receipt_uses_existing_draw_input_without_faking_a_board_change(self):
        app = self.app
        app.feed_capture(live(), None)
        text, fact = CLUE_CATALOG.parse_entry(2002, ())
        self.change('add', cid=2002, text=text, fact=fact, acquisition_round=1, acquisition_source='个人')
        self.assertEqual(sum(app.reveal_coverage.awards.values()), 2)
        self.assertIsNone(app.reveal_coverage.covered_count)
        self.assertFalse(app.selection_reveal.events)

    def test_manual_logging_does_not_change_automatic_confirmation_threshold(self):
        app = self.app
        clue = total(1_000_000)
        frame = live(stats=[clue])
        app.feed_capture(frame, None)
        self.assertFalse(app.evidence.rows)
        app.feed_capture(frame, None)
        self.assertEqual(len(app.evidence.rows), 1)
        other = total(1_400_000)
        for _ in range(2):
            app.feed_capture(live(stats=[other]), None)
        row, = app.evidence.rows.values()
        self.assertEqual(row.fact['value'], '1000000')
        self.assertEqual(row.conflicts[0][0], '1400000')


class OverlayGeometryTests(unittest.TestCase):
    def test_validate_saved_dimensions(self):
        self.assertEqual(dimensions({'window_size': [600, 700]}, (520, 540), (1280, 1024)), (600, 700))
        self.assertEqual(dimensions({'window_size': [1, '700']}, (520, 540), (1280, 1024)), (520, 540))

    def test_content_updates_and_evidence_toggle_preserve_native_window(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(folder), AUCTION_GAMEPLAY_LOG='0'))
        app = Calculator()

        class Backdrop:
            def __init__(self, root, table, preferences):
                self.settings = {'window_size': [580, 620]}
                self.window_size = self.settings['window_size']
                self.saved = self.percent = 0
                self.show_recommendations = True
                self.writes = []

            def set(self, value):
                pass

            def save(self):
                self.writes.append(self.window_size)

        with patch.dict(Panel.__init__.__globals__, CalculatorBackdrop=Backdrop):
            panel = Panel(root, app)
        root.update()
        root.geometry('620x660+75+85')
        root.update_idletasks()
        settled = tk.BooleanVar(root)
        root.after(100, lambda: settled.set(True))
        root.wait_variable(settled)
        panel.save_size()
        self.assertEqual(panel.backdrop.writes[-1], [620, 660])
        original = root.winfo_geometry()
        summary = (panel.amount.winfo_rootx(), panel.amount.winfo_rooty(), panel.action.winfo_rooty())
        paragraph = 'A changing diagnostic with long words and many lines. ' * 12
        for count in (1, 3, 0):
            app.output = Display('Live', caption=paragraph if count else 'EV',
                                 amount='3,247,000' if count else '—', risk_notice=paragraph * count,
                                 action=paragraph * count, cards=tuple((paragraph, '6000', 'Very long') for _ in range(count)))
            panel.render()
            root.update_idletasks()
            self.assertEqual(root.winfo_geometry(), original)
            self.assertEqual((panel.amount.winfo_rootx(), panel.amount.winfo_rooty(), panel.action.winfo_rooty()), summary)
        panel.toggle_evidence()
        root.update_idletasks()
        self.assertEqual(root.winfo_geometry(), original)
        self.assertTrue(panel.evidence_panel.winfo_ismapped())
        self.assertTrue(panel.evidence_panel.add_button.winfo_ismapped())
        app.feed(live())
        evidence = panel.evidence_panel
        evidence.refresh()
        evidence.add_button.invoke()
        dialog = next(child for child in evidence.winfo_children() if isinstance(child, tk.Toplevel))
        body, = dialog.winfo_children()
        search = next(child for child in body.winfo_children() if isinstance(child, tk.ttk.Entry))
        search.insert(0, '8201')
        results = next(child for child in body.winfo_children() if isinstance(child, tk.Listbox))
        self.assertEqual(results.size(), 1)
        editor = next(child for child in body.winfo_children() if isinstance(child, tk.ttk.Frame))
        value = next(child for child in editor.winfo_children() if isinstance(child, tk.ttk.Entry))
        value.insert(0, '14')
        buttons = [child for area in body.winfo_children() for child in area.winfo_children()
                   if isinstance(child, tk.ttk.Button)]
        next(button for button in buttons if button['text']=='Add & lock').invoke()
        app.apply_evidence_requests()
        row, = app.evidence.rows.values()
        self.assertEqual((row.cid, row.fact['value'], row.locked), (8201, '14', True))
        root.update_idletasks()
        self.assertEqual(root.winfo_geometry(), original)
        root.geometry('460x430+75+85')
        settled = tk.BooleanVar(root)
        root.after(100, lambda: settled.set(True))
        root.wait_variable(settled)
        self.assertTrue(evidence.add_button.winfo_ismapped())
        self.assertTrue(evidence.exclude_button.winfo_ismapped())
