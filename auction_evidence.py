"""Auction-local clue decisions and their provenance, independent of valuation."""
from dataclasses import asdict, dataclass, replace
from decimal import Decimal
from itertools import count
import re

from clue_rules import CATEGORIES, GRADES, names_red_grade
from game_english import CATEGORY_ALIASES, canonical_text
from gameplay_log import utc_now

AUCTIONS = count(1)
SOURCES = {'公共线索': '公共', '线索购买': '个人', '线索拍卖': '竞拍'}
WITNESSES = {'最高品质单价', '占格最多单价', '最高品质单件占格'}
TRACE_LIMIT = 5000
ACQUIRED = frozenset(SOURCES.values())


def clue_text(text):
    return canonical_text(text).replace('服饰日用', '日用服饰').strip(' 。.！!')


def fact_key(fact):
    return fact['scope'], fact['kind']


def interval(fact):
    return Decimal(str(fact['value'])), Decimal(str(fact.get('upper', fact['value'])))


def owns_offer(stage, offer):
    return (stage == '线索购买' and offer.get('obtained') or
            stage == '线索拍卖' and offer.get('won') and offer.get('who') == 1)


def source_for(fact, stage):
    return fact.get('record_source') or ('角色' if fact.get('source') == '技能记录' else
           SOURCES.get(stage, '公共' if fact.get('owner') == '公共' else '个人'))


@dataclass(frozen=True)
class Clue:
    id: int
    text: str
    source: str
    round: int | None
    cid: int | None = None
    fact: dict | None = None
    slot: int | None = None
    acquisition: str = ''
    offered: bool = False
    locked: bool = False
    excluded: bool = False
    manual: bool = False
    conflicts: tuple = ()
    observed_at: int | None = None
    edited: bool = False


class Catalog:
    def __init__(self, texts, parse):
        self.texts = texts
        self.parse = parse
        self.patterns = {}
        self.exact = {}
        self.metrics = {}
        for cid, template in texts.items():
            text = clue_text(template)
            if '{' in text:
                pattern = re.escape(text)
                for token in ('{0}', '{1}'):
                    pattern = pattern.replace(re.escape(token), '(.+?)')
                self.patterns[cid] = re.compile(pattern)
                fact = self.parse(template.format('Z' if cid == 8001 else '100', ''))
                if fact:
                    self.metrics[fact_key(fact)] = cid
            else:
                self.exact[text] = cid

    def identify(self, text):
        text = clue_text(text)
        cid = self.exact.get(text) or next((cid for cid, pattern in self.patterns.items()
                                          if pattern.fullmatch(text)), None)
        fact = self.parse(text) if text and not cid else None
        return self.metrics.get(fact_key(fact)) if fact else cid

    def parse_entry(self, cid, values):
        if cid == 8001:
            values = [values[0].upper().removesuffix('-RANK').strip()]
        elif cid in (5001, 5002, 5004):
            values = [CATEGORY_ALIASES.get(value.casefold(), clue_text(value)) for value in values]
        text = self.texts[cid].format(*values)
        fact = self.parse(text)
        if fact is None and cid in self.patterns:
            categories = [clue_text(value) for value in values]
            if (cid not in (5001, 5002, 5004) or len(set(categories)) != len(categories)
                    or any(value not in CATEGORIES for value in categories)):
                raise ValueError('Enter a valid clue value.')
        return text, fact

    @staticmethod
    def edit_value(fact, values):
        kind = fact['kind']
        parsed = []
        for value in values:
            if kind == '最高品质' and value.upper() in tuple(GRADES):
                parsed.append(Decimal(GRADES.index(value.upper())))
                continue
            if not re.fullmatch(r'(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,2})?', value):
                raise ValueError('Enter a valid clue value.')
            number = Decimal(value.replace(',', ''))
            if (kind in ('件数', '占格', '最高品质单件占格') and (number != int(number) or number > 120)
                    or kind in ('总价', '最高品质单价', '占格最多单价') and number % 50
                    or kind == '最高品质' and (number != int(number) or number >= len(GRADES))
                    or kind not in ('件数', '占格', '总价', '最高品质') and number == 0):
                raise ValueError('Enter a valid clue value.')
            parsed.append(number)
        if len(parsed) == 2 and parsed[0] > parsed[1]:
            raise ValueError('The upper value must be at least the lower value.')
        edited = dict(fact, value=format(parsed[0], 'f'))
        if len(parsed) == 2:
            edited['upper'] = format(parsed[1], 'f')
        return edited


