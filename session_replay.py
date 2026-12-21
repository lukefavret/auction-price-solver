"""Record the exact calculator inputs of an auction and replay them offline.

The gameplay log keeps deduplicated OCR observations for analysis. That is
not enough to rerun the calculator: clue confirmation, round changes and
menu resets depend on consecutive identical frames, manual corrections and
overlay settings. ``ReplayRecorder`` keeps the full ordered input stream of
one auction, compressing only consecutive identical frames into a repeat
count. ``replay`` feeds that stream to a headless calculator whose board
forecasts are solved synchronously with no deadline, so the same stream and
code always give the same evidence state and EV trace.

Command line::

    python session_replay.py auctions.jsonl [--auction ID] [--out report.json]
"""
import argparse
import gzip
import json
import os
from pathlib import Path
import sys
from copy import deepcopy
from tempfile import TemporaryDirectory
from time import monotonic
from types import SimpleNamespace

from gameplay_log import freeze

VERSION = 1
SETTINGS = ('room_choice', 'manual_red', 'manual_cells', 'selection_mode')


class ReplayRecorder:
    """Ordered calculator inputs for one auction.

    Frame clocks matter to inference (reveal animations are timed from
    ``captured``), so each event keeps the capture clock of every repeat,
    relative to the start of the stream."""

    def __init__(self):
        self.events = []
        self.start = None
        self.settings = None
        self.frames = 0
        self.origin = None
        self.last_clock = None

    def begin(self, settings):
        # A new auction starts while the calculator is handling the frame
        # that revealed it. That frame opens the new stream.
        last = self.events[-1] if self.events and 'frame' in self.events[-1] else None
        self.events = []
        self.start = dict(settings)
        self.settings = dict(settings)
        self.frames = 0
        self.origin = self.last_clock
        if last:
            self.events.append(dict(last, repeats=1, clock=[0.]))
            self.frames = 1

    def observe_settings(self, settings):
        settings = dict(settings)
        if self.start is None:
            self.begin(settings)
        elif settings != self.settings:
            self.events.append(dict(settings={key: settings[key] for key in settings
                                              if settings[key] != self.settings.get(key)}))
            self.settings = settings

    def frame(self, frame, settings):
        self.observe_settings(settings)
        captured = frame is not None and frame.get('captured') is not None
        clock = frame['captured'] if captured else monotonic()
        if self.origin is None:
            self.origin = clock
        self.last_clock = clock
        relative = round(clock-self.origin, 3)
        data = None if frame is None else freeze({key: value for key, value in frame.items()
                                                  if key not in ('_read_started', 'captured')})
        self.frames += 1
        last = self.events[-1] if self.events else None
        if last is not None and 'frame' in last and last['frame'] == data and last['captured'] == captured:
            last['repeats'] += 1
            last['clock'].append(relative)
        else:
            self.events.append(dict(frame=data, repeats=1, clock=[relative], captured=captured))

    def evidence(self, request, error):
        auction, action, row_id, fields = request
        self.events.append(dict(evidence=dict(action=action, row=row_id, fields=freeze(fields)),
                                error=error))

    def stream(self):
        return dict(version=VERSION, start=self.start, frames=self.frames, events=self.events)

    def save(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix('.tmp')
        with gzip.open(temporary, 'wt', encoding='utf-8') as stream:
            json.dump(freeze(self.stream()), stream, ensure_ascii=False, allow_nan=False)
        os.replace(temporary, path)


class SynchronousJob:
    def __init__(self, result):
        self.result = result
        self.cancelled = False

    def current(self):
        return self.result


class SynchronousForecast:
    """A LiveForecast stand-in that solves each new state to completion."""

    seconds = 14

    def __init__(self):
        self.cache = {}

    def request(self, state, limits, started, observed=None, cases=()):
        from calculator_live import BoardInfeasible, BoardSearch, SearchResult, SearchStopped, solve_board
        from dataclasses import replace
        if state is None:
            return None
        key = (state, observed, tuple(n for n, _ in cases))
        if key not in self.cache:
            job = BoardSearch(limits, float('inf'), observed, cases)
            try:
                solve_board(state, job)
            except SearchStopped:
                pass
            except BoardInfeasible:
                job.result = SearchResult(infeasible=True)
            self.cache[key] = SynchronousJob(replace(job.result, finished=True))
        return self.cache[key]

    def clear(self):
        pass

    def close(self):
        pass


def load_calculator():
    from unittest.mock import patch
    if sys.platform == 'win32':
        from auction_calculator import Calculator
        return Calculator
    adapters = {'calculator_backdrop': SimpleNamespace(CalculatorBackdrop=None),
                'source': SimpleNamespace(GameSource=None, find_game=None, u=None)}
    with patch.dict(sys.modules, adapters):
        from auction_calculator import Calculator
    return Calculator


def snapshot_rows(evidence):
    return [dict(id=row.id, text=row.text, source=row.source, round=row.round, cid=row.cid,
                 fact=row.fact, locked=row.locked, excluded=row.excluded, manual=row.manual,
                 conflicts=len(row.conflicts)) for row in evidence.rows.values()]


def replay(stream, *, before_settlement=False):
    """Feed a recorded stream to a fresh headless calculator.

    Returns the per-frame display, every evidence state transition and the
    attributed EV trace."""
    from unittest.mock import patch
    if stream.get('version') != VERSION:
        raise ValueError(f"Unsupported replay stream version {stream.get('version')}")
    Calculator = load_calculator()
    with TemporaryDirectory() as folder, patch.dict(os.environ, LOCALAPPDATA=folder, AUCTION_GAMEPLAY_LOG='0'):
        app = Calculator()
    app.live = SynchronousForecast()
    start = stream.get('start') or {}
    for key in SETTINGS:
        if key in start:
            setattr(app, key, start[key])
    displays, transitions = [], []
    last_version = None

    def capture_state(index, origin):
        nonlocal last_version
        evidence = app.evidence
        version = (evidence.auction, evidence.version)
        if version != last_version:
            transitions.append(dict(index=index, origin=origin, auction=evidence.auction,
                                    rows=snapshot_rows(evidence),
                                    active_facts=evidence.active_facts()))
            last_version = version

    index = 0
    final = None
    final_method = 'replay'
    for event in stream['events']:
        if before_settlement and (event.get('frame') or {}).get('stage') == '结算':
            break
        if 'settings' in event:
            for key, value in event['settings'].items():
                setattr(app, key, value)
            app.settings_edit.set()
            continue
        if 'evidence' in event:
            request = event['evidence']
            app.evidence_requests.put((app.evidence.auction, request['action'], request['row'],
                                       request['fields'] or {}))
            app.apply_evidence_requests()
            capture_state(index, 'manual')
            continue
        for clock in event['clock']:
            frame = deepcopy(event['frame'])
            if frame is not None and event['captured']:
                frame['captured'] = clock
            # Frames without a capture clock (overlay setting refreshes) read
            # the wall clock in the reveal trackers; give them the recorded one.
            with patch('peak_reveal.monotonic', lambda clock=clock: clock):
                view = app.feed(frame)
            app.output = view
            if frame and frame.get('stage') == '最终拍卖':
                final = app.forecast
                final_method = 'exact' if view.reliability_source=='线索已确定' else 'replay'
            displays.append(dict(index=index, stage=view.stage, caption=view.caption, amount=view.amount))
            capture_state(index, 'frame')
            index += 1
    return dict(frames=index, displays=displays, transitions=transitions,
                final_forecast=final, final_method=final_method,
                ev_trace=app.evidence.ev_trace, ev_changes=app.evidence.ev_changes,
                final_rows=snapshot_rows(app.evidence))


def compare(recorded, replayed):
    """Find the first EV move whose cause differs between the live record and a replay.

    The live overlay shows time-limited intermediate samples, so sampling
    moves and exact values can legitimately differ. Evidence, input and
    estimator moves must occur in the same order for the same stream and
    code; a difference there is a model or code change, or a lost input."""
    live = [entry['cause'] for entry in recorded if entry['cause'] != 'sampling']
    offline = [entry['cause'] for entry in replayed if entry['cause'] != 'sampling']
    for index, (a, b) in enumerate(zip(live, offline)):
        if a != b:
            return dict(index=index, live=a, replay=b)
    if len(live) != len(offline):
        return dict(index=min(len(live), len(offline)), live_moves=len(live), replay_moves=len(offline))
    return None


def load_stream(log_path, record):
    name = record.get('replay_file')
    if not name:
        raise ValueError(f"Auction {record.get('auction_id')} has no replay stream")
    with gzip.open(Path(log_path).parent / name, 'rt', encoding='utf-8') as stream:
        return json.load(stream)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('log', help='Path to auctions.jsonl')
    parser.add_argument('--auction', help='Replay one auction ID (default: all with streams)')
    parser.add_argument('--out', help='Write the full replay report as JSON')
    args = parser.parse_args(argv)
    reports = []
    with open(args.log, encoding='utf-8') as lines:
        for line in lines:
            record = json.loads(line)
            if args.auction and record.get('auction_id') != args.auction or not record.get('replay_file'):
                continue
            result = replay(load_stream(args.log, record))
            divergence = compare(record.get('evidence_ev_trace', []), result['ev_trace'])
            reports.append(dict(auction_id=record['auction_id'], status=record.get('status'),
                                build=record.get('build'), divergence=divergence, **result))
            causes = {}
            for entry in result['ev_trace']:
                causes[entry['cause']] = causes.get(entry['cause'], 0)+1
            print(f"{record['auction_id']}  frames {result['frames']}  evidence transitions "
                  f"{len(result['transitions'])}  EV moves {causes or 'none'}  "
                  f"{'matches live trace' if divergence is None else 'diverges at move ' + str(divergence['index'])}")
    if args.out:
        Path(args.out).write_text(json.dumps(freeze(reports), ensure_ascii=False, indent=1), encoding='utf-8')
    return reports


if __name__ == '__main__':
    main()
