"""A recorded auction replays offline to the same evidence state and attributed EV moves."""
import gzip
import json
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_evidence_ui import live, total
from test_remediation import Calculator
from session_replay import compare, load_stream, main, replay, snapshot_rows

ROOM = 100_000
MARKS = [dict(x=1, y=1, w=1, h=1, q='A', cat='', id=0)]
COUNTS = [dict(scope='全部', kind=kind, value='2', owner='1P') for kind in ('件数', '占格')]


def board(turn, stage='线索购买', **fields):
    return live(stage, turn, rows=3, marks=MARKS, board_complete=True, **fields)


class SessionReplayTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=folder, AUCTION_GAMEPLAY_LOG='1'))
        self.app = Calculator()
        self.app.room_choice = ROOM

    def play(self):
        app = self.app
        frames = [live(turn=1), live(turn=1), board(2), board(2), board(2, stats=COUNTS), board(2, stats=COUNTS),
                  live('角色选择', 0), board(2, stats=COUNTS), board(2, '线索拍卖'), board(2, '线索拍卖'),
                  board(3), board(3)]
        for index, frame in enumerate(frames):
            app.feed_capture(dict(frame, captured=1_000+index*.6), None)
        row = next(row for row in app.evidence.rows.values() if row.fact and row.fact['kind'] == '件数')
        app.evidence_requests.put((app.evidence.auction, 'lock', row.id, {}))
        app.apply_evidence_requests()
        app.manual_red = 0
        for frame in (board(3, '公共线索'), board(3, '公共线索'), board(0, '最终拍卖', final=dict(
                highest=100_000, leading=False, left=3, seconds=9, step=500_000))):
            view = app.feed_capture(frame, None)
        live_state = (snapshot_rows(app.evidence), list(app.evidence.ev_trace), view.amount)
        app.feed_capture(dict(stage='结算', final_ready=True, total=150_000), None)
        return live_state

    def recorded(self):
        log = self.app.gameplay.path
        record, = [json.loads(line) for line in log.read_text(encoding='utf8').splitlines()]
        return log, record

    def test_recorded_auction_replays_to_identical_evidence_and_ev_trace(self):
        rows, trace, amount = self.play()
        log, record = self.recorded()
        self.assertEqual(record['status'], 'settled')
        stream = load_stream(log, record)
        self.assertIn(ROOM, [stream['start']['room_choice'],
                             *(event['settings'].get('room_choice') for event in stream['events'] if 'settings' in event)])
        self.assertTrue(any('evidence' in event for event in stream['events']))
        self.assertTrue(any(event.get('settings') == {'manual_red': 0} for event in stream['events']))
        repeated = [event for event in stream['events'] if event.get('repeats', 1) > 1]
        self.assertTrue(repeated)
        self.assertTrue(all(len(event['clock']) == event['repeats'] for event in repeated))
        clocks = [clock for event in stream['events'] if 'clock' in event for clock in event['clock']]
        self.assertEqual(clocks[:3], [0., .6, 1.2])
        first = replay(stream)
        second = replay(stream)
        self.assertEqual(first['final_rows'], rows)
        self.assertEqual(first['final_rows'], second['final_rows'])
        self.assertTrue(any(row['locked'] for row in first['final_rows']))
        strip = lambda entries: [{k: v for k, v in entry.items() if k != 'at'} for entry in entries]
        self.assertEqual(strip(first['ev_trace']), strip(second['ev_trace']))
        self.assertEqual(strip(first['ev_trace']), strip(json.loads(json.dumps(trace))))
        self.assertIsNone(compare(record['evidence_ev_trace'], first['ev_trace']))
        self.assertEqual(first['displays'][-2]['amount'], amount)
        origins = [transition['origin'] for transition in first['transitions']]
        self.assertIn('manual', origins)
        report, = main([str(log), '--out', str(log.parent / 'report.json')])
        self.assertIsNone(report['divergence'])
        self.assertTrue((log.parent / 'report.json').exists())

    def test_replay_can_be_disabled_and_is_compressed(self):
        self.play()
        log, record = self.recorded()
        with gzip.open(log.parent / record['replay_file'], 'rt', encoding='utf8') as stream:
            self.assertEqual(json.load(stream)['version'], 1)
        with patch.dict(os.environ, AUCTION_REPLAY_LOG='0'):
            self.assertIsNone(Calculator().replay_recorder)


if __name__ == '__main__':
    unittest.main()
