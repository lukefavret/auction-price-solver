"""Local, versioned observations and forecasts for settled-auction evaluation."""
from datetime import datetime, timezone
import hashlib
import json
import math
import subprocess
import sys
from uuid import uuid4

import numpy as np


PLAY_STAGES = frozenset(('线索购买', '线索拍卖', '公共线索', '最终拍卖', '线索记录', '抢拍公示'))
OBSERVED_FIELDS = ('stage', 'turn', 'rows', 'marks', 'board_complete', 'unmarked_cells',
                   'stats', 'verified_stats', 'text', 'ocr_clues', 'confirmed_text',
                   'confirmed_reveals', 'prior_reveals', 'skill_text', 'clue_sources', 'red_clue_visible',
                   'roles', 'excluded_red_art', 'record_outlines',
                   'offers', 'clue_visible', 'fee', 'reference', 'spent', 'wallet', 'final')
RECEIPT_FIELDS = ('final_ready', 'warehouse_visible', 'total', 'own_won', 'own_expense',
                  'net', 'settlement_readings', 'warehouse_mask', 'settled_board')


def verified_value(log):
    """Require agreement between the receipt and the itemized settlement."""
    board = log.get('settled_board') or {}
    total = (log.get('settle') or {}).get('box_value')
    if (board.get('status') != 'complete' or type(total) is not int or total <= 0
            or total != board.get('box_value')):
        return None
    values = [item.get('exact_value') for item in board.get('items', ())]
    if all(type(v) is int and v > 0 for v in values) and sum(values) == total:
        return total
    return None


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def freeze(value):
    """Copy an input at observation time and name fields in named tuples."""
    if hasattr(value, '_asdict'):
        return freeze(value._asdict())
    if isinstance(value, dict):
        return {str(key): freeze(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [freeze(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return [freeze(item) for item in sorted(value)]
    if isinstance(value, np.ndarray):
        return freeze(value.tolist())
    if isinstance(value, np.generic):
        return freeze(value.item())
    if isinstance(value,float) and not math.isfinite(value):
        return None
    return value


def build_identity(root):
    try:
        if getattr(sys, 'frozen', False):
            with open(sys.executable, 'rb') as executable:
                return {'executable_sha256': hashlib.file_digest(executable, 'sha256').hexdigest()}
        revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root,
                                           stderr=subprocess.DEVNULL, text=True, timeout=3).strip()
        status = subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=no'],
                                         cwd=root, stderr=subprocess.DEVNULL, timeout=3)
        return {'git_revision': revision, 'tracked_changes': bool(status)}
    except (OSError, subprocess.SubprocessError):
        return None


class GameplayLog:
    def __init__(self, archive, build):
        self.archive = archive
        self.path = archive.root / 'gameplay' / 'auctions.jsonl'
        self.build = build
        self.auction = None
        self.final_bid_pixels = None
        self.settled = False
        self.last_observation = None
        self.last_receipt = None

    def observe(self, frame, effective_turn=None):
        stage = frame['stage']
        if stage not in PLAY_STAGES and stage != '结算':
            return
        if stage=='结算' and self.settled:
            return
        if self.auction is None:
            self.settled=False
            self.auction = dict(version=1, auction_id=uuid4().hex, build=self.build,
                                started_at=utc_now(), observations=[], forecasts=[],
                                receipt_attempts=[], receipt_images={},
                                final_grade_counts=None)
            self.last_observation = self.last_receipt = None
        if stage=='结算':
            receipt = freeze({key: frame.get(key) for key in RECEIPT_FIELDS})
            if receipt.get('final_ready'):
                readings = receipt.get('settlement_readings') or {}
                self.auction.update(settle=dict(box_value=receipt['total'],
                                                winner_cost=readings.get('winner_expense')),
                                    settled_board=receipt.get('settled_board'))
                self.auction['verified_value'] = verified_value(self.auction)
            if receipt != self.last_receipt:
                self.auction['receipt_attempts'].append(dict(at=utc_now(), observations=receipt))
                self.last_receipt = receipt
            return
        observed = freeze({key: frame.get(key) for key in OBSERVED_FIELDS})
        signature = dict(observed)
        for field in ('ocr_clues','offers'):
            if signature[field] is not None:
                signature[field] = [{key:value for key,value in row.items()
                                     if key not in ('confidence','text_confidence')} for row in signature[field]]
        if stage=='最终拍卖' and observed['final']:
            # Sample price changes and the explicit close, without logging each countdown tick.
            signature['final'] = {**observed['final'], 'seconds': (0 if observed['final'].get('seconds')==0
                                                               else None)}
        if signature == self.last_observation:
            return
        self.last_observation = signature
        self.auction['observations'].append(dict(at=utc_now(), effective_turn=effective_turn,
                                                  observations=observed))

    def forecast(self, payload):
        if self.auction is None:
            return
        row = freeze(payload)
        checkpoints = self.auction['forecasts']
        row['observation_count'] = len(self.auction['observations'])
        if checkpoints and all(checkpoints[-1].get(key)==row[key] for key in
                               ('stage', 'turn', 'observation_count', 'actionable')):
            if all(checkpoints[-1].get(key)==value for key,value in row.items()):
                return
            if checkpoints[-1].get('update'):
                checkpoints.pop()
            row['update']=True
        checkpoints.append(dict(row, at=utc_now()))

    def receipt_image(self, kind, png):
        if self.auction is None or kind in self.auction['receipt_images'] or png is None:
            return
        name = self.archive.save_receipt_image(self.auction['auction_id'], kind, png)
        self.auction['receipt_images'][kind] = name

    def finish(self, status):
        if self.auction is None:
            return
        row = dict(self.auction, status=status, ended_at=utc_now())
        self.auction = None
        self.final_bid_pixels = None
        self.settled=status=='settled'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(freeze(row), ensure_ascii=False, allow_nan=False) + '\n')