class AuctionEvidence:
    def __init__(self, catalog):
        self.auction = next(AUCTIONS)
        self.catalog = catalog
        self.rows = {}
        self.offers = ()
        self.offer_history = {}
        self.offer_keys = {}
        self.red_rows = set()
        self.fact_aliases = {}
        self.offer_phase = None
        self.observations = []
        self.corrections = []
        self.ev_changes = []
        self.ev_trace = []
        self.last_forecast = None
        self.last_mean = None
        self.last_diagnostics = None
        self.changed_inputs = set()
        self.changed_kinds = set()
        self.facts_in_use = ()
        self.model_facts = ()
        self.signals_in_use = ()
        self._observed = set()
        self._ids = count(1)
        self.version = 0
        self.reveal_overrides = False
        self.card_reads = (None, set())
        self.retired_shop_slots = set()

    def automatic(self, row, result='accepted', against=None):
        observation = dict(text=row.text, source=row.source, round=row.round, cid=row.cid,
                           fact=row.fact, slot=row.slot, offered=row.offered, result=result, against=against,
                           channel=row.acquisition, clue_row=row.id)
        signature = repr({key: value for key, value in observation.items() if key != 'clue_row'})
        if signature not in self._observed:
            self._observed.add(signature)
            self.observations.append(dict(observation, at=utc_now()))

    def put(self, row):
        if self.rows.get(row.id) != row:
            self.rows[row.id] = row
            self.version += 1

    def numeric_row(self, fact):
        key = fact_key(fact)
        lo, hi = interval(fact)
        alias = self.fact_aliases.get((key, lo, hi))
        if alias is not None:
            return self.rows[alias]
        return next((row for row in self.rows.values() if row.fact and fact_key(row.fact) == key and
                     (key[1] not in WITNESSES or interval(row.fact) == (lo, hi))), None)

    def use_fact(self, fact, turn, stage):
        source = source_for(fact, stage)
        acquisition = fact.get('source', '实时消息')
        known_round = (turn or None) if stage in SOURCES else None
        text = fact.get('clue_text', '')
        cid = self.catalog.identify(text) if text else self.catalog.metrics.get(fact_key(fact))
        card = self.find_card(text, cid, source, known_round, fact.get('clue_slot')) if acquisition != '完整轮廓' else None
        old = self.numeric_row(fact)
        if card and ((card.cid and cid and card.cid != cid) or
                     (card.fact and fact_key(card.fact) != fact_key(fact))):
            self.conflict(card, replace(card, text=text or str(fact['value']), cid=cid, fact=dict(fact),
                                        acquisition=acquisition), card_identity=True)
            return
        known_round = (card.round if card else None) or known_round
        proposed = Clue(old.id if old else card.id if card else next(self._ids), text, source, known_round,
                        cid, dict(fact), fact.get('clue_slot'), acquisition)
        if old:
            before, after = interval(old.fact), interval(fact)
            overlap = max(before[0], after[0]) <= min(before[1], after[1])
            if card and card.id != old.id and not card.locked and not card.excluded:
                del self.rows[card.id]
                self.version += 1
            if not overlap:
                self.conflict(old, proposed)
                return
            self.automatic(proposed, 'corroborated', old.id)
            if old.locked or old.excluded or old.edited:
                return
            narrower = after != before and after[0] >= before[0] and after[1] <= before[1]
            record = acquisition in ('线索记录', '技能记录')
            direct = acquisition in ('线索记录', '技能记录', '实时消息')
            old_direct = old.acquisition in ('线索记录', '技能记录', '实时消息')
            better = after == before and (record and old.acquisition not in ('线索记录', '技能记录')
                                          or direct and not old_direct)
            if narrower or better:
                self.put(replace(proposed, round=old.round or known_round, cid=cid or old.cid,
                                 source=old.source if old.round else source, slot=old.slot or proposed.slot,
                                 text=text or old.text, conflicts=old.conflicts, observed_at=old.observed_at))
            elif (old.round is None and known_round) or (not old.cid and cid):
                self.put(replace(old, round=old.round or known_round, cid=old.cid or cid, text=old.text or text))
            return
        self.automatic(proposed)
        if card:
            proposed = replace(proposed, locked=card.locked, excluded=card.excluded,
                               manual=card.manual, edited=card.edited, observed_at=card.observed_at)
        self.put(proposed)

    def conflict(self, established, observed, *, card_identity=False):
        if card_identity:
            value, upper, channel = observed.text, None, 'Card identity'
        else:
            value, upper, channel = observed.fact['value'], observed.fact.get('upper'), observed.acquisition
        conflict = (value, upper, observed.source, observed.round, channel)
        self.automatic(observed, 'conflict', established.id)
        if conflict not in established.conflicts:
            self.put(replace(established, conflicts=(*established.conflicts, conflict)))

    def active_facts(self):
        return [dict(row.fact) for row in self.rows.values() if row.fact and not row.excluded and
                (row.manual or row.locked or row.acquisition != '完整轮廓' or
                 not self.blocked(row.text, row.cid, row.source, row.round, row.slot))]


    def provisional(self, facts, stage='', turn=None):
        return [fact for fact in facts if self.numeric_row(fact) is None and
                not self.blocked(fact.get('clue_text', ''), self.catalog.identify(fact.get('clue_text', '')),
                                 source_for(fact, stage), turn, fact.get('clue_slot'))]

    def find_card(self, text, cid, source, turn, slot=None, *, historical=False):
        text = clue_text(text)
        def matches(row):
            # Category templates can produce different clues on the same round.
            if cid and cid == row.cid and ('品类下全部藏品' not in text or '{' in row.text):
                return True
            return bool(text and clue_text(row.text) == text)
        candidates = [row for row in self.rows.values() if row.source == source and
                      (turn is None or row.round in (None, turn)) and
                      (slot is None or row.slot in (None, slot))]
        if historical:
            retired = next((row for row in candidates if row.id in self.retired_shop_slots and matches(row)), None)
            if retired:
                return retired
        found = next((row for row in candidates if slot and row.slot == slot and row.round == turn
                      and row.id not in self.retired_shop_slots),
                     next((row for row in candidates if matches(row) and
                           (not row.fact or row.acquisition != '完整轮廓')), None))
        if found or turn is None or source not in ACQUIRED:
            return found
        # The same card read under another acquisition channel in the same
        # round is one clue: a shop or auction card seen again on a frame
        # classified as the public stage must not become a second clue.
        return next((row for row in self.rows.values() if row.source in ACQUIRED and row.source != source
                     and row.round == turn and not row.offered and matches(row) and
                     (not row.fact or row.acquisition != '完整轮廓')), None)

    def blocked(self, text, cid, source, turn, slot=None):
        row = self.find_card(text, cid, source, turn, slot, historical=True)
        if not row:
            return False
        return (row.excluded or row.edited or
                bool(slot and cid and row.cid and row.cid != cid))


    def observe_card(self, text, cid, source, turn, index, slot=None):
        if not (text or cid):
            return
        old = self.find_card(text, cid, source, turn, slot)
        proposed = Clue(old.id if old else next(self._ids), text or self.catalog.texts[cid], source, turn,
                        cid, slot=slot, observed_at=index)
        if old:
            # A different card in a previously acquired slot is a competing read.
            if old.cid and cid and old.cid != cid:
                self.conflict(old, proposed, card_identity=True)
            else:
                self.automatic(proposed, 'corroborated', old.id)
                if not (old.locked or old.excluded or old.edited):
                    self.put(replace(old, round=old.round or turn, cid=old.cid or cid,
                                     slot=old.slot or slot, observed_at=old.observed_at if old.observed_at is not None else index,
                                     text=old.text if old.text and ('{' not in old.text or '{' in proposed.text) else proposed.text))
            return
        self.automatic(proposed)
        self.put(proposed)

    def observe_shop_replacement(self, frame, turn):
        if frame['stage'] != '线索购买':
            return
        for offer in frame.get('offers', ()):
            if offer.get('obtained') or not offer.get('buy_enabled') or offer.get('id') not in self.catalog.texts:
                continue
            # A different recognized card with a live Buy button is a fresh
            # offer. Keep the old acquisition and retire only its slot binding.
            row = self.find_card('', offer['id'], SOURCES['线索购买'], turn, offer['slot'])
            if row and row.slot == offer['slot'] and row.cid and row.cid != offer['id']:
                self.retired_shop_slots.add(row.id)

    def observe_cards(self, frame, turn, index):
        stage = frame['stage']
        self.observe_shop_replacement(frame, turn or None)
        source = SOURCES.get(stage, '记录')
        if stage in SOURCES:
            offered = []
            for offer in frame.get('offers', ()):
                cid = offer.get('id')
                slot = offer['slot']
                text = self.catalog.texts.get(cid, offer.get('text') or 'Unknown clue')
                if owns_offer(stage, offer):
                    if cid in self.catalog.texts:
                        self.observe_card('', cid, source, turn or None, index, slot)
                elif not offer.get('won'):
                    key = (turn or None, source, slot, cid)
                    row = self.offer_history.get(key)
                    if row is None:
                        row = self.offer_history[key] = Clue(next(self._ids), text, source, turn or None,
                                                             cid, slot=slot, offered=True)
                        self.offer_keys[row.id] = key
                    offered.append(row)
                    self.automatic(row, 'offered')
            if stage == '公共线索' or offered or self.offer_phase != (turn, stage) or frame.get('offers'):
                self.set_offers(tuple(offered), (turn, stage))
        elif stage == '最终拍卖':
            self.set_offers((), None)
        source_by_text = frame.get('clue_sources', {})
        texts = dict.fromkeys((*frame.get('confirmed_text', ()), *frame.get('confirmed_reveals', ())))
        if stage == '线索记录':
            texts.update(dict.fromkeys(frame.get('skill_text', ())))
        # Like numeric clues, a card's text must be read on two consecutive
        # frames of the same stage and round before it becomes a clue. A
        # single frame misclassified during a stage transition would otherwise
        # file the previous stage's card under the wrong source.
        phase, previous = (turn, stage), self.card_reads
        self.card_reads = (phase, set(texts))
        if previous[0] != phase:
            return
        for text in [text for text in texts if text in previous[1]]:
            if self.catalog.parse(text):
                continue
            origin = source_by_text.get(text, source)
            self.observe_card(text, self.catalog.identify(text), origin,
                              (turn or None) if stage in SOURCES else None, index)

    def visible_offers(self):
        current = {row.id for row in self.offers}
        previous = sorted((row for row in self.offer_history.values()
                           if row.id not in current and (row.excluded or row.id in self.red_rows)),
                          key=lambda row: row.id)
        return (*self.offers, *previous)

    def offer_row(self, source, turn, offer):
        return self.offer_history.get((turn, source, offer['slot'], offer.get('id')))

    def set_offers(self, rows, phase):
        if self.offers != rows:
            self.offers = rows
            self.version += 1
        self.offer_phase = phase

    def filter_frame(self, frame, turn, index):
        stage = frame['stage']
        source = SOURCES.get(stage, '记录')
        when = (turn or None) if stage in SOURCES else None
        sources = frame.get('clue_sources', {})
        slots = {item.get('text'): item.get('slot') for item in frame.get('ocr_clues', ())}
        def allowed(text):
            return not self.blocked(text, self.catalog.identify(text), sources.get(text, source), when, slots.get(text))
        filtered = dict(frame)
        for key in ('text', 'confirmed_text', 'confirmed_reveals', 'skill_text', 'prior_reveals'):
            if key in filtered:
                filtered[key] = [text for text in frame[key] if allowed(text)]
        filtered['offers'] = []
        for offer in frame.get('offers', ()):
            row = (None if owns_offer(stage, offer) else self.offer_row(source, when, offer))
            if (row and row.excluded or
                    self.blocked('', offer.get('id'), source, when, offer['slot'])):
                offer = dict(offer, id=None, red_clue_visible=False)
            filtered['offers'].append(offer)
        for key in ('stats', 'verified_stats'):
            if key in frame:
                filtered[key] = [f for f in frame[key] if not
                                 ((row := self.numeric_row(f)) and row.excluded)]
        if any(not allowed(item.get('text', '')) for item in frame.get('ocr_clues', ())):
            filtered['red_clue_visible'] = any(names_red_grade(item.get('text', '')) and
                                               allowed(item.get('text', '')) and item.get('confidence', 0) > .78
                                               for item in frame.get('ocr_clues', ()))
        manual = [row for row in self.rows.values() if row.edited and not row.fact and not row.excluded
                  and row.observed_at == index]
        filtered['manual_reveals'] = [row.text for row in manual]
        filtered['manual_awards'] = [(row.round, row.source, row.slot, row.id, row.cid) for row in manual
                                     if row.cid in self.catalog.texts]
        if manual:
            filtered['clue_sources'] = {**sources, **{row.text: '手动' for row in manual}}
        return filtered

    def correct(self, action, row_id, *, turn, index, cid=None, text='', fact=None,
                acquisition_round=None, acquisition_source=None):
        offer_key = self.offer_keys.get(row_id)
        if offer_key and action == 'exclude':
            old = self.offer_history[offer_key]
            row = replace(old, excluded=not old.excluded)
            self.offer_history[offer_key] = row
            self.set_offers(tuple(row if item.id == row_id else item for item in self.offers), self.offer_phase)
            self.version += 1
            self.reveal_overrides = True
            self.corrections.append(dict(at=utc_now(), action=action, round=turn or None,
                                         before=asdict(old), after=asdict(row)))
            return row
        old = self.rows.get(row_id) if action != 'add' else None
        if action != 'add' and old is None:
            raise ValueError('Select an acquired clue.')
        if action in ('add', 'edit'):
            offer = self.offer_history[offer_key] if offer_key and offer_key[-1] == cid else None
            source = old.source if old else acquisition_source or (offer.source if offer else '手动')
            round_hint = acquisition_round or (old.round if old else offer.round if offer else turn) or None
            target = self.numeric_row(fact) if fact else None
            if not target and (old or offer):
                target = self.find_card(text, cid, source, round_hint,
                                        old.slot if old else offer.slot if offer else None)
            if not target and action == 'add' and not fact:
                target = next((row for row in self.rows.values() if row.cid == cid and
                               clue_text(row.text) == clue_text(text) and
                               row.round in (None, round_hint)), None)
            if old and old.fact and (not fact or fact_key(old.fact) != fact_key(fact)):
                raise ValueError('Edit the value of this clue.')
            if target and target != old:
                if action == 'edit':
                    raise ValueError('This clue already exists. Edit its existing row.')
                old = target
            if old and old.fact and old.fact['kind'] in WITNESSES and interval(old.fact) != interval(fact):
                self.fact_aliases[(fact_key(old.fact), *interval(old.fact))] = old.id
            row = replace(old, cid=cid or old.cid, text=text or old.text, fact=dict(fact) if fact else None,
                          locked=True, excluded=False, manual=True, edited=True,
                          round=acquisition_round if acquisition_round is not None else old.round,
                          observed_at=old.observed_at if old.observed_at is not None else index) if old else Clue(
                next(self._ids), text, source, acquisition_round if acquisition_round is not None else (turn or None),
                cid, dict(fact) if fact else None, slot=offer.slot if offer and offer.cid == cid else None,
                locked=True, manual=True, edited=True, observed_at=index)
        elif action == 'lock':
            if old.fact is None and '{' in old.text:
                raise ValueError('Enter the clue value before locking.')
            row = replace(old, locked=not old.locked)
        elif action == 'exclude':
            row = replace(old, excluded=not old.excluded)
        else:
            raise ValueError('Unknown evidence action.')
        if row != old:
            self.put(row)
            self.corrections.append(dict(at=utc_now(), action=action, round=turn or None,
                                         before=asdict(old) if old else None, after=asdict(row)))
            if action != 'lock' and (not row.fact or row.text or old and old.text):
                self.reveal_overrides = True
        return row

    def forecast(self, mean, facts, inputs, row_ids, signals=(), diagnostics=None):
        """Track the inputs behind each displayed EV and attribute every move.

        A move is attributed to ``evidence`` when accepted clue facts, clue
        rows or reveal signals changed, to ``inputs`` when other model inputs
        (board, reference range, round, room or manual overrides) changed, to
        ``method`` when only the estimator producing the number changed, and
        otherwise to ``sampling``: the same inputs and estimator with a
        different number of seeded batches. Nothing is smoothed.
        """
        facts = tuple(sorted(set(facts)))
        row_ids = tuple(sorted(row_ids))
        signals = tuple(sorted(set(signals)))
        current = (facts, inputs, row_ids, signals)
        diagnostics = dict(diagnostics or {})
        if current != self.last_forecast:
            if self.last_forecast is not None:
                old_facts, old_inputs, old_ids, old_signals = self.last_forecast
                self.changed_inputs.update(f'+ {key} {lo:g}–{hi:g}' for key, lo, hi in set(facts)-set(old_facts))
                self.changed_inputs.update(f'− {key} {lo:g}–{hi:g}' for key, lo, hi in set(old_facts)-set(facts))
                changed_model_inputs = [key for (key, value), (_, prev) in zip(inputs, old_inputs) if value != prev]
                self.changed_inputs.update(changed_model_inputs)
                if changed_model_inputs:
                    self.changed_kinds.add('inputs')
                if facts != old_facts or row_ids != old_ids or signals != old_signals:
                    self.changed_kinds.add('evidence')
                for sign, ids in (('+', set(row_ids)-set(old_ids)), ('−', set(old_ids)-set(row_ids))):
                    for i in ids:
                        row = self.rows.get(i)
                        if row:
                            label = row.text or ' · '.join(fact_key(row.fact))
                            self.changed_inputs.add(f'{sign} {label} · {row.source} · R{row.round or "?"}')
                self.changed_inputs.update(f'+ {value}' for value in set(signals)-set(old_signals))
                self.changed_inputs.update(f'− {value}' for value in set(old_signals)-set(signals))
            self.last_forecast = current
            self.facts_in_use = row_ids
            self.signals_in_use = signals
            self.version += 1
        if mean is None:
            return
        previous = self.last_mean
        before = self.last_diagnostics or {}
        if previous is not None and mean != previous:
            if 'evidence' in self.changed_kinds:
                cause = 'evidence'
            elif 'inputs' in self.changed_kinds:
                cause = 'inputs'
            elif diagnostics.get('method') != before.get('method'):
                cause = 'method'
            else:
                cause = 'sampling'
            entry = dict(at=utc_now(), before=previous, after=mean, cause=cause,
                         method=diagnostics.get('method'), previous_method=before.get('method'),
                         attempts=[before.get('attempts'), diagnostics.get('attempts')],
                         standard_error=[before.get('standard_error'), diagnostics.get('standard_error')],
                         changes=sorted(self.changed_inputs))
            errors = [e for e in entry['standard_error'] if e is not None]
            if cause == 'sampling' and len(errors) == 2 and sum(e*e for e in errors) > 0:
                # Batches are nested, so this overstates independence; it is a
                # scale for the move, not a significance test.
                entry['z'] = round((mean-previous)/sum(e*e for e in errors)**.5, 2)
            if len(self.ev_trace) < TRACE_LIMIT:
                self.ev_trace.append(entry)
            if abs(mean-previous) >= max(10_000, abs(previous)*.10):
                self.ev_changes.append(entry)
                self.version += 1
        if previous is None or mean != previous:
            self.changed_inputs.clear()
            self.changed_kinds.clear()
        self.last_mean = mean
        self.last_diagnostics = diagnostics
