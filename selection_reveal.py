"""Associate a single awarded maximum-selection clue with a visible board change."""

from clue_rules import personal_exhausted, rule
from peak_reveal import cells, outline_rect


REVEAL_IDS = frozenset((14001, 14002, *range(15001, 15009), *range(16001, 16009)))
MARK_FIELDS = ('x', 'y', 'w', 'h', 'q', 'cat', 'id', 'illustrated', 'dashed',
               'confirmed_dashed', 'confirmed_ungraded')


def snapshot(marks):
    return tuple(sorted(({key: mark.get(key) for key in MARK_FIELDS} for mark in marks),
                        key=lambda mark: (mark['x'], mark['y'])))


def revealed_field(mark, field):
    if field=='shape':
        rect=outline_rect(mark)
        return rect[2:] if rect else None
    if field=='id':
        return mark.get('id') or bool(mark.get('illustrated')) or None
    return mark.get(field) or None


def changed_targets(before, after, fields):
    """A candidate explains every change and visibly gains the award's fields."""
    if before==after:
        return []
    candidates=[]
    for mark in after:
        footprint=cells(mark)
        old=[candidate for candidate in before if cells(candidate)&footprint]
        if any(not cells(candidate)<=footprint for candidate in old):
            continue
        if not all(revealed_field(mark,field) for field in fields):
            continue
        if old and all(any(revealed_field(candidate,field) for candidate in old) for field in fields):
            continue
        # Changes outside this item can come from a concurrent skill or clue.
        def outside(board):
            return [candidate for candidate in board if not cells(candidate)&footprint]
        if outside(before)!=outside(after):
            continue
        if sum(bool(cells(candidate)&footprint) for candidate in after)!=1:
            continue
        # A previously observed value changing is a recognition conflict.
        if any(previous and current and previous!=current and previous is not True
               for candidate in old for field in ('q','cat','id')
               if (previous:=revealed_field(candidate,field))
               and (current:=revealed_field(mark,field))):
            continue
        candidates.append(mark)
    return candidates


class SelectionReveal:
    def __init__(self,text_by_id):
        self.cards={cid:rule(text_by_id[cid]) for cid in REVEAL_IDS}
        self.ids={text_by_id[cid].strip(' 。.！'):cid for cid in REVEAL_IDS}
        self.phase=None
        self.baseline=None
        self.public_baseline=None
        self.purchase_signature=None
        self.purchase_time=None
        self.pending=None
        self.seen=set()
        self.events=[]

    def observe(self,frame,turn,marks,complete,role):
        stage=frame['stage']
        phase=(turn,stage)
        now=frame.get('captured')
        if now is None:
            return
        if self.pending and (phase!=self.phase or now-self.pending['at']>4):
            self.finish()
        if phase!=self.phase:
            self.baseline=None
            self.phase=phase
        offers=frame.get('offers',())
        receipts={offer['slot']:offer.get('id') for offer in offers
                  if (stage=='线索购买' and offer.get('obtained') or
                      stage=='线索拍卖' and offer.get('won') and offer.get('who')==1)}
        if self.public_baseline and (self.public_baseline[0]!=turn or stage not in ('线索购买','公共线索')):
            self.public_baseline=None
        board=snapshot(marks) if complete else None
        if stage=='线索购买':
            signature=(turn,tuple(sorted(receipts.items())))
            if signature!=self.purchase_signature:
                self.purchase_signature=signature
                self.purchase_time=now
                self.public_baseline=None
            if board is not None and personal_exhausted(offers) and now-self.purchase_time>=2:
                self.public_baseline=(turn,board)
        elif stage!='公共线索':
            self.purchase_signature=None

        if stage in ('线索购买','线索拍卖'):
            seen={slot for t,s,slot in self.seen if (t,s)==phase}
            new=receipts.keys()-seen
            awards=[(slot,cid) for slot,cid in receipts.items()
                    if slot in new and cid in self.cards]
            # An unread receipt can later gain an ID, but it cannot establish isolation.
            isolation=self.baseline if len(new)==1 and role!='赛维里安' else None
            if self.pending and new:
                self.pending['status']='concurrent_award'
                self.pending=None
            for slot,cid in awards:
                before=isolation[0] if isolation and isolation[2].get(slot)==cid and new==receipts.keys()-isolation[1] else None
                self.start(phase,slot,cid,now,before)
            self.seen.update((*phase,slot) for slot in new if receipts[slot] is not None)
            if board is not None and not new and not self.pending:
                available={offer['slot']:offer.get('id') for offer in offers if offer['slot'] not in receipts}
                self.baseline=(board,receipts.keys(),available)
        elif stage=='公共线索':
            texts=(*frame.get('confirmed_text',()),*frame.get('confirmed_reveals',()))
            ids={self.ids.get(text.strip(' 。.！')) for text in texts}-{None}
            for cid in sorted(ids):
                if (*phase,cid) in self.seen:continue
                before=self.public_baseline[1] if self.public_baseline and len(ids)==1 else None
                self.start(phase,None,cid,now,before)
                self.seen.add((*phase,cid))
            if ids:self.public_baseline=None

        if self.pending and board is not None:
            self.pending['after']=board
        if self.pending and board is not None and board!=self.pending['before']:
            effect=self.cards[self.pending['id']]
            targets=changed_targets(self.pending['before'],board,effect.fields)
            self.pending.update(after=board,status='identified' if len(targets)==1 else 'ambiguous',
                                target=targets[0] if len(targets)==1 else None)
            self.pending=None
            self.baseline=None

    def start(self,phase,slot,cid,now,before):
        if self.pending:
            self.pending['status']='concurrent_award'
            self.pending=None
        event=dict(turn=phase[0],stage=phase[1],slot=slot,id=cid,at=now,
                   selector=self.cards[cid].select,before=before,after=None,target=None,
                   status='pending' if before is not None else 'missing_isolated_baseline')
        self.events.append(event)
        if before is not None:self.pending=event

    def finish(self):
        if self.pending:
            self.pending['status']='unresolved'
            self.pending=None

    def annotate(self,marks,allowed=None):
        selectors={}
        for event in self.events:
            target=event['target']
            if target is None or allowed is not None and not allowed(event):continue
            footprint=cells(target)
            matches=[i for i,mark in enumerate(marks)
                     if ((mark['x'],mark['y'])==(target['x'],target['y'])
                         or cells(mark)==footprint)
                     and (not outline_rect(target) or not outline_rect(mark) or cells(mark)==footprint)]
            if len(matches)==1:selectors.setdefault(matches[0],set()).add(event['selector'])
        return [dict(mark,selected_by=tuple(sorted(selectors[i]))) if i in selectors else mark
                for i,mark in enumerate(marks)]
