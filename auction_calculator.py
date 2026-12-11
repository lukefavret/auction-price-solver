"""Standalone Windows auction calculator, using only the current player's evidence."""
import ctypes
from copy import deepcopy
import os
from dataclasses import dataclass,replace
from functools import lru_cache
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Thread
import time
import tkinter as tk
from tkinter import font

import cv2
import numpy as np
import hud_theme as hud
from capture_archive import CaptureArchive
from session_replay import ReplayRecorder
from gameplay_log import GameplayLog, PLAY_STAGES, build_identity, freeze
from english_ui import english,item_label
from calculator_model import (ROOT, ROLES, TEXT, GRADES, CATEGORIES, FORECAST_TOLERANCE_PCT, state_for, valuation,apply_position_facts,tail_distribution,bounds,with_outlines,with_peak_counts,resolve_outline_grade,category_inventory,
                              offers_for, usable_marks, space_estimate, covered_area, final_quote, forecast_center, bank, sample_key, situation, weighted_quantiles, PriceDistribution,price_distribution,price_samples,peak_evidence,room_red_counts,board_count_limits)
from calculator_rooms import ROOMS
from calculator_model import selection_hypothesis, BoardHit, board_hit_estimate, grid_totals, grid_candidate_weights, packing_footprint, quick_board_value, current_distribution, red_count_bounds, with_red_count, occupied_cell_options, with_occupied_cells
from calculator_live import LiveForecast, BoardSearch, SearchResult, SearchStopped, solve_board, SAMPLER_SEEDS
from calculator_groups import BoardInfeasible
from interval_calibration import FINAL_MARGINS, calibrated_band
from calculator_model import comparable_price_samples, category_value_spans
from clue_rules import rule,prefers_unmarked,names_red_grade
from calculator_replay import Display, TABLE_TITLES, covered_space_text, load_replay, write_replay
from calculator_backdrop import CalculatorBackdrop
from category_evidence import CategoryReveals, grade_reveal, reveal_message
from peak_reveal import FULL_PEAK,PeakReveal,RepeatReveal
from selection_reveal import SelectionReveal
from live_tables import LiveTables, RedCaseTable, amount, span as table_span
from calculator_space import SHAPES, ITEMS, layout, candidate_indices, partial_candidates, miyabi_gaps, miyabi_outlines
from grade_forecast import short_clue
from match import Match
from source import GameSource,find_game,u
from evidence import acquired_badge,clue_card_image
from vision import Vision,grid_rows,number,parse_stat,score,tile_quality,red_art_absent,X0,Y0,DX,DY
from auction_evidence import AuctionEvidence, Catalog, SOURCES, fact_key, interval as clue_interval, owns_offer
from evidence_panel import EvidencePanel
from overlay_layout import ScrollRegion, dimensions


TITLE='Auction Price Calculator'
IN_AUCTION=frozenset(('线索购买','公共线索','线索拍卖','最终拍卖','线索记录','抢拍公示'))
REVIEW_CLUES='打开游戏的「已有线索」，在「记录」页上下滚动。计算器会按读到的线索自动核对并重算。'
PICKER='挽昼 蕾米埃尔 雅 薇薇安 卡芙卡 南宫羽 佩洛伊斯 艾莲 赛维里安 叶瞬光 菲欧妮 妮可'.split()
ITEM_BY_ID={item['id']:item for item in ITEMS}
RED_CLUES={cid for cid,text in TEXT.items() if names_red_grade(text)}


CLUE_CATALOG=Catalog(TEXT,parse_stat)


class CalculatorVision(Vision):
    def __init__(self):
        super().__init__()
        self.own_only=True
        image=cv2.imdecode(np.fromfile(ROOT/'role-picker.png',np.uint8),cv2.IMREAD_COLOR)
        self.icons=[image[r:r+32,c:c+32] for r in (0,32,64) for c in (0,32,64,96)]
        self.last_face=None
        self.last_name=''

    def detail_candidates(self,im):
        template=self.evidence.extra.get('detailTitle')
        chinese_title=template is not None and score(im,template,748,71)>=.85
        if not chinese_title and not self.reads_label(im,(730,65,1018,108),'藏品详情'):return None
        coin=self.evidence.extra['detailCoin']
        pane=im[148:582,751:1183]
        heat=cv2.matchTemplate(pane,coin,cv2.TM_CCOEFF_NORMED)
        peaks=(heat>=.83)&(heat==cv2.dilate(heat,np.ones((13,13),np.uint8)))
        cards=[]
        for py,px in sorted(zip(*np.nonzero(peaks))):
            cx=751+int(px)+coin.shape[1]//2;cy=148+int(py)+coin.shape[0]//2
            left=758 if cx<970 else 973
            price=number(self.reader,im[cy-12:cy+12,cx+10:min(left+202,1184)])
            if price is None:continue
            category,confidence=self.reader.read(im[cy-92:cy-61,left+28:left+139])
            cat=next((c for c in CATEGORIES if c in category), '') if confidence>.78 else ''
            grid=im[cy-86:cy-43,left+145:left+199]
            sizes=cv2.connectedComponentsWithStats(np.uint8(grid.min(axis=2)>180))[2][1:]
            cells=[(x,y) for x,y,w,h,n in sizes if 4<=w<=8 and 4<=h<=8 and n>=15]
            shape=None
            if cells:
                x0,y0=np.min(cells,axis=0)
                active={(round((x-x0)/7.4),round((y-y0)/7.4)) for x,y in cells}
                w=max(x for x,y in active)+1;h=max(y for x,y in active)+1
                if len(active)==w*h and (w,h) in SHAPES:shape=(w,h)
            q=tile_quality(np.median(im[cy-43:cy-37,left+18:left+24],axis=(0,1)))
            candidates=[a for a in ITEMS if a['price']==price and (not cat or a['cat']==cat)
                        and (not shape or (a['w'],a['h'])==shape) and (q not in tuple(GRADES) or a['q']==q)]
            for a in candidates:
                cards.append((item_label(a),a['q'],a['cat'],f"{a['w']}×{a['h']}",f'{price:,}'))
        return list(dict.fromkeys(cards))

    def inspect(self,im,on_clue=None,*,game_window=False,saved_board=False,final_locked=False,review_records=False):
        if final_locked and review_records:
            record=dict(stage='线索记录',turn=0,stats=[],text=[],offers=[],marks=None,rows=None)
            if self.read_records(im,record,read_tiles=False):return record
        frame=super().inspect(im,on_clue,saved_board=saved_board,final_locked=final_locked)
        if saved_board and frame and frame['stage'] in ('最终拍卖','结算'):return frame
        if final_locked and not frame:return None
        cards=self.detail_candidates(im)
        if cards is not None:
            frame=dict(frame or dict(turn=0,text=[],reference=None),stage='藏品详情',detail_cards=cards,stats=[],offers=[],spent=None,wallet=None,final={})
        elif frame and frame.get('rows') and frame.get('marks') and frame['stage'] in ('线索购买','线索拍卖','公共线索','最终拍卖'):
            if (game_window and frame.get('stage')=='线索购买' and frame.get('shop_seconds') is not None
                    and any(o.get('obtained') and TEXT.get(o.get('id'))==FULL_PEAK+'。' for o in frame['offers'])
                    and any(m.get('q')=='S' and (m.get('illustrated') or m.get('id')) for m in frame['marks'])):
                frame['excluded_red_art']=red_art_absent(im,frame['rows'],frame['marks'])
            template=self.evidence.extra.get('unmarkedSlot')
            if template is not None:
                gray=cv2.cvtColor(im,cv2.COLOR_BGR2GRAY)
                unmarked=[]
                for y in range(frame['rows']):
                    for x in range(12):
                        left,top=round(X0+x*DX),round(Y0+y*DY)
                        cell=gray[top:top+42,left:left+42]
                        if cell.max()>28 or not 3<=cell.mean()<=16:continue
                        if cv2.matchTemplate(cell,template,cv2.TM_CCOEFF_NORMED).max()>.86:
                            unmarked.append((x+1,y+1))
                frame['unmarked_cells']=unmarked
        return frame

    def seat_names(self,im):
        b,g,r=cv2.split(im[138:173,51:84].astype(float))
        # Require the red self badge. A window obscuring it must not become a face.
        if ((r>140)&(r>1.6*g)&(r>1.6*b)).sum()<50:return ['']*4
        face=im[146:225,60:140]
        if self.last_face is not None and cv2.absdiff(face,self.last_face).mean()<2:
            return [self.last_name,'','','']
        legacy=self.evidence.players(im,seats=1)[0]
        ratings=np.zeros(len(self.icons))
        for width in range(16,50,2):
            scaled=cv2.resize(face,(width,width),interpolation=cv2.INTER_AREA)
            mid=width//2
            patch=scaled[mid-4:mid+5,mid-7:mid+8]
            for i,icon in enumerate(self.icons):
                ratings[i]=max(ratings[i],cv2.matchTemplate(icon,patch,cv2.TM_CCOEFF_NORMED).max())
        first,second=np.argsort(-ratings)[:2]
        icon_name=PICKER[first] if ratings[first]>=.85 and ratings[first]-ratings[second]>=.07 else ''
        name='' if legacy and icon_name and legacy!=icon_name else legacy or icon_name
        self.last_face=face.copy();self.last_name=name
        return [name,'','','']


@lru_cache(maxsize=96)
def initial_hit(state):
    facts=with_outlines(state.facts,state.space)
    if state.space.covered_count is not None:
        n=state.space.covered_count
        facts=(*facts,('全部/件数',n,n))
    limits=bounds(state.tiles,facts,state.rows,state.space.free_caps)
    if not limits:return None
    if limits[0]==limits[1]:return board_hit_estimate(limits,None)
    pairs=grid_totals(state)
    if pairs is not None:
        if not pairs:return None
        if len(pairs)==1:return board_hit_estimate(limits,state.reference,pairs)
        values,mass=grid_candidate_weights(state,pairs)
        dist=current_distribution(values,mass,'盘面格均候选')
        return BoardHit(dist.mean,(int(values[0]),int(values[-1])),dist.reliability_pct,dist.reliability_source)
    if state.entry not in ROOMS:return None
    point=quick_board_value(state)
    if point is None:return None
    return board_hit_estimate(limits,state.reference,mean=point)


def value_warning(state,clued):
    raise_estimate=[]
    uncertain=[]
    for category,width in category_value_spans(state):
        if width<=0:continue
        if category in ('音像文件','收藏纪念') and category not in clued:
            raise_estimate.append(category)
        else:uncertain.append(category)
    lines=[]
    if raise_estimate:
        lines.append('、'.join(raise_estimate)+'信息不足，估值可能偏低，可适当上调。')
    if uncertain:lines.append('、'.join(uncertain)+'信息不足，本场估值可能不准。')
    return '\n'.join(lines)


def ranked_bands(distribution):
    if distribution is None:return ()
    bins=sorted(distribution.bins,key=lambda b:(-b[2],b[0]))
    tenths=np.array([p*10 for _,_,p in bins])
    rounded=np.floor(tenths).astype(int)
    rounded[np.argsort(-(tenths-rounded),kind='stable')[:1000-int(rounded.sum())]]+=1
    rows=[]
    for (lo,hi,pct),units in zip(bins,rounded):
        label=f'{lo:,} 币' if lo==hi else f'{lo//10000}～{hi//10000} 万'
        probability='<0.1%' if pct>0 and units==0 else f'{units/10:g}%'
        if distribution.effective_samples is not None and lo!=hi:
            tail=min(pct,100-pct)
            if tail<5 and tail*distribution.effective_samples/100<3:
                probability='样本集中' if pct>50 else '样本不足'
        rows.append((label,probability))
    return tuple(rows)


def settled_band(distribution,total):
    if distribution is None:return '未记录拍前概率分布'
    if distribution.reliability_source=='线索已确定':
        return '实价与拍前确定值一致' if distribution.mean==total else '实际总值超出拍前确定值'
    ordered=sorted(distribution.bins,key=lambda b:(-b[2],b[0]))
    for (lo,hi,p),(label,pct) in zip(ordered,ranked_bands(distribution)):
        if lo<=total<hi or total==lo==hi:
            if pct=='样本不足':return f'实价落点 {label} · 拍前该档样本不足'
            if not p:return f'实价落点 {label} · 拍前该档为 0%'
            rank=1+sum(prob>p for _,_,prob in ordered)
            return f'实价命中 {label} · 拍前概率 {pct}（第 {rank} 位）'
    lo,hi,_=ordered[0]
    if hi==lo:return '实际总值超出拍前确定值'
    width=hi-lo
    start=(total//width)*width
    return f'实价落点 {start//10000}～{(start+width)//10000} 万 · 超出拍前分布范围'


def span(interval):
    if interval is None:return '—'
    lo,hi=interval
    if hi is None:return f'至少 {lo:,}'
    return f'{lo:,}' if lo==hi else f'{lo:,} ～ {hi:,}'


def fits_board(mark,rows):
    x,y=mark['x'],mark['y']
    return x>=1 and y>=1 and x+(mark.get('w') or 1)<=13 and y+(mark.get('h') or 1)<=rows+1


def tile_cells(m):
    return {(m['x']+dx,m['y']+dy) for dx in range(m.get('w') or 1) for dy in range(m.get('h') or 1)}


def visible_row_end(marks):
    # A tall or wide item counts through its bottom-right cell.
    return max(((m['y']+(m.get('h') or 1)-1,m['x']+(m.get('w') or 1)-1)
                for m in marks or ()),default=(0,0))


@dataclass(frozen=True)
class BoardRead:
    rows: int|None
    marks: tuple
    dark_tail: int
    dark_cells: frozenset

    def richness(self):
        # Count independent observations, including the position of a partial
        # tile. An identified catalog item supplies shape, grade and category.
        fields=area=ids=0
        for mark in self.marks:
            identified=bool(mark.get('id'))
            outline=bool(mark.get('w') and mark.get('h') and not mark.get('dashed'))
            fields+=1+identified+(identified or outline)+bool(identified or mark.get('q'))+bool(identified or mark.get('cat'))
            if outline:area+=mark['w']*mark['h']
            ids+=identified
        return fields,ids,area,self.dark_tail,len(self.dark_cells)


@dataclass(frozen=True)
class ForecastInput:
    frame: dict
    clue_reads: list
    chosen: BoardRead
    observed: BoardRead
    fresh: list
    marks: list | None
    raw_marks: list | None
    previous: list | None
    rejected: int
    stable_dark: frozenset
    bottom_history: tuple
    market_key: tuple
    last_menu: tuple
    role: str
    room_signal: int | None
    reference: tuple | None
    settings_only: bool


def highest_grade_conflict(facts, marks):
    """Return the clue ceiling and the highest independently observed grade."""
    cap=min((int(float(f.get('upper',f['value']))) for f in facts
             if f['scope']=='全部' and f['kind']=='最高品质'),default=len(GRADES)-1)
    highest=max((GRADES.index(m['q']) for m in marks if m.get('q') in tuple(GRADES)),default=-1)
    if 0<=cap<highest:
        return GRADES[cap],GRADES[highest]
    return None


def reconcile_records(receipts,all_facts,marks,rows,reference,entry,turn,evaluate):
    """Keep verified receipts, then restore compatible board evidence in batches."""
    facts=list(receipts)
    tiles=[]
    def check(fs,ms):
        state=state_for(fs,ms,rows,reference,entry,turn=turn)
        if ms and rows and not state.space:return None
        result=evaluate(state)
        return (state,result) if result[0]!='已读线索冲突' else None

    # Try the complete geometry first. Most corrections only replace an old
    # inferred count, so all independent tiles and clues can still contribute.
    extra=[f for f in all_facts if f not in receipts]
    for fs in (all_facts,facts):
        valid=check(fs,marks)
        if valid:
            tiles=list(marks)
            if fs is all_facts:return tiles,all_facts,*valid
            break
    else:
        valid=check(facts,[])
        if not valid:return None

    end=time.monotonic()+1.5
    def restore(batch,is_tile):
        nonlocal valid
        if not batch or time.monotonic()>=end:return
        attempt=check(facts,tiles+batch) if is_tile else check(facts+batch,tiles)
        if attempt:
            (tiles if is_tile else facts).extend(batch)
            valid=attempt
        elif len(batch)>1:
            half=len(batch)//2
            restore(batch[:half],is_tile)
            restore(batch[half:],is_tile)
        elif is_tile:
            m=batch[0]
            if m.get('q') or m.get('cat') or m.get('id'):
                outline={k:m[k] for k in ('x','y','w','h','dashed') if k in m}
                outline.update(q='',cat='',id=0)
                restore([outline],True)
    if not tiles:
        restore(sorted(marks,key=lambda m:(bool(m.get('id')),bool(m.get('w') and m.get('h'))),reverse=True),True)
    restore(extra,False)
    return tiles,facts,*valid


class BottomDarkHistory:
    def __init__(self):
        self.rows=None
        self.rounds={}

    def observe(self,board,visible_dark,turn):
        if self.rows!=board.rows:
            self.rows=board.rows
            self.rounds.clear()
        if not self.rows:return ()
        edges=[0]*self.rows
        for m in board.marks:
            for x,y in tile_cells(m):
                if 1<=y<=self.rows:edges[y-1]=max(edges[y-1],x)
        # Inside a left-packed row, darkness to the left of a sighting
        # cannot mean empty. Only remember the uncertain lower-right suffix.
        boundary=max(1,self.rows-board.dark_tail)
        for x,y in tuple(self.rounds):
            if y<boundary or x<=edges[y-1]:del self.rounds[x,y]
        if turn:
            for x,y in visible_dark:
                if boundary<=y<=self.rows and edges[y-1]<x<=12:
                    self.rounds.setdefault((x,y),set()).add(turn)
        return tuple(sorted((12*(y-1)+x-1,len(turns)-1) for (x,y),turns in self.rounds.items() if len(turns)>1))


class RevealCoverage:
    """Track awarded unrestricted draws and verified returns to known objects."""
    def __init__(self):
        self.awards={}
        self.seen_awards=set()
        self.previous=None
        self.pending=None
        self.covered_count=None

    def observe(self,frame,turn,marks,complete):
        phase=(turn,frame['stage'])
        got={}
        for o in frame.get('offers',()):
            if phase[1]=='线索购买' and o.get('obtained') or phase[1]=='线索拍卖' and o.get('won') and o.get('who')==1:
                got[(*phase,o['slot'])]=o.get('id')
        if phase[1]=='公共线索':
            for msg in frame.get('confirmed_text',()):
                cid=next((k for k,t in TEXT.items() if t.rstrip('。')==msg.rstrip('。')),None)
                if cid:got[(*phase,0)]=cid
        new=[]
        for when,source,slot,row_id,cid in frame.get('manual_awards',()):
            stage=next((stage for stage,label in SOURCES.items() if label==source),None)
            if stage not in ('线索购买','线索拍卖'):
                continue
            effect=rule(TEXT[cid])
            if prefers_unmarked(effect) and not effect.select and effect.scope=='全部' and not effect.categories:
                key=(when,stage,slot if slot is not None else -row_id)
                self.awards[key]=effect.take
        for key,cid in got.items():
            if key in self.seen_awards or cid not in TEXT:continue
            self.seen_awards.add(key)
            r=rule(TEXT[cid])
            unrestricted=phase[1]!='公共线索' and prefers_unmarked(r) and not r.select and r.scope=='全部' and not r.categories
            new.append((r,unrestricted))
            if unrestricted:self.awards[key]=r.take
        if self.pending and self.pending[0]!=phase:self.pending=None
        if new:
            old=self.previous
            # The before image must precede this award in the same turn.
            eligible=len(new)==1 and new[0][1]
            adjacent=old and old[0]==phase
            self.pending=(phase,old[1],new[0][0]) if eligible and adjacent else None
        if marks is None or not complete:return
        if self.covered_count is not None and len(marks)>self.covered_count:self.covered_count=None
        if self.pending:
            _,before,award=self.pending
            changes=[]
            fields={'shape':'w','id':'id','q':'q','cat':'cat'}
            represented=set()
            for m in marks:
                matches=[i for i,b in enumerate(before) if tile_cells(m)&tile_cells(b)]
                if not matches:
                    if not any(m.get(fields[f]) for f in award.fields):self.pending=None;break
                    changes.append(False)
                elif len(matches)==1:
                    i=matches[0]
                    if i in represented:self.pending=None;break
                    represented.add(i)
                    b=before[i]
                    if any(m.get(fields[f]) and not b.get(fields[f]) for f in award.fields):
                        changes.append(True)
                else:self.pending=None;break
            if self.pending and len(changes)>=award.take:
                if len(changes)==award.take and any(changes) and len(represented)==len(before):self.covered_count=len(marks)
                self.pending=None
        self.previous=(phase,[dict(m) for m in marks])


def remember_tiles(previous,visible,partial=False):
    merged=[(m,tile_cells(m)) for m in visible]
    if partial:
        # A clipped fragment cannot split a previously confirmed rectangle.
        known=[tile_cells(m) for m in previous if m.get('w') and m.get('h')]
        merged=[(m,area) for m,area in merged if not any(
            area & old and area!=old and (m.get('w') or not area<=old) for old in known)]
    for old in previous:
        area=tile_cells(old)
        matches=[i for i,(_,other) in enumerate(merged) if area & other]
        if not matches:
            merged.append((old,area))
        elif len(matches)==1:
            i=matches[0];new,other=merged[i]
            compatible=all(not old.get(k) or not new.get(k) or old[k]==new[k] for k in ('q','cat','id'))
            fits=area==other or not old.get('w') and area<=other or not new.get('w') and other<=area
            if fits and compatible:
                tile=dict(old if old.get('w') and not new.get('w') else new)
                for key in ('q','cat','id'):tile[key]=new.get(key) or old.get(key)
                merged[i]=tile,tile_cells(tile)
    return [m for m,_ in merged]


def stable_tiles(previous,current):
    if not previous or not current:return []
    def key(m):
        return tuple(m.get(k) for k in ('x','y','w','h','q','cat','id','dashed'))
    seen={key(m) for m in previous}
    return [m for m in current if key(m) in seen]


def valuable_items(marks,visible=None):
    marks=[resolve_outline_grade(m) for m in marks]
    if visible is not None:visible=[resolve_outline_grade(m) for m in visible]
    rows=[];summary=[]
    for grade,label in (('Z','红'),('S','金')):
        named=[]
        group=sorted((m for m in marks if m.get('q')==grade),key=lambda m:(m['y'],m['x']))
        for m in group:
            where=f"{m['y']}行{m['x']}列"
            area=tile_cells(m)
            current=visible is None or any(v.get('q')==grade and tile_cells(v)&area for v in visible)
            item=ITEM_BY_ID.get(m.get('id'));source='图像识别'
            if item is None and not m.get('dashed') and m.get('w') and m.get('h'):
                pool=candidate_indices(m['w'],m['h'],grade,m.get('cat') or '',0)
                if len(pool)==1:item=ITEMS[pool[0]];source='图鉴唯一'
            if item and item['q']==grade:
                value=f"{item['price']:,}"
                name=item_label(item)
                named.append(f"{name}　{value}（{where}）")
                rows.append((label,name,where,value,source if current else '此前'+source))
            elif m.get('catalog_grade'):
                title=f"{m['cat']} {m['w']}×{m['h']}"
                prices=[ITEMS[i]['price'] for i in pool]
                named.append(f"{title}（{where}，图鉴判定）")
                rows.append((label,title,where,table_span(min(prices),max(prices)),'轮廓和品类确定品质'))
        if not named:continue
        line=f"{label} · "+'、'.join(named[:2])
        if len(named)>2:line+=f" 等 {len(named)} 件"
        summary.append((grade,line))
    return tuple(summary),rows


@lru_cache(maxsize=40)
def group_tables(state,revealed=(),read_counts=()):
    tiles,facts,floors,rows_count,_,space,_,entry=state
    read_counts=dict(read_counts)
    known={k:(lo,hi) for k,lo,hi in facts}
    has_red=known.get('全部/最高品质')==(GRADES.index('Z'),)*2
    seen=dict(floors)
    ix,weights,*_=situation(state)
    key_for_bank=sample_key(state)
    model=bank(key_for_bank)
    closed,_=category_inventory(tiles,facts,key_for_bank)
    board_limits=board_count_limits(state)
    data={}
    for title,scopes in [('品质',reversed(GRADES)),('品类',CATEGORIES),
                         ('占格',[f'{a}格' for a in sorted({w*h for w,h in SHAPES})])]:
        rows=[]
        for scope in scopes:
            key=scope+'/件数';count=known.get(key);minimum=seen.get(key,0)
            limits=board_limits.get(scope)
            if limits and count and count[0]!=count[1]:
                lo,hi=max(limits[0],count[0]),min(limits[1],count[1])
                if lo<=hi:count=(lo,hi)
            elif limits and not count and limits[0]==limits[1]:count=limits
            if scope=='Z' and has_red and count and count[1]>=1:count=max(1,count[0]),count[1]
            total=known.get(scope+'/总价');mean=known.get(scope+'/单件均价')
            if count:
                count_text=table_span(*count)
                if count[0]==count[1] and count[0]>0:
                    if total and not mean:mean=tuple(v/count[0] for v in total)
                    if mean and not total:
                        lower=int(np.ceil((mean[0]-.005)*count[0]/50)*50)
                        upper=int(np.floor((mean[1]+.005)*count[0]/50)*50)
                        if lower<=upper:total=(lower,upper)
                if count[1]==0:total=(0,0)
            elif scope in revealed and not (scope=='Z' and has_red):
                count_text='待点数'
            elif scope=='Z' and entry in ROOMS:
                counts=room_red_counts(state)
                if limits:counts=[v for v in counts if limits[0]<=v<=limits[1]]
                count_text=table_span(counts[0],counts[-1]) if counts else '待核对'
            elif scope=='Z' and has_red:count_text=f'至少 {max(1,minimum)}'
            elif entry or tiles or facts:
                values=weighted_quantiles(model[key][ix],weights,[.1,.9])
                lo,hi=(max(minimum,round(v)) for v in values)
                if limits and (hi<limits[0] or lo>limits[1] or lo<=limits[0]<=limits[1]<=hi):
                    count_text=table_span(*limits)
                else:
                    if limits:lo,hi=max(lo,limits[0]),min(hi,limits[1])
                    count_text='约'+table_span(lo,hi)
            else:count_text='—'
            if read_counts and scope in read_counts and (not count or count[0]!=count[1]):
                count_text=f'已点 {max(minimum,read_counts[scope])}'
            cells=known.get(scope+'/占格')
            if cells is None and count and scope.endswith('格'):
                cells=tuple(v*int(scope[:-1]) for v in count)
            if count and count[1]==0:cells=(0,0)
            if scope in closed and total is None:
                total=bounds(tiles,with_outlines(facts,space),rows_count,space.free_caps if space else (),metric=(scope,))
                if total and total[1] is None:total=None
            seen_cells=seen.get(scope+'/占格',0)
            cell_text=table_span(*cells) if cells else f'≥{seen_cells}' if seen_cells else '—'
            rows.append((scope,f'{minimum} / {count_text}',cell_text,table_span(*mean) if mean else '—',table_span(*total) if total else '—'))
        data[title]=((title,'已见 / 件数','总占格','单件均价','组内总价'),rows)
    return data


def shop_rows(offers,quotes,last_rows=(),*,suppress_paid=False):
    def without_recommendation(row):
        return dict(row,eligible=False,rank='总值已知') if (suppress_paid and (row.get('cost') or 0)>0
                    and (row['eligible'] or hud.clue_priority(row['rank']))) else row
    if not offers:
        if not last_rows:return last_rows
        return [without_recommendation(dict(q,clue_bid_ceiling=None)) for q in last_rows]
    prior={q['slot']:q for q in last_rows}
    missing=prior.keys()-{o['slot'] for o in offers}
    ranked=[dict(q) for q in quotes]
    labels=('首选','次选','第三')
    scored={q['slot'] for q in ranked}
    for o in offers:
        slot=o['slot']
        if slot in scored:continue
        reason=('已购' if o.get('obtained') or o.get('won') and o.get('who')==1 else
                '已成交' if o.get('won') else '领先' if o.get('who')==1 else '')
        ranked.append(dict(slot=slot,cid=o.get('id'),cost=o.get('cost'),gain=None,reason=reason,eligible=False))
    previous=None
    rank_index=0
    for q in ranked:
        sig=(q.get('gross'),not q.get('redundant'),q.get('dominates',0),q['gain'],q.get('novelty',0))
        if q['eligible']:
            rank=('并列'+previous[1] if previous and sig==previous[0] else labels[rank_index])
            rank_index+=1
            if not rank.startswith('并列'):previous=sig,rank
        else:rank=q['reason'] if q['reason'] in ('已购','已成交','领先','余额不足','待识别','价格待识别','总值已知') else ''
        old=prior.get(q['slot'])
        if old and old['cid']==q['cid'] and q['cid'] in TEXT:
            if not q['eligible'] and old.get('detail'):q.setdefault('detail',old['detail'])
            former=hud.clue_priority(old['rank'])
            if former and not q['eligible']:
                rank=(rank+' · ' if rank else '')+'原'+former
            elif former and missing:
                rank=former
        q['rank']='总值已知' if q.get('reason')=='总值已知' and not q['eligible'] else rank
        q['name']=short_clue(TEXT[q['cid']]) if q['cid'] in TEXT else '线索待识别'
        if q.get('detail'):q['name']+=' · '+q['detail']
    if missing:
        for q in last_rows:
            if q['slot'] in missing:
                former=hud.clue_priority(q['rank'])
                ranked.append(dict(q,eligible=False,clue_bid_ceiling=None,rank='上次读取'+(' · 原'+former if former else '')))
    if missing or last_rows and not any(q['eligible'] for q in ranked):
        order={q['slot']:i for i,q in enumerate(last_rows)}
        ranked.sort(key=lambda q:order.get(q['slot'],len(order)))
    return [without_recommendation(q) for q in ranked]


def clue_ceiling_text(row):
    cap=row.get('clue_bid_ceiling')
    if cap is None:return '—'
    return f'{cap:,}'+(' · 余额限' if row.get('clue_budget_limited') else '')


def clue_value_text(row):
    if row.get('clue_bid_ceiling') is None or row.get('clue_information_value') is None:return '—'
    return f"{row['clue_information_value']:,} ±{row.get('clue_value_error') or 0:,}"


def shop_cards(rows,*,clue_auction=False):
    cards=[]
    for q in rows:
        price='免费' if q['cost']==0 else amount(q['cost'])
        if clue_auction:
            price=f"下一价 {price}\n线索估算上限 {clue_ceiling_text(q)}"
        cards.append((f"{q['slot']} 号　{q['name']}",price,q['rank']))
    return tuple(cards)


def detail_tables(state,quotes,revealed=(),read_counts=(),*,clue_auction=False):
    data=group_tables(state,revealed,read_counts).copy()
    headings=('号','线索','下一价','线索估算上限','信息价值','推荐') if clue_auction else ('号','线索','价格','推荐')
    rows=[]
    for q in quotes:
        base=(q['slot'],q['name'],amount(q['cost']))
        rows.append((*base,clue_ceiling_text(q),clue_value_text(q),q['rank']) if clue_auction else (*base,q['rank']))
    data['在售']=(headings,rows)
    return data


@dataclass
class OperatorBid:
    submitted: int|None=None
    previous: int|None=None
    costs: int|None=None
    close: int|None=None
    last_high: int|None=None
    step: int|None=None
    state: tuple|None=None
    distribution: PriceDistribution|None=None
    board_hit: BoardHit|None=None
    live_samples: tuple|None=None
    grid_candidates: tuple=()
    red_cases: tuple=()
    won: bool|None=None
    expense: int|None=None

    def observe(self,final,entry,spent):
        if entry in ROOMS and spent is not None:self.costs=entry+spent
        own=next((v for seat,v in zip(final.get('seats',()),final.get('bids',())) if seat==1),None)
        highest=final.get('highest')
        if highest:self.last_high=highest
        if final.get('step'):self.step=final['step']
        if own is not None and own>=0 and (highest is None or own<=highest):
            if own==self.previous or own==final.get('preview'):
                self.submitted=max(self.submitted or 0,own)
        self.previous=own
        if highest and final.get('seconds')==0:self.close=highest

    def compare(self,forecast,total,net):
        bid=self.submitted
        expense=self.expense if self.won else None
        if expense is not None and self.costs is not None and expense>=self.costs:
            bid=expense-self.costs
        outcome='已获拍' if self.won else '已落拍' if self.won is False else ''
        lines=[outcome] if outcome else []
        if bid is not None:lines=[f'我的出价 {bid:,}'+(f' · {outcome}' if outcome else '')]
        if expense is None and bid and self.costs is not None:expense=bid+self.costs
        expected_label=expected_amount=''
        if forecast and expense is not None:
            projected=forecast[1]-expense
            metric='净收益期望' if self.distribution is not None or forecast[0][0]==forecast[0][1] else '净收益暂估'
            expected_label='获拍'+metric if self.won else '按本人出价若获拍 · '+metric
            expected_amount=f'{projected:+,}'
            if self.won is not True and total is not None:lines.append(f'按本人出价若获拍 · 按实价净盈亏 {total-expense:+,}')
        hammer=self.close
        if self.won is False and total is not None and net is not None and self.costs is not None and self.last_high:
            share=net+self.costs
            if share>0 and abs(self.last_high-total-4*share)<=4:
                hammer=self.last_high
            elif share==0 and self.step and self.last_high<=total<self.last_high+self.step-4:
                hammer=self.last_high
            if hammer and abs(max(hammer-total,0)/4-share)>1:hammer=None
        if forecast and self.won is False and hammer and self.costs is not None and (self.state is not None or self.live_samples is not None):
            samples=self.live_samples
            if samples is None and self.state is not None and forecast[0][0]!=forecast[0][1]:samples=price_samples(self.state)
            if samples is None and forecast[0][0]==forecast[0][1]:
                projected=round(max(0,hammer-forecast[1])/4-self.costs)
            elif samples is not None:
                values,weights,_=samples
                projected=round(float(weights@np.maximum(hammer-values,0))/4-self.costs)
            else:projected=None
            if projected is not None:
                if expected_amount:lines.append(f'{expected_label} {expected_amount}')
                expected_label='落拍净收益期望'
                expected_amount=f'{projected:+,}'
                lines.append(f'终拍成交价 {hammer:,}')
        return lines,expected_label,expected_amount


class Calculator:
    def __init__(self,history_path=None,legacy_path=None,*,previous_folder=None):
        self.stop=Event();self.paused=Event()
        self.diagnostic_requests=SimpleQueue()
        self.capture_color_status='Waiting for capture'
        self.evidence_requests=SimpleQueue()
        self.evidence_error=None
        self.capture_archive=CaptureArchive(Path(os.environ['LOCALAPPDATA'])/'Auction Price Calculator'/'diagnostics')
        self.gameplay=None
        mode=os.environ.get('AUCTION_SELECTION_EXPERIMENT')
        self.selection_mode=mode if mode in ('1','shadow') else 'off'
        self.selection_shadow=None
        if os.environ.get('AUCTION_GAMEPLAY_LOG')!='0':
            self.gameplay=GameplayLog(self.capture_archive,build_identity(ROOT))
        self.replay_recorder=ReplayRecorder() if self.gameplay and os.environ.get('AUCTION_REPLAY_LOG')!='0' else None
        self.output=Display('等待拍卖画面')
        self.room_choice=0
        self.live=None
        self.history_path=history_path
        self.last_game=load_replay(history_path)
        self.final_path=history_path.with_name('final-auction.json') if history_path else None
        self.last_final=load_replay(self.final_path)
        if previous_folder:
            if history_path and not history_path.exists():
                self.last_game=load_replay(previous_folder/'上局结算.json')
            if self.final_path and not self.final_path.exists():
                self.last_final=load_replay(previous_folder/'终拍暂存.json')
        if legacy_path and (not self.last_game or not self.last_final):
            old=load_replay(legacy_path)
            if old and old[-1].stage=='结算' and old[-1].amount.replace(',','').isdigit():
                if not self.last_game:self.last_game=old
            elif old and not self.last_final:
                self.last_final=tuple(p for p in old if p.stage=='最终拍卖')
                if self.last_final and old[-1].action.startswith('我的出价'):
                    self.last_final=(*self.last_final[:-1],replace(self.last_final[-1],action=old[-1].action))
        self.replay_error=''
        self.settings_edit=Event()
        self.reset()

    def reset(self,*,preserve_evidence=False):
        self.selection_reveal=SelectionReveal(TEXT)
        self.selection_pair=None
        self.selection_failed_states=set()
        if self.selection_shadow:self.selection_shadow.clear()
        self.manual_red=None
        self.manual_cells=None
        self.settings_edit.clear()
        self.refresh=None
        self.preview_key=self.preview=self.preview_hit=None
        self.last_priced_view=None
        self.best_board=None
        self.final_board=None
        self.final_view=None
        self.final_settings=None
        self.next_phase=None
        self.restart_candidate=None
        self.menu_candidate=None
        self.checking_final_records=False
        self.failed_board_states=set()
        self.retry_records=False
        self.final_controls={}
        self.final_quote_basis=(None,'仅按已证下限',None)
        self.gameplay_context=None
        self.gameplay_quote=None
        self.board_hidden=False
        if self.live:self.live.clear()
        if not preserve_evidence:
            self.evidence=AuctionEvidence(CLUE_CATALOG)
            if getattr(self,'replay_recorder',None):self.replay_recorder.begin(self.replay_settings())
        self.evidence_frames=[]
        self.evidence_context=None
        self.final_record_signature=None
        self.session=Match(evidence=self.evidence)
        self.previous_stage=''
        self.publish_evidence()
        self.own_role=''
        self.last_seen=''
        self.preview_role=''
        self.previous_reference=None
        self.detected_entry=0
        self.room_candidate=0
        self.previous_fee=None
        self.public_wins=set()
        self.personal_turn=None
        self.shop_until=None
        self.personal_limit=None
        self.personal_used=0
        self.personal_bought={}
        self.board_memory=[]
        self.purchase_history={}
        self.shop_menus={}
        self.last_unmarked=set()
        self.confirm_row_end=False
        self.bottom_dark_history=BottomDarkHistory()
        self.dark_tail=0
        self.miyabi_dark=set()
        self.last_board_phase=None
        self.category_reveals=CategoryReveals()
        self.last_record_marks=[]
        self.reveal_coverage=RevealCoverage()
        self.peak_reveal=PeakReveal()
        self.repeat_reveal=RepeatReveal()
        self.red_clue_seen=False
        self.forecast=None
        self.operator=OperatorBid()
        self.receipt_total=None
        self.receipt_net=None
        self.review_role=''
        self.review_entry=0
        self.round_views={}
        self.clue_notice=''
        self.notice_categories=()

    def replay_settings(self):
        return dict(room_choice=self.room_choice,manual_red=self.manual_red,
                    manual_cells=self.manual_cells,selection_mode=self.selection_mode)

    def publish_evidence(self):
        evidence=self.evidence
        self.evidence_view=(evidence.auction,evidence.version,self.previous_stage,
                            tuple(evidence.rows.values()),evidence.visible_offers(),evidence.facts_in_use,
                            evidence.model_facts,evidence.signals_in_use,tuple(evidence.ev_changes))

    def track_evidence_forecast(self,state,mean,provisional,red_signal,*,blocked=False,diagnostics=None):
        evidence=self.evidence
        facts=state.facts
        rows=[]
        used=set()
        for row in evidence.rows.values():
            if not row.fact or row.excluded:
                continue
            key='/'.join(fact_key(row.fact))
            lo,hi=map(float,clue_interval(row.fact))
            if any(k==key and lo<=a<=b<=hi for k,a,b in facts):
                rows.append(row.id)
                used.add(key)
        signals=[]
        tracker=self.category_reveals
        for row in evidence.rows.values():
            if row.fact or row.excluded:
                continue
            revealed=reveal_message(row.text)
            grade=grade_reveal(row.text)
            phase=next((phase for phase,source in SOURCES.items() if source==row.source),None)
            slot=row.slot if row.slot is not None else -row.id if row.manual else 0
            draw=(row.round,phase,slot) in self.reveal_coverage.awards
            if (draw or any(cat in tracker.promised or cat in tracker.clued_categories for cat in revealed) or
                    grade and grade[0] in tracker.grade_fields or
                    row.cid in (14001,14002) and (self.peak_reveal.received or self.peak_reveal.outline.received) or
                    row.cid and any(event['id']==row.cid and event['target'] is not None and
                                    (row.round is None or event['turn']==row.round) for event in self.selection_reveal.events)
                    and any(key.startswith('选中/') for key,_,_ in facts) or red_signal and names_red_grade(row.text)):
                rows.append(row.id)
        rows.extend(evidence.red_rows)
        if red_signal:
            signals.append('Red clue signal')
        if self.reveal_coverage.awards:
            signals.append(f'Awarded random draws {sum(self.reveal_coverage.awards.values())}')
        if state.space and state.space.covered_count is not None:
            signals.append(f'Verified reveal coverage {state.space.covered_count}')
        signals.extend(english(f'{cat} · {", ".join(sorted(fields))}')
                       for cat,fields in sorted({**tracker.promised,**tracker.grade_fields}.items()))
        signals.extend('Provisional · '+english(' · '.join((*fact_key(fact),str(fact['value']),
                        SOURCES.get(self.previous_stage,'OCR'))))+f' · R{self.session.turn or "?"}'
                       for fact in provisional)
        if blocked:
            signals.append('Evidence conflict · estimate unavailable')
        inputs=(('Board observations', (state.tiles,state.floors,state.rows,state.space)),
                ('Game reference range', state.reference), ('Round',state.turn), ('Room',state.entry),
                ('Red count override',self.manual_red), ('Occupied cells override',self.manual_cells))
        evidence.forecast(mean,facts,inputs,rows,signals,diagnostics)
        evidence.model_facts=tuple((key,low,high) for key,low,high in facts if key not in used)
        self.publish_evidence()

    def apply_evidence_requests(self):
        changed=False
        rebuild=False
        while True:
            try:auction,action,row_id,fields=self.evidence_requests.get_nowait()
            except Empty:break
            current=auction==self.evidence.auction
            try:
                if auction!=self.evidence.auction or self.evidence_context is None or self.previous_stage=='结算':
                    raise ValueError('The auction has ended or changed.')
                before=self.evidence.version
                self.evidence.correct(action,row_id,turn=self.session.turn,index=len(self.evidence_frames)-1,**fields)
                changed |= self.evidence.version!=before
                rebuild |= self.evidence.reveal_overrides
                self.evidence_error=None
            except ValueError as error:
                self.evidence_error=str(error)
            if self.replay_recorder and current:
                self.replay_recorder.evidence((auction,action,row_id,fields),self.evidence_error)
        if not changed:
            return
        if rebuild:
            self.category_reveals=CategoryReveals()
            self.reveal_coverage=RevealCoverage()
            self.peak_reveal=PeakReveal()
            self.repeat_reveal=RepeatReveal()
            self.red_clue_seen=False
            self.evidence.red_rows.clear()
            for index,sample in enumerate(self.evidence_frames):
                self.observe_clue_frame(sample,index)
            self.evidence.reveal_overrides=False
        self.session.sync_evidence()
        self.refresh=None
        self.preview_key=self.preview=self.preview_hit=None
        self.last_priced_view=None
        self.retry_records=False
        self.final_settings=None
        self.clue_notice=''
        self.notice_categories=()
        self.publish_evidence()
        self.output=self.forecast_frame(time.monotonic(),self.room_choice or self.detected_entry,self.manual_cells,
                                        observe_bid=False)
        self.record_gameplay_forecast(self.output)

    def close_gameplay_log(self,status):
        self.record_selection_pair()
        if self.gameplay:
            try:
                if self.gameplay.auction is not None and status!='settled':
                    self.selection_reveal.finish()
                    self.gameplay.auction['selection_reveals']=freeze(self.selection_reveal.events)
                if self.gameplay.auction is not None:
                    self.gameplay.auction.update(automatic_clue_observations=self.evidence.observations,
                                                 manual_clue_corrections=self.evidence.corrections,
                                                 evidence_ev_changes=self.evidence.ev_changes,
                                                 evidence_ev_trace=self.evidence.ev_trace)
                self.save_replay_stream()
                self.gameplay.finish(status)
            except OSError as error:print(f'Gameplay log write failed: {error}',flush=True)

    def save_replay_stream(self):
        recorder=self.replay_recorder
        if not recorder or self.gameplay.auction is None or not recorder.events:
            return
        name=f"replays/{self.gameplay.auction['auction_id']}.json.gz"
        try:
            recorder.save(self.gameplay.path.parent/name)
            self.gameplay.auction['replay_file']=name
        except OSError as error:
            print(f'Replay stream write failed: {error}',flush=True)

    def next_game(self):
        self.close_gameplay_log('incomplete')
        self.reset()

    def archive(self,receipt):
        if self.receipt_total is None:return
        if not self.round_views and self.last_game and self.last_game[-1].amount==receipt.amount and (
            len(self.last_game)>1 or self.last_game[-1].price_delta and not receipt.price_delta
        ):return
        pages=(*self.round_views.values(),receipt)
        if pages==self.last_game and not self.replay_error:return
        self.last_game=pages
        self.save_pages(self.history_path,pages)

    def save_pages(self,path,pages):
        if path is not None:
            try:
                write_replay(path,pages)
                self.replay_error=''
            except OSError:
                self.replay_error='回溯仅保存在本次运行，写入磁盘失败'

    def personal_offers(self,turn,offers):
        if self.personal_turn!=turn:
            self.personal_turn=turn
            self.shop_until=None
            self.personal_limit=None
            self.personal_used=0
            self.personal_bought={}
        rows=[dict(o) for o in offers]
        count=next(((o['purchase_limit']-o['remaining_purchases'],o['purchase_limit']) for o in rows
                    if o.get('purchase_limit') and o.get('remaining_purchases') is not None),None)
        if count:
            self.personal_used,self.personal_limit=count
            if self.personal_used==0:self.personal_bought.clear()
        for o in rows:
            slot=o['slot']
            if o.get('buy_enabled') or count and count[0]==0 or (
                o.get('id') and self.personal_bought.get(slot) and o['id']!=self.personal_bought[slot]):
                self.personal_bought.pop(slot,None)
            if o.get('buy_enabled') or count and count[0]==0:o['obtained']=False
            if o.get('obtained'):
                self.personal_bought[slot]=o.get('id') or self.personal_bought.get(slot)
        if count and len(self.personal_bought)>count[0]:
            self.personal_bought={o['slot']:o.get('id') for o in rows if o.get('obtained')}
            if len(self.personal_bought)>count[0]:
                self.personal_bought.clear()
                for o in rows:o['obtained']=False
        for o in rows:
            slot=o['slot']
            if slot in self.personal_bought:
                o.update(obtained=True,id=o.get('id') or self.personal_bought[slot])
        if count is None:
            self.personal_used=len(self.personal_bought) if len(rows)==3 and all(
                o.get('buy_enabled') or o.get('obtained') for o in rows) else max(self.personal_used,len(self.personal_bought))
        if self.personal_limit is not None:
            for o in rows:
                remaining=max(0,self.personal_limit-self.personal_used)
                o.update(remaining_purchases=remaining,purchase_limit=self.personal_limit)
                if not remaining:o['locked']=True
        return rows

    def settlement(self,r):
        if self.previous_stage!='结算':
            snapshot=self.forecast,self.operator,self.own_role,self.room_choice or self.detected_entry
            views=self.round_views
            self.reset(preserve_evidence=True)
            self.round_views=views
            self.forecast,self.operator,self.review_role,self.review_entry=snapshot
            self.previous_stage='结算'
        if r.get('final_ready') and r.get('total') is not None:
            self.receipt_total=r['total']
            if r.get('net') is not None:self.receipt_net=r['net']
            if r.get('own_won') is not None:self.operator.won=r['own_won']
            if r.get('own_expense') is not None:self.operator.expense=r['own_expense']
        total=self.receipt_total
        if total is None:
            if r.get('warehouse_visible'):
                return Display('结算',self.review_role,'正在核对结算金额','—',
                               action='已看到仓储，正在核对盲盒价值、获拍者花费和收益。',entry=self.review_entry)
            return Display('结算',self.review_role,'等待仓储展开','—',
                           action='仓储展开并核对金额后，自动显示最终结果。',entry=self.review_entry)
        comparison=[]
        price_delta=''
        if self.forecast:
            band,center=self.forecast
            text='拍前估值 '+span(band)
            if total is not None:
                low,high=band
                if total<low:text+=f' · 低于下限 {low-total:,}'
                elif high is not None and total>high:text+=f' · 高于上限 {total-high:,}'
                elif high is not None:text+=' · 命中区间'
                else:text+=' · 达到下限'
            comparison.append(text)
            if total is not None:
                price_delta=f'{total-center:+,}'
                comparison.append(f'拍前参考值 {center:,}')
        result,label,expected=self.operator.compare(self.forecast,total,self.receipt_net)
        hit=self.operator.board_hit
        if hit:
            left,right=hit.window
            verdict='命中' if left<=total<=right else '未命中'
            basis='拍前期望' if self.forecast else '拍前参考区间中点'
            if hit.pct is not None:
                comparison.insert(0,f'{basis} {hit.mean:,} · ±{FORECAST_TOLERANCE_PCT}% 区间 {span(hit.window)}'
                                    f' · {hit.source} {hit.pct:.1f}% · 实价{verdict}')
            elif hit.source!='线索已确定':
                comparison.insert(0,'可行总值范围 '+span(hit.support))
        if total is not None:
            if self.operator.grid_candidates:
                actual=next((n for n,v in self.operator.grid_candidates if v==total),None)
                comparison.insert(0,f'命中格均价候选 · 实际占 {actual} 格' if actual else '实价与拍前格均价候选不符')
            if self.operator.distribution or not hit:comparison.insert(0,settled_band(self.operator.distribution,total))
        receipt=Display('结算',self.review_role,'结算藏品总值',
                       f'{total:,}' if total is not None else '—',
                       action='\n'.join(result+comparison),entry=self.review_entry,expectation_label=label,
                       expectation_amount=expected,price_delta=price_delta,actual_net=self.receipt_net,
                       accuracy_pct=100*(1-abs(center-total)/total) if self.forecast and total>0 else None,
                       reliability_pct=hit.pct if hit else None,reliability_source=hit.source if hit else '',
                       reliability_tolerance_pct=FORECAST_TOLERANCE_PCT if hit else None,hit_window=(hit.support if hit.source=='可行总值范围' else hit.window) if hit else None,
                       red_cases=tuple((n,value,kind,total-value if value is not None else None)
                                       for n,value,kind,_ in self.operator.red_cases))
        self.archive(receipt)
        return receipt

    def initial_view(self,state,marks,stats,frame,entry,role,requested,manual_cells=None):
        """Publish a read-only board projection before the optional full search and tables."""
        if not (state.tiles or state.facts or marks):return None,None
        rows=state.rows or frame.get('rows')
        if rows:
            heights=(rows,)
        else:
            # A covered bezel leaves several possible heights. Each must contain
            # every observed outline. Never certify a guessed warehouse height.
            bottom=max((m['y']+(m.get('h') or 1)-1 for m in marks),default=0)
            heights=range(max(3,bottom),13)
        estimates=[]
        for height in heights:
            candidate=state if state.rows==height and state.space else state_for(
                stats,marks,height,state.reference or frame.get('reference'),entry,turn=state.turn)
            if not candidate.space:continue
            if manual_cells is not None:
                candidate=with_occupied_cells(candidate,manual_cells)
                if candidate is None:continue
            if requested is not None:
                branch=with_red_count(candidate,requested)
                if branch is not None:candidate=branch
            hit=initial_hit(candidate)
            if hit is not None:estimates.append(hit)
        if not estimates:return None,None
        if len(estimates)==1:hit=estimates[0]
        else:
            limits=min(v.support[0] for v in estimates),max(v.support[1] for v in estimates)
            hit=board_hit_estimate(limits,None,mean=round(np.mean([v.mean for v in estimates])))
        stage=(f'第 {state.turn} 回合 · ' if state.turn and frame['stage']!='最终拍卖' else '')+frame['stage']
        evidence=f'初估采用 {len(marks)} 件可读藏品及当前线索，完整摆放待核算'
        if hit.source=='可行总值范围':evidence+='\n可行总值范围 '+span(hit.support)
        return Display(stage,role,'本盘快速估值',f'{hit.mean:,}',entry=entry,
                       evidence=evidence,clue_notice=self.clue_notice,
                       reliability_pct=hit.pct,reliability_source=hit.source,hit_window=hit.support if hit.source=='可行总值范围' else hit.window,
                       reliability_tolerance_pct=FORECAST_TOLERANCE_PCT),hit

    def obscured_view(self):
        self.board_hidden=True
        if self.final_board and self.final_view:return replace(self.final_view,action='')
        if self.last_priced_view is None:return Display('等待读取拍卖画面')
        return replace(self.last_priced_view,stage='盘面暂不可读 · 上次估值',cards=(),action='',shop_until=None)

    def show_final(self):
        view=self.final_view
        interval,caption,center=self.final_quote_basis
        quote=None if caption=='已读线索冲突' else final_quote(
            interval,caption,view.entry,self.final_controls,self.session.final_expenses(),self.session.wallet,center,
            samples=self.operator.live_samples)
        self.gameplay_quote=quote
        view=replace(view,stage='最终拍卖',action=quote.text if quote else view.action,shop_until=None,cards=())
        bid=self.operator.submitted
        if interval is None and not self.forecast and bid is None:return view
        archived=replace(view,action=f'我的出价 {bid:,}\n'+view.action) if bid is not None else view
        self.round_views[(self.session.turn,'最终拍卖')]=archived
        if self.last_final!=(archived,) or self.replay_error:
            self.last_final=(archived,)
            self.save_pages(self.final_path,self.last_final)
        return view

    def record_selection_pair(self):
        if self.selection_pair is None or not self.gameplay or self.gameplay.auction is None:
            return
        original,corrected,baseline,hypothesis,observed,alternative=self.selection_pair
        def summarize(job):
            result=job.current()
            dist=result.distribution
            return dict(mean=dist.mean if dist else None,band=result.band,
                        hit_probability_pct=dist.reliability_pct if dist else None,
                        source=dist.reliability_source if dist else None,draws=result.draws,
                        layouts=result.layouts,finished=result.finished,infeasible=result.infeasible,
                        failed=result.failed,default_overruled=result.default_overruled,
                        deadline=job.deadline)
        previous=self.gameplay.auction.get('selection_pair')
        self.gameplay.auction['selection_pair']=dict(
            observation_count=previous['observation_count'] if previous else len(self.gameplay.auction['observations']),
            original_state=baseline,corrected_state=hypothesis,
            original_unconditioned_state=observed,corrected_unconditioned_state=alternative,
            original=summarize(original),corrected=summarize(corrected))

    def record_gameplay_forecast(self,view):
        if not self.gameplay or self.gameplay.auction is None or not self.gameplay_context or self.board_hidden:
            return
        context,distribution,samples=self.gameplay_context
        stage=context['stage']
        if view.stage=='结算' or stage!=self.previous_stage:
            return
        summary=None
        if distribution is not None:
            summary=dict(mean=distribution.mean,bins=distribution.bins,
                         hit_probability_pct=distribution.reliability_pct,source=distribution.reliability_source)
        if samples is not None and len(samples[0]):
            values,weights,_=samples
            probabilities=np.linspace(.01,.99,99)
            weights=weights/weights.sum()
            highest=self.final_controls.get('highest') if stage=='最终拍卖' else None
            summary=dict(summary or {},quantiles=weighted_quantiles(values,weights,probabilities),
                         quantile_probabilities=probabilities,draws=len(values),
                         weighted_draw_ess=1/float(weights@weights),weighted_mean=float(weights@values),
                         expected_positive_premium=float(weights@np.maximum(highest-values,0)) if highest else None)
        final=stage=='最终拍卖'
        quote=self.gameplay_quote if final else None
        interval,basis_caption,center=self.final_quote_basis if final else (None,None,None)
        self.gameplay.forecast(dict(context,display=dict(caption=view.caption,amount=view.amount,
                                       support=view.hit_window,hit_probability_pct=view.reliability_pct,
                                       method=view.reliability_source,action=view.action),
                                    distribution=summary,forecast=self.forecast,
                                    actionable=bool(quote and quote.bid is not None),
                                    final_controls=self.final_controls if final else None,
                                    bid_basis=dict(interval=interval,caption=basis_caption,center=center,
                                                   projected=forecast_center(interval,basis_caption,center) if interval else None,
                                                   uses_weighted_samples=self.operator.live_samples is not None)
                                                   if final else None,
                                    recommendation=vars(quote) if quote else None,
                                    tracked_own_bid=self.operator.submitted if final else None,
                                    tracked_close=self.operator.close if final else None,
                                    wallet=self.session.wallet,spent=self.session.final_expenses()))

    def save_gameplay_image(self,kind,pixels):
        if pixels is None or kind in self.gameplay.auction['receipt_images']:
            return
        try:
            ok,png=cv2.imencode('.png',pixels)
            if ok:self.gameplay.receipt_image(kind,png.tobytes())
        except (OSError,cv2.error) as error:
            print(f'Gameplay image write failed: {error}',flush=True)

    def feed_capture(self,frame,image):
        if self.replay_recorder:self.replay_recorder.frame(frame,self.replay_settings())
        # Preserve OCR observations before feed normalizes offers, marks or prices.
        if not self.gameplay or not frame:
            return self.feed(frame)
        raw=freeze(frame)
        if raw['stage']=='结算' and self.gameplay.auction is not None and self.previous_stage!='结算':
            self.record_selection_pair()
            self.selection_reveal.finish()
            self.gameplay.auction['selection_reveals']=freeze(self.selection_reveal.events)
        view=self.feed(frame)
        stage=raw['stage']
        if stage!='结算' and (stage not in PLAY_STAGES or self.previous_stage=='结算'):
            return view
        self.gameplay.observe(raw,self.session.turn or None)
        if self.gameplay.auction is not None and image is not None:
            modes=self.gameplay.auction.setdefault('capture_color_modes',[])
            if self.capture_color_status not in modes:
                modes.append(self.capture_color_status)
        if self.gameplay.auction is not None and (stage!='结算' or 'room' not in self.gameplay.auction):
            entry=self.review_entry if stage=='结算' else self.room_choice or self.detected_entry
            self.gameplay.auction['room']=dict(entry=entry or None,
                source=('manual' if self.room_choice else 'detected') if entry else None)
        if stage=='结算' and self.gameplay.auction is not None:
            verified=bool(raw.get('final_ready') and raw.get('total') is not None)
            kind='verified' if verified else 'pending'
            # Keep receipt pixels and the revealed warehouse together at OCR scale.
            self.save_gameplay_image(kind,image[220:650,270:1010] if image is not None else None)
            self.save_gameplay_image('final-bid',self.gameplay.final_bid_pixels)
            if verified:self.close_gameplay_log('settled')
        elif stage in PLAY_STAGES:
            self.gameplay.auction['selection_mode']=self.selection_mode
            self.gameplay.auction['selection_reveals']=freeze(self.selection_reveal.events)
            self.record_selection_pair()
            if stage=='最终拍卖' and image is not None:
                # A late frame may be obscured. Keep the latest readable bid controls.
                if raw.get('final',{}).get('highest') is not None or self.gameplay.final_bid_pixels is None:
                    self.gameplay.final_bid_pixels=image[60:695,600:1188].copy()
                    self.gameplay.auction['final_bid_image_frame_at']=raw.get('captured')
            self.record_gameplay_forecast(view)
        return view

    def feed(self,r):
        started=r.get('_read_started',time.monotonic()) if r else time.monotonic()
        if r is None:
            self.next_phase=self.restart_candidate=None
            if self.final_board and self.final_view:return replace(self.final_view,action='')
            return self.settlement({}) if self.previous_stage=='结算' else self.obscured_view()
        self.board_hidden=False
        stage=r['stage']
        if stage not in ('选场','角色选择'):self.menu_candidate=None
        if stage=='结算':
            view=self.settlement(r)
            self.publish_evidence()
            return view
        if self.previous_stage=='结算':
            if stage not in ('选场','角色选择','线索购买','公共线索','线索拍卖'):
                return self.settlement({})
            self.reset()
        if stage in ('选场','角色选择'):
            if self.previous_stage!=stage:
                # A single misclassified frame must not discard the auction's
                # evidence. Menus seen from inside an auction need a second read.
                if self.previous_stage in IN_AUCTION and self.menu_candidate!=stage:
                    self.menu_candidate=stage
                    return self.last_priced_view or self.output
                self.next_game()
            self.menu_candidate=None
            self.preview_role=r.get('selected','') if stage=='角色选择' else ''
            self.previous_stage=stage
            return Display(stage,self.preview_role)
        checked_record=None
        if self.final_board and self.final_view and stage=='线索记录':
            if not (self.checking_final_records or REVIEW_CLUES in self.final_view.risk_notice):
                return replace(self.final_view,action='')
            self.checking_final_records=True
            facts=[f for f in r.get('verified_stats',()) if f.get('owner') in ('1P','公共')]
            checked_record={key:r[key] for key in ('confirmed_reveals','skill_text','clue_sources',
                            'ocr_clues','prior_reveals','record_outlines','red_clue_visible') if key in r}
            checked_record.update(stats=facts,verified_stats=facts)
            if not self.retry_records and checked_record==self.final_record_signature:
                return self.final_view
            self.final_record_signature=checked_record
            stage='最终拍卖'
            r=dict(stage=stage,final=self.final_controls,_settings_only=True)
        elif stage=='最终拍卖':
            self.checking_final_records=False
        if self.final_board:
            phase=(stage,r.get('turn')) if stage in ('线索购买','公共线索','线索拍卖') and r.get('turn') else None
            if phase and phase==self.next_phase:self.next_game()
            else:
                self.next_phase=phase
                if stage!='最终拍卖' and self.final_view:return replace(self.final_view,action='')
        s=self.session
        fee=r.get('fee')
        if stage in ('线索购买','线索拍卖','公共线索') and not r.get('turn') and fee and fee==self.previous_fee:
            rooms=(self.room_choice or self.detected_entry,) if self.room_choice or self.detected_entry else ROOMS
            turns={t for e in rooms for t in (2,3,4) if fee==e*(5-t)}
            if len(turns)==1:r=dict(r,turn=turns.pop())
        self.previous_fee=fee
        restart=(r.get('turn') and stage in SOURCES and ((s.turn and r['turn']<s.turn) or
            (r['turn']==1 and stage=='线索购买' and (self.previous_stage=='最终拍卖' or
             s.spent is not None and r.get('spent') is not None and r['spent']<s.spent))))
        if restart:
            candidate=(stage,r['turn'])
            if candidate!=self.restart_candidate:
                self.restart_candidate=candidate
                return self.last_priced_view or self.output
            self.next_game();s=self.session;self.preview_role=''
        self.restart_candidate=None
        self.previous_stage=stage
        signal={250000:50000,500000:100000}.get(r.get('final',{}).get('step'))
        if not signal and r.get('turn') in (2,3,4) and r.get('fee'):
            unit=5-r['turn']
            signal=next((e for e in ROOMS if r['fee']==e*unit),None)
        if not signal and stage=='线索购买':
            prices={o['cost'] for o in r.get('offers',[]) if o.get('cost')}
            if len(prices)==1:signal={3000:50000,6000:100000}.get(prices.pop())
        if signal and self.room_candidate==signal:self.detected_entry=signal
        self.room_candidate=signal
        entry=self.room_choice or self.detected_entry
        settings_only=r.get('_settings_only',False)
        manual_cells=self.manual_cells
        reference=r.get('reference')
        stable_reference=reference if reference and reference==self.previous_reference else None
        if not settings_only:self.previous_reference=reference
        if stable_reference and stage=='最终拍卖' and s.observe_reference(stable_reference):
            self.final_settings=None
        if stage=='最终拍卖':
            self.final_controls=r.get('final',{})
            if self.best_board:self.final_board=self.best_board
            if self.final_board:
                r=dict(stage=stage,turn=0,marks=None,rows=self.final_board.rows,reference=None,stats=[],text=[],
                       offers=[],wallet=r.get('wallet'),spent=r.get('spent'),final=self.final_controls)
                if checked_record:r.update(checked_record)
                if not checked_record and not self.retry_records and self.final_view and self.final_settings==(entry,self.manual_red,manual_cells):
                    s.observe_balances(r)
                    self.operator.observe(self.final_controls,entry,s.final_expenses())
                    return self.show_final()
        name=(r.get('roles') or [''])[0]
        if name and name==self.last_seen and name in ROLES:
            if self.own_role and self.own_role!=name:
                self.category_reveals=CategoryReveals()
                self.miyabi_dark.clear()
            self.own_role=name
        self.last_seen=name
        # Only confirmed self/public observations enter the per-game state.
        raw_marks=r.get('marks')
        marks=usable_marks(raw_marks) if raw_marks is not None else None
        height=r.get('rows')
        visible_height=height or s.rows
        if s.rows and height!=s.rows:
            deeper=height and height>s.rows and any(not fits_board(m,s.rows) and fits_board(m,height)
                                                   for m in marks or ())
            if not (deeper and r.get('board_complete')):
                height=visible_height=s.rows
                r=dict(r,board_complete=False)
            elif s.row_read!=height:
                # Confirm a correction of the bezel before accepting deeper tiles.
                visible_height=s.rows
                r=dict(r,board_complete=False)
        elif not s.rows and not marks and not r.get('board_complete'):
            height=None
        if marks and visible_height:marks=[m for m in marks if fits_board(m,visible_height)]
        rejected=len(raw_marks)-len(marks) if marks is not None else 0
        r=dict(r,rows=height,marks=marks)
        if rejected:r['board_complete']=False
        clean=dict(r,manual_roles=[self.own_role,'','',''],reference=stable_reference,early_role='',offers=[],
                   stats=[f for f in r.get('stats',[]) if f.get('owner','1P') in ('1P','公共')])
        if checked_record:
            # A record has no visible acquisition round unless corroborated live.
            clean['stage']='线索记录'
        previous=s.previous
        previous_notice=s.read_notice
        previous_stats=dict(s.stats)
        self.evidence.observe_shop_replacement(r,r.get('turn') or s.turn or None)
        s.ingest(clean,restart=False)
        if s.rows:self.board_memory=[m for m in self.board_memory if fits_board(m,s.rows)]
        fresh=s.marks if marks is not None and marks==previous else stable_tiles(previous,marks)
        phase=(stage,s.turn)
        unmarked={(x,y) for x,y in r.get('unmarked_cells',()) if not s.rows or 1<=y<=s.rows}
        stable_dark=set()
        same_phase=phase==self.last_board_phase or self.last_board_phase==(stage,0)
        live_grid=bool(marks and s.rows and height and 'unmarked_cells' in r and not rejected and not self.final_board)
        row_end=visible_row_end(marks) if live_grid else (0,0)
        self.confirm_row_end=live_grid and (not same_phase or row_end!=visible_row_end(previous))
        if not same_phase:self.dark_tail=0
        if s.rows and same_phase and 'unmarked_cells' in r:
            stable_dark=unmarked & self.last_unmarked
            self.dark_tail=0
            for y in range(s.rows,0,-1):
                if not all((x,y) in stable_dark for x in range(1,13)):break
                self.dark_tail+=1
        if fresh:
            occupied=set().union(*(tile_cells(m) for m in fresh))
            if same_phase:
                blank=(unmarked & self.last_unmarked)-occupied
                if self.own_role=='雅' and (s.turn or 0)>=3:self.miyabi_dark.update(blank)
                # Recheck the end of the current board independently of the richest
                # historical frame. Only uncovered slot pixels can retract an old tile.
                suffix=set()
                if live_grid and not self.confirm_row_end:
                    row,col=row_end
                    suffix={(x,y) for y in range(row,s.rows+1)
                            for x in range(col+1 if y==row else 1,13)}
                    if not suffix<=blank:suffix.clear()
                def outdated(m):
                    cells=tile_cells(m)
                    return bool(cells & suffix or
                                (m.get('q') in ('S','Z') and not m.get('id') and cells<=blank))
                if self.best_board:
                    self.best_board=replace(self.best_board,marks=tuple(m for m in self.best_board.marks if not outdated(m)))
                for m in self.board_memory:
                    if outdated(m):s.confirmed_items.pop((m['x'],m['y']),None)
                self.board_memory=[m for m in self.board_memory if not outdated(m)]
        self.last_unmarked=unmarked
        self.last_board_phase=phase
        if fresh:self.board_memory=remember_tiles(self.board_memory,fresh,partial=r.get('board_complete') is False)
        record_marks=[m for m in usable_marks(r.get('record_marks',[])) if not s.rows or fits_board(m,s.rows)]
        confirmed_icons=stable_tiles(self.last_record_marks,record_marks)
        self.last_record_marks=record_marks
        if confirmed_icons:self.board_memory=remember_tiles(self.board_memory,confirmed_icons)
        observed_board=BoardRead(s.rows,tuple(self.board_memory),self.dark_tail,frozenset(stable_dark))
        if self.best_board and self.best_board.rows!=s.rows:self.best_board=None
        chosen=observed_board
        if self.final_board:chosen=self.final_board
        elif self.best_board:
            if not layout(chosen.marks,s.rows):
                chosen=self.best_board
            elif self.best_board.richness()>chosen.richness():
                merged=remember_tiles(self.best_board.marks,observed_board.marks)
                chosen=replace(self.best_board,marks=tuple(merged)) if layout(merged,s.rows) else self.best_board
        if self.best_board and not self.final_board and s.rows:
            # A clearer sighting in the upper rows and a confirmed dark bottom
            # are independent. A real tile reaching the bottom supersedes it.
            deepest,_=visible_row_end(chosen.marks)
            tail=min(s.rows-deepest,max(self.best_board.dark_tail,observed_board.dark_tail))
            bottom=frozenset((x,y) for y in range(s.rows-tail+1,s.rows+1) for x in range(1,13))
            chosen=replace(chosen,dark_tail=tail,dark_cells=chosen.dark_cells|bottom)
        self.board_memory=list(chosen.marks)
        self.dark_tail,stable_dark=chosen.dark_tail,chosen.dark_cells
        # Only confirmed pixels from this capture can accrue another round.
        actual_dark=observed_board.dark_cells if not self.final_board else ()
        bottom_history=self.bottom_dark_history.observe(chosen,actual_dark,s.turn)
        eligible_stage=stage in ('线索购买','线索拍卖')
        public=stage=='线索拍卖'
        market_key=(s.turn,stage)
        last_menu=self.shop_menus.get(market_key,())
        if eligible_stage and last_menu:
            old_ids={q['slot']:q['cid'] for q in last_menu if q['cid'] in TEXT}
            if any(o.get('id') in TEXT and o['slot'] in old_ids and o['id']!=old_ids[o['slot']]
                   for o in r.get('offers',())):
                last_menu=()
            else:
                r=dict(r,offers=[dict(o,id=o.get('id') or old_ids.get(o['slot'])) for o in r.get('offers',())])
        if stage=='线索购买':
            r=dict(r,offers=self.personal_offers(s.turn,r.get('offers',[])))
            if r.get('shop_seconds') is not None:
                self.shop_until=r.get('captured',time.monotonic())+r['shop_seconds']
        else:self.shop_until=None
        own_public=[o for o in r.get('offers',()) if o.get('who')==1] if public else []
        if any(o.get('won') for o in own_public):self.public_wins.add(s.turn)
        if eligible_stage:
            for offer in r.get('offers',[]):
                key=(s.turn,stage,offer['slot'])
                if stage=='线索购买' and (offer.get('buy_enabled') or offer.get('remaining_purchases') is not None
                                            and offer.get('remaining_purchases')==offer.get('purchase_limit')):
                    self.purchase_history.pop(key,None)
                received=offer.get('obtained') if not public else offer.get('won') and offer.get('who')==1
                if received and offer.get('id') in TEXT:self.purchase_history[key]=offer['id']
        complete=bool(r.get('board_complete') and not rejected and marks is not None and marks==previous)
        # Preserve the same normalized capture and actual board sequence for replay
        # after a manual reveal correction. Raw capture remains in GameplayLog.
        clue_frame=dict(r,stage='线索记录') if checked_record else r
        sample=(deepcopy(clue_frame),self.own_role,s.turn,deepcopy(marks),deepcopy(self.board_memory),complete)
        index=len(self.evidence_frames)
        self.evidence_frames.append(sample)
        self.evidence.observe_cards(clue_frame,s.turn,index)
        s.sync_evidence()
        tracker=self.category_reveals
        previous_awards=len(tracker.awards)
        self.observe_clue_frame(sample,index)
        if len(tracker.awards)>previous_awards:
            source,text,self.notice_categories=tracker.last_award
            self.clue_notice='已读取'+source+'线索　'+text.rstrip('。.')
        elif s.read_notice and s.read_notice!=previous_notice:
            source=SOURCES.get(stage,'')
            for key,stat in s.stats.items():
                if previous_stats.get(key)==stat:continue
                if stat.get('source')=='技能记录':source='角色'
                elif stage=='线索记录':source=stat.get('record_source') or ('公共' if stat.get('owner')=='公共' else '个人')
            content=s.read_notice.split('　',1)[-1]
            same_record=(stage=='线索记录' and s.stats==previous_stats and self.notice_categories and
                         tracker.last_award and tracker.last_award[1] in r.get('skill_text',()))
            if not same_record and (not self.notice_categories or content.rstrip('。.')!=self.clue_notice.split('　',1)[-1]):
                self.clue_notice='已读取'+source+'线索　'+content.rstrip('。.')
                self.notice_categories=()
        if self.gameplay or self.selection_mode=='1':
            self.selection_reveal.observe(r,s.turn,marks,complete,self.own_role)
        self.evidence_context=ForecastInput(
            frame=r,clue_reads=clean['stats'],chosen=chosen,observed=observed_board,
            fresh=fresh,marks=marks,raw_marks=raw_marks,previous=previous,rejected=rejected,
            stable_dark=stable_dark,bottom_history=bottom_history,market_key=market_key,
            last_menu=last_menu,role=name,room_signal=signal,reference=reference,settings_only=settings_only)
        self.publish_evidence()
        return self.forecast_frame(started,entry,manual_cells)

    def observe_clue_frame(self,sample,index):
        raw,role,turn,marks,memory,complete=sample
        frame=self.evidence.filter_frame(raw,turn,index)
        stage=frame['stage']
        acquired=[TEXT[o['id']] for o in frame.get('offers',()) if o.get('id') in TEXT and owns_offer(stage,o)]
        self.category_reveals.observe(dict(frame,awarded_reveals=acquired),role,turn,marks,memory)
        self.reveal_coverage.observe(frame,turn,marks,complete)
        self.peak_reveal.observe(frame,turn,marks,complete,TEXT,role)
        self.repeat_reveal.observe(frame,turn,marks,complete,TEXT)
        for offer in frame.get('offers',()):
            if not owns_offer(stage,offer) and (offer.get('red_clue_visible') or offer.get('id') in RED_CLUES):
                row=self.evidence.offer_row(SOURCES.get(stage),turn or None,offer)
                if row:self.evidence.red_rows.add(row.id)
        self.red_clue_seen |= bool(frame.get('red_clue_visible') or
            any(o.get('red_clue_visible') or o.get('id') in RED_CLUES for o in frame.get('offers',())) or
            any(names_red_grade(t) for key in ('text','confirmed_text','skill_text','confirmed_reveals','manual_reveals')
                for t in frame.get(key,())))

    def forecast_frame(self,started,entry,manual_cells,*,observe_bid=True):
        context=self.evidence_context
        r=context.frame
        stage=r['stage']
        s=self.session
        chosen,observed_board=context.chosen,context.observed
        marks,stable_dark=context.marks,context.stable_dark
        bottom_history=context.bottom_history
        eligible_stage=stage in ('线索购买','线索拍卖')
        public=stage=='线索拍卖'
        tracker=self.category_reveals
        coverage=self.reveal_coverage
        direct_stats=list(s.stats.values())
        clued_categories=set(tracker.promised)|tracker.clued_categories|{f['scope'] for f in direct_stats}
        red_signal=self.red_clue_seen or any(f['scope']=='Z' and float(f['value'])>0 or
            f['scope']=='全部' and f['kind']=='最高品质' and float(f['value'])==GRADES.index('Z') for f in direct_stats)
        grade=self.peak_reveal.grade
        peak_ranks={GRADES.index(grade)} if grade else self.peak_reveal.outline.ranks
        if len(peak_ranks)<len(GRADES) and not any(f['scope']=='全部' and f['kind']=='最高品质' for f in direct_stats):
            highest=max((GRADES.index(q) for m in self.board_memory if (q:=resolve_outline_grade(m).get('q'))),default=0)
            possible=[rank for rank in peak_ranks if rank>=highest]
            if possible:
                fact=dict(scope='全部',kind='最高品质',value=str(min(possible)))
                if min(possible)!=max(possible):fact['upper']=str(max(possible))
                direct_stats.append(fact)
        # Z is the highest grade. Conditioning on that rank requires a real
        # red item in both the catalog solver and every simulated warehouse.
        if red_signal:
            red_rank=GRADES.index('Z')
            peak=[f for f in direct_stats if f['scope']=='全部' and f['kind']=='最高品质']
            excludes_red=any(float(f.get('upper',f['value']))<red_rank for f in peak) or any(
                f['scope']=='Z' and f['kind'] in ('件数','占格','总价') and float(f.get('upper',f['value']))==0
                for f in direct_stats)
            if not excludes_red and not any(float(f['value'])==red_rank for f in peak):
                direct_stats.append(dict(scope='全部',kind='最高品质',value=str(red_rank)))
        direct_stats=with_peak_counts(direct_stats)
        # A numeric receipt or a newly observed item takes precedence over a
        # count inferred from a repeat. Check the largest-size claims together.
        counts=self.repeat_reveal.counts
        for scopes in (('Z',),('全部',),tuple(k for k in counts if k.endswith('格'))):
            extra=[dict(scope=k,kind='件数',value=counts[k]) for k in scopes if k in counts]
            if not extra:continue
            check=state_for(direct_stats+extra,self.board_memory,s.rows,entry=entry)
            if bounds(check[0],with_outlines(check[1],check[5]),s.rows,check[5].free_caps if check[5] else (),check_only=True):
                direct_stats.extend(extra)
            else:
                for k in scopes:counts.pop(k,None)
        active_marks,inferred_stats,category_rows=tracker.infer(self.board_memory,direct_stats)
        gap_notes=[]
        if self.own_role=='雅' and (s.turn or 0)>=3:
            active_marks=miyabi_outlines(active_marks)
            excluded={f['scope'] for f in inferred_stats if f['kind']=='件数' and f['scope'] in ('S','Z')
                      and float(f.get('upper',f['value']))==sum(m.get('q')==f['scope'] for m in active_marks)}
            gap_facts,gap_notes=miyabi_gaps(active_marks,s.rows,self.miyabi_dark,[g for g in ('S','Z') if g not in excluded],
                                            inferred_stats,coverage.covered_count)
            inferred_stats=[*inferred_stats,*gap_facts]
        forecast_turn=s.turn or (2 if stage=='最终拍卖' else 0)
        def board_state(stats,marks):
            return state_for(stats,marks,s.rows,s.ref,entry,self.dark_tail,forecast_turn,self.own_role,stable_dark,
                             sum(coverage.awards.values()),coverage.covered_count,bottom_history)
        state=board_state(inferred_stats,active_marks)
        grade_conflict=highest_grade_conflict(direct_stats,(*self.board_memory,*context.fresh))
        selected=self.manual_red
        # A settled warehouse can contain red items before any red clue is read.
        # Only an explicit override or the existing evidence constrains the count.
        requested=selected
        # First sightings are usable for a provisional number only. The normal
        # two-frame check still owns board memory, exact counts and settlement.
        preview_marks=active_marks or marks or []
        preview_stats=inferred_stats
        # A new, readable price receipt also constrains the first estimate.
        # Its value enters permanent memory only on the usual confirmation.
        scopes={(f['scope'],f['kind']) for f in inferred_stats}
        new_stats=[f for f in self.evidence.provisional(context.clue_reads,stage,s.turn or None) if fact_key(f) not in scopes]
        if new_stats:preview_stats=[*inferred_stats,*new_stats]
        preview_state=state
        if new_stats or (not active_marks and marks):
            preview_state=state_for(preview_stats,preview_marks,s.rows or r.get('rows'),
                                    s.ref or context.reference,entry or context.room_signal or 0,turn=forecast_turn)
        preview_key=(preview_state,requested,manual_cells,tuple((m['x'],m['y']) for m in preview_marks),
                     r.get('rows') if not preview_state.rows else None,stage)
        if preview_key!=self.preview_key:
            self.preview_key=preview_key
            self.preview,self.preview_hit=self.initial_view(preview_state,preview_marks,preview_stats,r,
                                                           entry or context.room_signal or 0,self.own_role or context.role,requested,manual_cells)
            if self.preview and not grade_conflict:
                self.output=self.last_priced_view=self.preview
        preview,preview_hit=(None,None) if grade_conflict else (self.preview,self.preview_hit)
        if not (preview or state.tiles or state.facts) and self.last_priced_view and not marks:
            view=self.obscured_view()
            if eligible_stage and r.get('offers'):
                cards=shop_cards(shop_rows(r['offers'],[]),clue_auction=public)
                view=replace(view,cards=cards,shop_until=self.shop_until,action='等待盘面后推荐线索')
            return view
        self.refresh=None
        if apply_position_facts(state,active_marks,category_rows,direct_stats):
            state=board_state(inferred_stats,active_marks)
        active_marks=[resolve_outline_grade(m) for m in active_marks]
        active_marks,positions=partial_candidates(active_marks,s.rows,self.own_role,s.turn or 0,
                                                  inferred_stats,bank(sample_key(state))['item_weight'])
        if positions:state=board_state(inferred_stats,active_marks)
        if self.own_role=='雅' and (s.turn or 0)>=3 and state[5] and state[5].covered_count is not None:
            area=covered_area(state)
            low_areas={k:int(a) for k,a,b in state[1] if a==b and k in ('C/占格','B/占格','A/占格')}
            if area and area[0]==area[1] and len(low_areas)==3:
                high_area=area[0]-sum(low_areas.values())
                inferred_stats=[*inferred_stats,dict(scope='金红',kind='占格',value=high_area)]
                state=board_state(inferred_stats,active_marks)
        self.retry_records=False
        def evaluate(st):
            if st in self.failed_board_states:return '已读线索冲突',None,None
            return valuation(st,preview=True)
        protected=[row.fact for row in self.evidence.rows.values() if row.fact and
                   (row.locked or row.manual) and not row.excluded]
        receipts=[fact for fact in direct_stats if fact in protected or
                  fact.get('source') in ('线索记录','技能记录')]
        reconciled=False
        caption,interval,limits=('已读线索冲突',None,None) if grade_conflict else evaluate(state)
        if not grade_conflict and caption=='已读线索冲突' and (active_marks or inferred_stats):
            gap_notes=[]
            # An ambiguous tile assignment must not erase a separately
            # completed census. Prefer those counts with the direct board.
            candidates=[chosen]
            if not self.final_board:
                if observed_board!=chosen:candidates.append(observed_board)
                if self.best_board and self.best_board not in candidates:candidates.append(self.best_board)
                if r.get('board_complete') and marks and marks==context.previous and not context.rejected and context.fresh!=self.board_memory:
                    candidates.append(replace(observed_board,marks=tuple(context.fresh)))
            census=[f for f in inferred_stats if f['kind']=='件数' and
                    tracker.counted.get(f['scope'])==float(f['value'])==float(f.get('upper',f['value']))]
            alternatives=[(stats,subset) for stats in ([direct_stats+census,direct_stats] if census else [direct_stats])
                          for subset in candidates]
            for stats,board in alternatives:
                subset=list(board.marks)
                alternative=state_for(stats,subset,s.rows,s.ref,entry,board.dark_tail,forecast_turn,self.own_role,
                                      board.dark_cells,sum(coverage.awards.values()),coverage.covered_count,bottom_history)
                check=evaluate(alternative)
                if check[0]!='已读线索冲突':
                    self.dark_tail,stable_dark=board.dark_tail,board.dark_cells
                    self.board_memory=list(subset)
                    active_marks,state=subset,alternative
                    category_rows=[];positions=[]
                    caption,interval,limits=check
                    break
            else:
                active_marks=self.board_memory
                state=state_for(direct_stats,active_marks,s.rows,s.ref,entry,turn=forecast_turn)
                category_rows=[];positions=[]
                if receipts:
                    corrected=reconcile_records(receipts,direct_stats,active_marks,s.rows,s.ref,entry,forecast_turn,evaluate)
                    if corrected:
                        active_marks,inferred_stats,state,(caption,interval,limits)=corrected
                        reconciled=True
        if not grade_conflict and state.space and not (state.tiles or state.facts) and limits is None:
            limits=bounds((),(),state.rows,state.space.free_caps)
            if not interval:interval=limits
        if not self.final_board and state.space and state.tiles and limits and caption!='已读线索冲突':
            self.best_board=BoardRead(s.rows,tuple(dict(m) for m in self.board_memory),
                                      self.dark_tail,frozenset(stable_dark))
            if stage=='最终拍卖':self.final_board=self.best_board
        cell_counts=occupied_cell_options(state) if caption!='已读线索冲突' else ()
        suggested_cells=None
        if cell_counts:
            floor=sum(packing_footprint(state)[0])
            suggested_cells=next((n for n in cell_counts if n>=floor),cell_counts[-1])
        cells_applied=False
        if manual_cells is not None and manual_cells in cell_counts:
            locked=with_occupied_cells(state,manual_cells)
            checked=evaluate(locked)
            if checked[0]!='已读线索冲突':
                state=locked
                caption,interval,limits=checked
                cells_applied=True
        pairs=grid_totals(state) if interval else None
        hit_limits=limits
        if limits and not pairs and state.space and state.space.covered_count is not None:
            n=state.space.covered_count
            facts=(*with_outlines(state.facts,state.space),('全部/件数',n,n))
            hit_limits=bounds(state.tiles,facts,state.rows,state.space.free_caps) or limits
        red_limits=red_count_bounds(state) if caption!='已读线索冲突' else None
        known_red=red_limits[0] if red_limits and red_limits[0]==red_limits[1] else None
        forecast_state=state
        rejected_choice=False
        if requested is not None and red_limits:
            conditioned=with_red_count(state,requested)
            if conditioned is not None and (not pairs or grid_totals(conditioned)):
                forecast_state=conditioned
            else:rejected_choice=True
        conditional=forecast_state is not state
        observed=state if conditional else None
        cases=()
        case_points={}
        if (selected is None or rejected_choice) and known_red is None and red_limits:
            for n in (0,1,2):
                candidate=with_red_count(state,n)
                if candidate is None or pairs and not grid_totals(candidate):
                    case_points[n]=(None,'线索排除')
                    continue
                cases+=((n,candidate),)
                quick_case=quick_board_value(candidate)
                case_points[n]=(quick_case,'粗估' if quick_case is not None else '待核算')
        prior=None
        job=None
        search=entry in ROOMS and state.space and limits and caption not in ('线索已确定','已读线索冲突')
        solver_state,solver_observed=forecast_state,observed
        hypothesis=forecast_state
        alternative=observed
        selection_rejected=None
        if search and (not pairs or len(pairs)>1) and self.selection_mode in ('1','shadow'):
            annotated=self.selection_reveal.annotate(active_marks,lambda event:not self.evidence.blocked(
                TEXT[event['id']],event['id'],SOURCES[event['stage']],event['turn'],event['slot']))
            hypothesis,selection_rejected=selection_hypothesis(forecast_state,annotated)
            if observed is not None:
                alternative,_=selection_hypothesis(observed,annotated)
            if hypothesis in self.selection_failed_states:
                hypothesis,alternative=forecast_state,observed
                selection_rejected='infeasible_search'
            if self.selection_mode=='1':
                solver_state,solver_observed=hypothesis,alternative
        experimental=solver_state!=forecast_state
        solver_cases=cases
        if experimental:
            solver_cases=tuple((n,selection_hypothesis(case,annotated)[0]) for n,case in cases)
        prior_state=solver_state if experimental else state
        if search and state.turn<2 and not cells_applied and not pairs and selected is None and not cases:
            prior=price_distribution(prior_state,prior_only=True)
        if self.live:
            job=self.live.request(solver_state if search and not prior else None,limits,started,solver_observed,solver_cases)
        if (job and stage=='最终拍卖' and hypothesis!=forecast_state and self.gameplay
                and self.selection_pair is None):
            # One paired final snapshot per auction. Neither search waits for its counterpart.
            if self.selection_shadow is None:self.selection_shadow=LiveForecast(seconds=self.live.seconds)
            other,other_observed,other_cases=((forecast_state,observed,cases) if experimental else
                    (hypothesis,alternative,tuple((n,selection_hypothesis(case,annotated)[0]) for n,case in cases)))
            sibling=self.selection_shadow.request(other,limits,started,other_observed,other_cases)
            original,corrected=(sibling,job) if experimental else (job,sibling)
            self.selection_pair=original,corrected,forecast_state,hypothesis,observed,alternative
        immediate=None
        if search and not prior and not self.live:
            offline=BoardSearch(limits,started+14.,solver_observed,solver_cases)
            try:solve_board(solver_state,offline)
            except SearchStopped:pass
            except BoardInfeasible:offline.result=SearchResult(infeasible=True)
            immediate=replace(offline.result,finished=True)
        ranking_state=state if caption!='已读线索冲突' else state_for([],active_marks,s.rows,s.ref,entry,turn=forecast_turn)
        quotes=offers_for(dict(r,public_used=s.turn in self.public_wins,category_coverage=tracker.promised,
                               clue_conflict=caption=='已读线索冲突',
                               purchase_history=tuple(self.purchase_history.values())),
                          s,ranking_state,limits,marks=active_marks) if eligible_stage else []
        offers=r.get('offers',[])
        suppress_paid=bool(limits and limits[0]==limits[1] and (not public or ROLES.get(s.roles[0])!=6))
        ranked=shop_rows(offers,quotes,context.last_menu,suppress_paid=suppress_paid) if eligible_stage else []
        if eligible_stage and ranked:self.shop_menus[context.market_key]=ranked
        cards=shop_cards(ranked,clue_auction=public)
        evidence=f'已见 {len(active_marks)} 件　·　数值线索 {len(s.stats)} 条'
        if receipts:evidence+=f'　·　已按 {len(receipts)} 条线索记录核对估值'
        if reconciled:evidence+='（已排除不相容的旧识别）'
        if stage=='最终拍卖' and self.final_board:evidence+='　·　终拍沿用本局最完整盘面'
        if limits:evidence+='\n盘面与线索可证下限 '+f'{limits[0]:,}'
        reference_conflict=bool(s.ref and limits and limits[1] is not None and limits[1]<s.ref[0])
        if s.ref:
            evidence+='\n游戏参考 '+span(s.ref)
            if reference_conflict:evidence+=' · 与已知价值冲突，采用线索'
        if s.read_notice:evidence+='\n'+s.read_notice.split('　',1)[-1]
        quick_estimate=quick_board_value(forecast_state) if search and not prior and not pairs and not (immediate and (immediate.distribution or immediate.infeasible)) else None
        if stage=='最终拍卖' and not context.settings_only and observe_bid:self.operator.observe(r.get('final',{}),entry,s.final_expenses())
        def render(result,caption=caption,interval=interval,evidence=evidence,pairs=pairs):
            experimental_failure=bool(experimental and result and result.infeasible)
            if experimental_failure:
                self.selection_failed_states.add(hypothesis)
                result=None
            applied=conditional and not (result and result.default_overruled)
            packing_state=forecast_state if applied else state
            floors,widths=packing_footprint(packing_state)
            if applied and pairs:pairs=grid_totals(forecast_state)
            quick=quick_estimate if applied or not conditional else None
            grouped=bool(result and result.rough_mean is not None and not pairs)
            if grouped:quick=result.rough_mean
            if selected is not None and (rejected_choice or result and result.default_overruled):
                red_info=f'手选 {selected} 红与已知线索冲突，采用盘面结果'
            elif known_red is not None:red_info=f'盘面已确定 {known_red} 红'
            elif selected is not None:red_info=f'按手选 {selected} 红预测'
            else:red_info=''
            case_values=case_points.copy()
            if result:
                for n,value in result.red_means:
                    if n in case_values:case_values[n]=(value,'推演' if value is not None else '线索排除')
            red_cases=tuple((n,value,kind,None) for n,(value,kind) in case_values.items())
            sampled=result.distribution if result else None
            if result and result.infeasible:
                if receipts and not reconciled and state not in self.failed_board_states:
                    self.failed_board_states.add(state)
                    self.retry_records=True
                caption,interval='已读线索冲突',None
            display_caption='藏品总值' if caption=='线索已确定' else '预计藏品总值'
            if caption=='已算组合范围':
                display_caption='本盘可行组合示例' if interval[0]==interval[1] else '本盘已算组合的总值范围'
            if caption=='线索可行范围':display_caption='藏品总值可行边界 · 样本不足'
            if caption=='盘面与线索边界':display_caption='盘面与线索可证范围'
            if caption.startswith('已读格均价'):display_caption=caption
            distribution=sampled or prior
            selection_active=bool(experimental and not experimental_failure and distribution)
            if selection_active:evidence+='\n实验性线索选择模型'
            grid_values=None
            if pairs and len(pairs)>1 and not sampled and caption!='已读线索冲突':
                grid_values,grid_mass=grid_candidate_weights(packing_state,pairs)
                distribution=current_distribution(grid_values,grid_mass,'盘面格均候选')
            if sampled:interval=result.band
            raw_interval=interval
            adjusted=False
            if stage=='最终拍卖' and not pairs and interval and caption!='线索已确定':
                if sampled:
                    interval=calibrated_band('sample',sampled.mean,interval,limits,FINAL_MARGINS)
                elif quick is not None and not distribution:
                    interval=calibrated_band('grouped' if grouped else 'quick',quick,limits,limits,FINAL_MARGINS)
                adjusted=interval!=raw_interval
            if not distribution and not search and interval and (state.turn<2 and not cells_applied or caption=='线索已确定'):
                distribution=price_distribution(state,prior_only=True)
            if not distribution and caption in ('按游戏参考暂估','游戏参考区间'):
                display_caption='游戏参考范围' if interval==tuple(s.ref or ()) else '盘面与游戏参考范围'
            main_amount=span(interval)
            if sampled:
                evidence+=f'\n{result.layouts} 次摆放产生 {result.draws:,} 个符合本盘线索的总价结果'
                if result.mcse is not None and result.layout_ess is not None:
                    evidence+=f'\n抽样标准误 ±{round(result.mcse):,}，有效摆放 {result.layout_ess:.1f}'
                    if result.layout_ess<8:evidence+='\n有效摆放少，输入的小变化也可能明显移动估值'
            elif quick is not None and caption!='已读线索冲突':
                display_caption='本盘快速估值'
                main_amount=f'{quick:,}'
                if grouped:
                    display_caption='Rough estimate'
                    evidence+='\nFeasible groups only. No hit probability.'
                else:
                    evidence+='\n按汇总线索暂估，尚未验证完整摆放'
                if adjusted:evidence+='\nEstimated 80% interval '+span(interval)
            if result and result.temper:
                evidence+='\nFlatter catalog prior (level 1)'
            if result and result.warning and not pairs:
                evidence+='\nSampling limited by '+result.warning
            if pairs and caption!='已读线索冲突':
                display_caption='全箱格均价 · 候选总价' if len(pairs)>1 else '全箱格均价 · 总价已确定'
                if len(pairs)<=3:main_amount=' / '.join(f'{v:,}' for _,v in pairs)
                if len(pairs)<=8:
                    details='、'.join(f'{n} 格 {v:,}' for n,v in pairs)
                else:
                    details=f'{len(pairs)} 个候选，占格数 '+'、'.join(str(n) for n,v in pairs)
                evidence='按占格反推　'+details+'\n'+evidence
            if distribution and caption!='线索已确定':
                display_caption='预计藏品总值 · 期望'
                main_amount=f'{distribution.mean:,}'
                evidence+=('\nEstimated 80% interval ' if adjusted else '\n拍前估值区间 ')+span(interval)
            shown_mean = distribution.mean if distribution else quick
            hit = board_hit_estimate(hit_limits, state.reference, pairs, shown_mean) if caption!='已读线索冲突' else None
            if distribution and distribution.reliability_pct is not None and interval:
                support=((int(result.samples[0].min()),int(result.samples[0].max())) if sampled else (int(grid_values[0]),int(grid_values[-1])) if grid_values is not None
                         else hit.support if hit else interval)
                hit=BoardHit(distribution.mean,support,distribution.reliability_pct,distribution.reliability_source)
            if quick is not None and not distribution and not pairs and hit and hit.mean!=quick:
                display_caption='参考区间中点'
                main_amount=f'{hit.mean:,}'
            self.operator.board_hit = hit
            midpoint_only=bool(hit and shown_mean is None and not pairs and hit.support[0]!=hit.support[1])
            if midpoint_only:
                evidence+=f'\n参考区间中点 {hit.mean:,}'
                display_caption='预测期望'
                main_amount='推演中' if result and not result.finished else '等待盘面组合'
                self.operator.board_hit=hit=None
            if not (distribution or pairs or midpoint_only) and quick is None and caption not in ('已读线索冲突','线索已确定'):
                display_caption='预测期望'
                main_amount='推演中' if result and not result.finished else '等待盘面组合'
            if hit and hit.source=='可行总值范围':
                evidence+='\n可行总值范围 '+span(hit.support)
            elif hit and hit.pct is not None:
                evidence+='\n命中率估算依据　'+hit.source+'　'+span(hit.support)
            status=(f'第 {s.turn} 回合 · ' if s.turn and stage!='最终拍卖' else '')+stage
            role=self.own_role or self.preview_role
            action=''
            if stage=='线索购买':
                if self.personal_limit is not None:
                    status+=f'　{self.personal_used}/{self.personal_limit}'
                first_pick=next((q for q in ranked if q['eligible'] and hud.clue_priority(q['rank'])),None)
                if first_pick and self.personal_limit and self.personal_limit-self.personal_used>1:
                    action=f"先选 {first_pick['slot']} 号 · 读取结果后重排"
            center=None
            self.operator.grid_candidates=pairs or ()
            forecast_available=interval and (distribution is not None or state.turn<2 and not pairs)
            self.operator.live_samples=result.samples if sampled else None
            if grid_values is not None:self.operator.live_samples=(grid_values,grid_mass,None)
            if forecast_available:
                center=shown_mean if shown_mean is not None else forecast_center(interval,caption)
                self.forecast=(interval,center)
                self.operator.state=(prior_state if distribution is prior else state) if (
                    distribution and self.operator.live_samples is None) else None
                self.operator.distribution=distribution
            elif quick is not None and caption!='已读线索冲突':
                self.forecast=(limits,quick)
                self.operator.state=None
                self.operator.distribution=None
            elif state.turn>=2 or pairs or caption=='已读线索冲突':
                self.forecast=None
                self.operator.state=None if self.live or caption=='已读线索冲突' else state
                self.operator.distribution=None
            if midpoint_only:
                self.forecast=None
                forecast_available=False
                center=None
            elif hit and not distribution:
                self.forecast=(interval if adjusted else hit.support,hit.mean)
                if forecast_available:center=hit.mean
            if stage=='最终拍卖':
                quote_interval,quote_caption=(interval,caption) if forecast_available else (limits,'仅按已证下限')
                self.final_quote_basis=(quote_interval,caption if caption=='已读线索冲突' else quote_caption,center)
            allow_located=not pairs and state.turn<2
            occupancy=space_estimate(state,allow_located) if caption!='已读线索冲突' else None
            space_text=''
            if occupancy:
                cap,used,hidden,empty=occupancy
                packed=sum(state[5].right_edges)
                contour=min(sum(state[5].outer_edges),cap-empty[0])
                space_text=f'预计占 {table_span(cap-empty[1],cap-empty[0])}/{cap} 格　·　预计空 {table_span(*empty)} 格'
                if covered_area(state) is not None:
                    if empty[0]==empty[1] and cap-empty[0]==used:
                        space_text=covered_space_text(used,cap)
                    else:
                        space_text+=f'　·　预计另藏 0 件，未揭示占格 {table_span(max(0,cap-empty[1]-used),max(0,cap-empty[0]-used))} 格'
                if cells_applied:
                    space_text=f'已确认占 {manual_cells}/{cap} 格　·　空 {cap-manual_cells} 格'
                if pairs:
                    likely=[(n,v) for n,v in pairs if cap-empty[1]<=n<=cap-empty[0]]
                    if 0<len(likely)<=6 and len(pairs)>1:
                        space_text+='\n预计占格内　'+'、'.join(f'{n} 格 {v:,}' for n,v in likely)
                row,col=visible_row_end(chosen.marks)
                if not cells_applied and row and col==floors[row-1] and all(n==12 for n in floors[:row-1]):
                    space_text+=f'\n当前数到第 {row} 行第 {col} 列，按 {(row-1)*12+col} 格起算'
                    if col<widths[row-1]:
                        space_text+=f'，第 {table_span(col+1,widths[row-1])} 列可能留空'
                empty_rows=widths.count(0)
                if empty_rows:
                    label='末行' if empty_rows==1 else f'末 {empty_rows} 行'
                    space_text+=f'\n{label} {12*empty_rows} 格连续全暗，暂按空行估算'
                elif state.space.dark_tail:
                    space_text+='\n底行尚未见藏品，保留可能占格'
                uncertain_dark=sum(floors[i//12]<=i%12<widths[i//12] for i,_ in state.space.bottom_history)
                if uncertain_dark and not cells_applied:
                    space_text+=f'\n底部 {uncertain_dark} 格跨回合仍全暗，估值更倾向留空'
                tail=tail_distribution(state,allow_located) if state.turn<2 and not cells_applied else None
                if tail is not None:
                    first=s.rows-state[5].dark_tail+1
                    label=f'第 {first}–{s.rows} 行' if first!=s.rows else f'第 {s.rows} 行'
                    space_text+=f'\n最可能占 {tail[3]} 格　·　{label}全空的模型概率约 {tail[0]:.0%}'
                evidence+=f'\n直接已见 {used}/{cap} 格　·　靠左堆叠至少 {packed}/{cap} 格　·　外轮廓约 {contour}/{cap} 格　·　预计还藏 {table_span(*hidden)} 件'
            elif state[5] is not None and state[3]:
                space_text=f'已见占格 {state[5].used}/{12*state[3]}　·　盘面与线索待核对'
            if manual_cells is not None and not cells_applied:
                notice=f'手动确认的 {manual_cells} 格与当前盘面或线索不符'
                space_text='\n'.join(filter(None,(notice+('，当前按自动估算' if cell_counts else ''),space_text)))
            tables=detail_tables(state,ranked,tuple(sorted(set(tracker.promised)|set(tracker.grade_fields))),tuple(sorted(tracker.read_counts.items())),clue_auction=public)
            if role=='雅' and caption!='已读线索冲突':
                certified={k:int(a) for k,a,b in state[1] if a==b}
                low=[f"{g} {certified[g+'/件数']} 件" for g in 'CBA' if g+'/件数' in certified]
                if low:space_text+='\n星见雅点数　'+'　'.join(low)
                high={k.split('/')[1]:(int(a),int(b)) for k,a,b in state[1] if k.startswith('金红/')}
                if '件数' in high:
                    lo,hi=high['件数']
                    split=[sum(m.get('q')==g for m in active_marks) for g in ('S','Z')]
                    space_text+=f'\n金红合计 {lo} 件' if lo==hi else f'\n金红合计 至少 {lo} 件'
                    if lo!=hi and distribution and state.turn<2:
                        samples=comparable_price_samples(state)
                        if samples is not None and samples[2] is not None:
                            counts=bank(sample_key(state))['金红/件数'][samples[2]]
                            typical=weighted_quantiles(counts,samples[1],[.1,.9])
                            space_text+=f' · 模型约 {table_span(*[int(np.clip(round(n),lo,hi)) for n in typical])} 件'
                    if '占格' in high:
                        a,b=high['占格']
                        space_text+=f' · {"" if a==b else "至少 "}{a} 格'
                    space_text+=f'　已定金 {split[0]} 件、红 {split[1]} 件'
                    if lo==hi and lo>sum(split):space_text+=f'，待分色 {lo-sum(split)} 件'
            if caption!='已读线索冲突':
                if 'Z' in self.repeat_reveal.counts:
                    space_text+=f"\n随机线索重复命中　红 {self.repeat_reveal.counts['Z']} 件"
                if '全部' in self.repeat_reveal.counts:
                    space_text+=f"\n随机线索重复命中　全箱 {self.repeat_reveal.counts['全部']} 件"
                largest=next(((k,n) for k,n in self.repeat_reveal.counts.items() if k.endswith('格') and n),None)
                if largest:space_text+=f'\n随机线索重复命中　最大 {largest[0]}，共 {largest[1]} 件'
                grades,_=peak_evidence(state)
                names=dict(zip(GRADES,('绿','蓝','紫','金','红')))
                for k,a,b in state[1]:
                    if k=='全部/最高品质' and a==b:
                        top=GRADES[int(a)]
                        space_text+=f'\n本场最高品质 {names[top]}（{top}）'
                        if top!='Z':space_text+='　·　红 0 件'
                        elif red_signal:
                            red_count=next(((lo,hi) for key,lo,hi in state[1] if key=='Z/件数'),None)
                            if red_count and red_count[0]==red_count[1]:space_text+=f'　·　红 {int(red_count[0])} 件'
                            else:
                                lower=max(1,dict(state[2]).get('Z/件数',0),int(red_count[0]) if red_count else 0)
                                space_text+=f'　·　Z级线索，红至少 {lower} 件'
                    elif k=='全部/最高品质' and b<GRADES.index('Z'):
                        space_text+=f'\n本场最高品质至多为{names[GRADES[int(b)]]}　·　红 0 件'
                    if grades and k=='全部/最高品质单件占格' and a==b:
                        space_text+=f'\n线索证实　至少一件 {int(a)} 格'+ '或'.join(names[GRADES[g]] for g in grades)
            valuables,items=valuable_items(self.board_memory,marks or [])
            tables['金红']=(('品质','藏品','位置','图鉴价','依据'),items)
            tables['位置']=(('虚线位置','品类','候选品质','候选占格','模型估计'),positions or [('—','—','—','暂无待判位置','—')])
            if stage=='藏品详情':
                details=r.get('detail_cards',[])
                tables['位置']=(('详情候选','品质','品类','轮廓','图鉴价'),details or [('读取中','—','—','—','—')])
                action=('详情候选　'+'、'.join(f'{name}（{grade}，{price} 币）' for name,grade,_,_,price in details[:2])
                        +(f' 等 {len(details)} 种' if len(details)>2 else '')) if details else '正在读取详情候选'
            for pos,cat,grades,areas,hint in positions:
                if grades in ('S','Z') and areas.count('、')<=1:
                    label='金' if grades=='S' else '红'
                    space_text+=f'\n{pos} {label} · {cat} · 可占 {areas}'
                elif len(positions)==1 and hint.startswith('四格金'):
                    space_text+=f'\n{pos} 可放{hint}'
            if gap_notes:
                space_text+='\n金红空位　'+'　'.join(gap_notes)
            tables['未知品类']=(('位置','品质','轮廓','候选品类','依据'),category_rows or [('—','—','—','暂无待判定藏品','—')])
            for cat,fields in tracker.skill_fields.items():
                shown='、'.join(f for f in ('轮廓','品质','品类') if f in fields)
                evidence+=f'\n{role or "角色"}技能　{cat} · {shown}已揭示'
            other=[c for c in CATEGORIES if c in tracker.promised and c not in tracker.skill_fields]
            if other:evidence+='\n整类已揭示　'+'、'.join(other)
            closed,_=category_inventory(state[0],state[1],sample_key(state))
            if closed and len(closed)<len(CATEGORIES) and distribution:
                evidence+='\n待补未知藏品　'+'、'.join(c for c in CATEGORIES if c not in closed)
            counts={k[:-3]:int(lo) for k,lo,hi in state[1] if k.endswith('/件数') and lo==hi}
            labels={}
            for cat,fields in tracker.promised.items():
                named=[m for m in active_marks if (m.get('cat') or ITEM_BY_ID.get(m.get('id'),{}).get('cat'))==cat]
                if cat in counts:label=f'{cat} {counts[cat]} 件'
                elif cat in tracker.read_counts:label=f'{cat} 已点 {tracker.read_counts[cat]} 件，待核全盘'
                else:continue
                if {'品类','品质'}<=fields and named and len(named)==counts.get(cat) and all(m.get('q') for m in named):
                    colors=zip('ZSABC','红金紫蓝绿')
                    breakdown=[f'{color}{n}' for grade,color in colors if (n:=sum(m['q']==grade for m in named))]
                    label+='（'+'、'.join(breakdown)+'）'
                labels[cat]=label
            counted_labels=list(labels.values())
            if counted_labels:evidence+='\n按品类点数　'+'　'.join(counted_labels)
            notice=self.clue_notice
            details=[labels[c] for c in self.notice_categories if c in labels]
            if role=='南宫羽':
                role_counts=[labels[c] for c in ('珠宝饰品','收藏纪念') if c in labels]
                if role_counts:space_text+='\n南宫羽点数　'+'　'.join(role_counts)
            other_counts=[labels[c] for c in labels if role!='南宫羽' or c not in ('珠宝饰品','收藏纪念')]
            if other_counts:space_text+='\n品类点数　'+'　'.join(other_counts)
            if details:notice+='\n'+'　'.join(details)
            if caption=='已读线索冲突':
                display_caption,main_amount='已读线索冲突','—'
            source=hit.source if hit else '' if caption=='已读线索冲突' else '等待读取盘面'
            risk=''
            if hit and caption!='线索已确定':
                risk=value_warning(state,clued_categories)
            if grade_conflict:
                cap,observed_grade=grade_conflict
                risk=f'Highest-grade clue caps the lot at {cap}. The board shows a stable {observed_grade}-grade item.'
            if caption=='已读线索冲突' or reference_conflict or '冲突' in red_info:
                risk='\n'.join(filter(None,(REVIEW_CLUES,risk)))
            view=Display(status,role,display_caption,main_amount,evidence,cards,action=action,space=space_text,
                         cell_counts=cell_counts,suggested_cells=suggested_cells,
                         tables=tables,entry=entry,shop_until=self.shop_until,valuables=valuables,clue_notice=notice,
                         bands=ranked_bands(distribution) if distribution and distribution.reliability_pct is not None else (),reliability_pct=hit.pct if hit else None,
                         accepted_trials=result.draws if sampled else None,
                         reliability_tolerance_pct=FORECAST_TOLERANCE_PCT if hit else None,
                         hit_window=(hit.support if hit.source=='可行总值范围' else hit.window) if hit else None,
                         reliability_source=source,risk_notice=risk,red_info=red_info,
                         red_cases=red_cases if caption!='已读线索冲突' else ())
            if preview and main_amount in ('推演中','等待盘面组合'):
                self.forecast=(preview_hit.support,preview_hit.mean)
                self.operator.board_hit=preview_hit
                view=replace(view,caption=preview.caption,amount=preview.amount,
                             evidence=view.evidence+'\n'+preview.evidence,
                             risk_notice='\n'.join(filter(None,(
                                 REVIEW_CLUES if REVIEW_CLUES in risk else '',
                                 value_warning(preview_state,clued_categories|{f['scope'] for f in new_stats})
                                 if preview_hit.support[0]!=preview_hit.support[1] else ''))),
                             reliability_pct=preview.reliability_pct,reliability_source=preview.reliability_source,
                             reliability_tolerance_pct=preview.reliability_tolerance_pct,hit_window=preview.hit_window)
            reference_only=entry not in ROOMS and not pairs and caption not in ('线索已确定','已读线索冲突')
            if reference_only:
                reference=state.reference
                self.forecast=None
                self.operator.board_hit=None
                self.operator.distribution=None
                self.operator.live_samples=None
                self.operator.state=None
                view=replace(view,caption='游戏参考范围' if reference else '等待读取游戏参考范围',
                             amount=span(reference) if reference else '—',bands=(),red_cases=(),reliability_pct=None,
                             reliability_source='',hit_window=None,red_info='')
                self.last_priced_view=view
                if stage=='最终拍卖':
                    self.final_quote_basis=(None,'游戏参考范围',None)
            if (not reference_only and not preview and main_amount in ('推演中','等待盘面组合') and self.last_priced_view
                    and not marks and not r.get('board_complete')):
                return self.obscured_view()
            used_preview=preview is not None and view.caption==preview.caption and main_amount in ('推演中','等待盘面组合')
            reference_mass=None
            if state.reference:
                reference_text='Game reference (advisory) '+span(state.reference)
                samples=self.operator.live_samples if not used_preview and distribution else None
                if not used_preview and distribution and self.operator.distribution is distribution and samples is None:
                    if distribution.reliability_pct is not None:
                        samples=comparable_price_samples(prior_state if distribution is prior else state)
                if samples is not None and distribution.reliability_pct is not None:
                    values,mass,_=samples
                    lo,hi=state.reference
                    reference_mass=float(100*np.average((values>=lo)&(values<=hi),weights=mass))
                    reference_text+=f' · {reference_mass:.1f}% of forecast weight inside'
                if view.amount.replace(',','').isdigit():
                    estimate=int(view.amount.replace(',',''))
                    if not state.reference[0]<=estimate<=state.reference[1]:
                        reference_text+=' · estimate outside'
                view=replace(view,space='\n'.join(filter(None,(reference_text,view.space))))
            evidence_state=preview_state if used_preview else solver_state if selection_active else packing_state
            mean=self.forecast[1] if self.forecast and view.amount.replace(',','').isdigit() else None
            sampled_now=sampled and not used_preview
            self.track_evidence_forecast(evidence_state,mean,new_stats if used_preview else (),red_signal,
                                         blocked=caption=='已读线索冲突',diagnostics=dict(
                                             method=' · '.join(filter(None,(view.caption,view.reliability_source))),
                                             attempts=result.attempts if sampled_now else None,
                                             standard_error=round(result.mcse) if sampled_now and result.mcse is not None else None,
                                             stop=result.stop if sampled_now else None))
            if self.gameplay:
                used_preview=preview is not None and view.caption==preview.caption and main_amount in ('推演中','等待盘面组合')
                logged_state=preview_state if used_preview else packing_state
                logged_distribution=self.operator.distribution
                logged_samples=self.operator.live_samples
                if logged_distribution is prior and prior is not None:
                    logged_samples=comparable_price_samples(prior_state)
                self.gameplay_context=(dict(stage=stage,turn=s.turn,entry=entry or None,
                    entry_source='manual' if self.room_choice else 'detected' if self.detected_entry else None,
                    role=self.own_role or None,solver_state=logged_state,unconditioned_state=state if conditional else None,
                    accepted_marks=active_marks,accepted_clue_facts=list(s.stats.values()),
                    normalized_offers=offers,clue_quotes=quotes,purchase_history=[(*key,cid) for key,cid in self.purchase_history.items()],
                    reference_interval=state.reference,reference_mass_pct=reference_mass,
                    rejected_reference=s.rejected_reference,
                    highest_grade_conflict=grade_conflict,limits=limits,interval=interval,
                    raw_interval=raw_interval,calibrated=adjusted,
                    red_signal=red_signal,requested_red=requested,manual_red=selected,
                    red_condition_applied=applied,auto_zero=False,manual_cells=manual_cells,
                    cells_applied=cells_applied,packing_footprint=packing_footprint(logged_state),
                    search=dict(draws=result.draws,layouts=result.layouts,finished=result.finished,
                                failed=result.failed,infeasible=result.infeasible,
                                default_overruled=result.default_overruled,attempts=result.attempts,
                                stop=result.stop,reproducible=result.reproducible,layout_ess=result.layout_ess,
                                rejected=dict(result.rejected),temper=result.temper,warning=result.warning,
                                rough_mean=result.rough_mean,mean_standard_error=result.mcse,seeds=SAMPLER_SEEDS) if result else None,
                    displayed_preview=used_preview,
                    selection_active=selection_active,selection_requested=experimental,
                    selection_facts=[fact for fact in solver_state.facts if fact not in forecast_state.facts],
                    selection_rejected='infeasible_search' if experimental_failure else selection_rejected,
                    sampling_state=(solver_observed if result and result.default_overruled else solver_state)
                                   if result else prior_state if prior else None,
                    method='reference' if reference_only else 'preview' if used_preview else
                           'grouped' if grouped else
                           'quick' if quick is not None and not distribution and not pairs and caption!='已读线索冲突' else
                           'weighted' if logged_distribution and logged_distribution.reliability_pct is not None else
                           'exact' if caption=='线索已确定' else 'conflict' if caption=='已读线索冲突' else 'bounds'),
                    logged_distribution,logged_samples)
            self.operator.red_cases=view.red_cases
            if view.amount.replace(',','').isdigit():self.last_priced_view=view
            elif caption=='已读线索冲突':self.last_priced_view=None
            if context.raw_marks is not None and not marks and r.get('board_complete') is False and self.board_memory:
                view=replace(view,stage=view.stage+' · 沿用已读盘面')
            if eligible_stage or stage in ('公共线索','最终拍卖'):
                self.round_views[(s.turn,stage)]=replace(view,stage=status,shop_until=None)
            if stage=='最终拍卖':
                self.final_settings=None if experimental_failure else (entry,selected,manual_cells)
                self.final_view=replace(view,stage=stage)
                return self.show_final()
            return view
        if job:
            result=job.current()
            self.refresh=(job,result,render)
            return render(result)
        return render(immediate)

    def refresh_forecast(self):
        self.record_selection_pair()
        if self.refresh:
            job,previous,render=self.refresh
            result=job.current()
            if result is not previous:
                self.refresh=(job,result,render)
                view=render(result)
                self.output=self.obscured_view() if self.board_hidden else view
                self.record_gameplay_forecast(self.output)

    def save_capture_diagnostic(self,image,stamp,frame,vision):
        details='no frame' if image is None else f'frame age: {max(0,time.monotonic()-stamp):.2f}s'
        if frame is None:
            details+=', auction frame unrecognized'
        else:
            marks=frame.get('marks')
            details+=f", stage: {english(frame['stage'])}, turn: {frame.get('turn')}, rows: {frame.get('rows')}"
            details+=f", marks: {len(marks) if marks is not None else 'unread'}, complete: {frame.get('board_complete')}"
        lines=[f'Capture diagnostic ({details})',f'Overlay: {english(self.output.stage)} · {english(self.output.caption)} · {self.output.amount}']
        lines.append(f'Capture color: {self.capture_color_status}')
        png=None
        if image is not None:
            boxes={'turn':(477,68,585,95),'stage':(680,62,814,100),'reference heading':(332,127,572,151),
                   'first bid button':(1098,307,1150,326)}
            reads={key:vision.reader.read(image[y:bottom,x:right]) for key,(x,y,right,bottom) in boxes.items()}
            labels=', '.join(f'{key}={english(value)!r} ({confidence:.2f})' for key,(value,confidence) in reads.items())
            lines.append(f'Capture checks: grid rows={grid_rows(image)}, reference={vision.reference(image)}, '
                         f'final locked={self.final_board is not None}, {labels}')
            engine='available' if vision.evidence.english_reader is not None else 'unavailable'
            lines.append(f'English clue OCR: {engine}')
            for i,top in enumerate((201,346,493),1):
                roi=clue_card_image(image,top)
                text,confidence=vision.evidence.read_clue_card(roi,vision.recognizes_clue)
                clue=vision.evidence.clue(text)
                shop=frame is not None and frame['stage']=='线索购买'
                source='' if not shop else 'purchased, ' if acquired_badge(image,top) else 'shop preview, '
                shown=short_clue(TEXT[clue]) if source=='shop preview, ' and clue in TEXT else text
                lines.append(f'Clue card {i}: {source}{english(shown)!r} ({confidence:.2f}), catalog match={clue}')
            try:
                encoded,buffer=cv2.imencode('.png',image)
                if encoded:png=buffer.tobytes()
                else:lines.append('PNG encoding failed.')
            except cv2.error as error:
                lines.append(f'PNG encoding failed: {error}')
        print('\n'.join(lines),flush=True)
        path=self.capture_archive.save(lines,png)
        print(f'Saved capture diagnostic: {path.parent / path.stem}',flush=True)

    def handle_capture_request(self,image,stamp,frame,vision):
        try:
            request=self.diagnostic_requests.get_nowait()
        except Empty:
            return
        try:
            if request=='capture':
                self.save_capture_diagnostic(image,stamp,frame,vision)
                return
            paths=self.capture_archive.export()
            if not paths:
                print('No diagnostics captured in this session.',flush=True)
            for path in paths:
                print(f'Saved diagnostic ZIP: {path}',flush=True)
        except (OSError,cv2.error,RuntimeError) as error:
            print(f'Capture diagnostic failed: {error}',flush=True)

    def run(self):
        try:source=GameSource(minimum_update_interval=75)
        except ValueError as error:
            self.output=Display('读取已停止',note=str(error))
            return
        self.live=LiveForecast()
        stamp_used=0;last_lookup=0;hwnd=None;attached=0;frame=None;inspected_image=None
        try:
            vision=CalculatorVision()
            while not self.stop.wait(.04):
                self.handle_capture_request(inspected_image,stamp_used,frame,vision)
                self.apply_evidence_requests()
                if self.paused.is_set():continue
                now=time.monotonic()
                if now-last_lookup>1:
                    found=find_game()
                    if found!=hwnd and hwnd:
                        source.close()
                    hwnd=found;last_lookup=now
                if not hwnd or u.IsIconic(hwnd):
                    if source.control:source.close()
                    self.output=Display('游戏已最小化' if hwnd else '等待游戏窗口');continue
                source.set_sample_period(1.0 if self.previous_stage=='最终拍卖' else 0.)
                if source.window!=hwnd:
                    try:source.attach(hwnd)
                    except (OSError,RuntimeError):
                        self.capture_color_status=source.color_status
                        self.output=Display('正在连接游戏窗口',
                                            note=source.color_status if source.color_mode=='hdr' else '')
                        self.stop.wait(.6)
                        continue
                    attached=now;stamp_used=0;frame=None;inspected_image=None
                if (self.final_board and self.final_view and
                        self.final_settings!=(self.room_choice or self.detected_entry,self.manual_red,self.manual_cells)):
                    self.settings_edit.clear()
                    settings_frame=dict(stage='最终拍卖',turn=0,final=self.final_controls,_settings_only=True)
                    if self.replay_recorder:self.replay_recorder.frame(settings_frame,self.replay_settings())
                    self.output=self.feed(settings_frame)
                    self.record_gameplay_forecast(self.output)
                self.refresh_forecast()
                image,stamp=source.read()
                self.capture_color_status=source.color_status
                if self.settings_edit.is_set():
                    self.settings_edit.clear()
                    if stamp_used and stamp==stamp_used:
                        source.close()
                        continue
                needs_confirmation=(self.previous_stage=='结算' and self.receipt_total is None or
                                    (self.confirm_row_end or self.preview is not None and not self.board_memory) and not self.board_hidden)
                confirm_delay=1.25 if self.previous_stage=='最终拍卖' else .55
                if stamp_used and stamp==stamp_used and needs_confirmation and now-max(stamp,attached)>confirm_delay:
                    # Confirm a changed bottom row even if the game stops presenting new frames.
                    source.close()
                    continue
                if image is None or now-stamp>2:
                    if now-max(attached,stamp)>6:source.close()
                    if self.previous_stage=='结算' and self.output.stage=='结算':continue
                    waiting=self.obscured_view()
                    self.output=replace(waiting,stage='等待新游戏画面')
                    continue
                if stamp!=stamp_used:
                    frame=vision.inspect(image,game_window=True,saved_board=self.best_board is not None,
                                         final_locked=self.final_board is not None,
                                         review_records=bool(self.checking_final_records or self.final_view and
                                                             REVIEW_CLUES in self.final_view.risk_notice))
                    if frame is not None:
                        frame['captured']=stamp
                        frame['_read_started']=now
                    self.output=self.feed_capture(frame,image)
                    stamp_used=stamp
                    inspected_image=image
        except Exception as e:self.output=Display('读取已停止',note=str(e)[:120])
        finally:
            self.close_gameplay_log('incomplete')
            self.live.close()
            if self.selection_shadow:self.selection_shadow.close()
            source.close()


class Panel:
    def __init__(self,root,reader,preferences=None):
        self.root=root;self.reader=reader;self.last=None
        self.review_pages=()
        self.review_mode=''
        self.review_index=0
        body=self.body=tk.Frame(root,bg=hud.BG,padx=12,pady=8);body.pack(fill='both',expand=True)
        header=tk.Frame(body,bg=hud.BG);header.pack(fill='x')
        self.role=self.label(header,hud.LIME,11);self.role.pack(side='left')
        self.status=self.label(header,hud.MUTED,10);self.status.pack(side='right')
        self.room_name=tk.StringVar(value=english('自动选场'))
        picker=tk.Menubutton(header,textvariable=self.room_name,bg=hud.PANEL,fg=hud.TEXT,bd=0,padx=5,
                             indicatoron=True,font=(hud.UI,9),cursor='hand2',activebackground=hud.EDGE)
        menu=tk.Menu(picker,tearoff=0)
        for entry,name in [(0,'自动选场'),*((e,r[0]) for e,r in ROOMS.items())]:
            menu.add_command(label=english(name),command=lambda e=entry:self.choose_room(e))
        picker.configure(menu=menu);picker.pack(side='left',padx=6)
        self.picker=picker
        red_slot=tk.Frame(body,bg=hud.BG,height=round(root.winfo_fpixels('19p')))
        red_slot.pack(fill='x',pady=(3,0))
        red_slot.pack_propagate(False)
        red_bar=tk.Frame(red_slot,bg=hud.BG)
        red_bar.pack(fill='x')
        self.red_bar=red_bar
        tk.Label(red_bar,text=english('本局红件数'),bg=hud.BG,fg=hud.TEXT,font=(hud.UI,10)).pack(side='left',padx=(0,4))
        self.red_buttons={}
        for n in (None,0,1,2):
            btn=tk.Button(red_bar,text='Auto' if n is None else str(n),width=4,bd=0,
                          cursor='hand2',command=lambda value=n:self.select_red(value))
            btn.pack(side='left',padx=1);self.red_buttons[n]=btn
        self.red_input=tk.Entry(red_bar,width=4,justify='center')
        self.red_input.pack(side='left',padx=(7,1))
        self.red_input.bind('<Return>',self.apply_red_input)
        self.red_input.bind('<FocusIn>',lambda e:self.red_input.select_range(0,'end'))
        tk.Button(red_bar,text=english('应用'),bd=0,cursor='hand2',command=self.apply_red_input).pack(side='left')
        self.red_error=self.label(red_bar,hud.RARITY['Z'],9)
        self.red_error.pack(side='left',padx=4)
        self.last_red=object()
        self.review_button=tk.Button(body,text=english('上局结算'),command=self.toggle_review,font=(hud.UI,11,'bold'),
                                     bg=hud.EDGE,fg=hud.TEXT,activebackground=hud.MUTED,activeforeground=hud.INK,
                                     bd=0,pady=5,cursor='hand2',takefocus=True)
        self.review_button.pack(fill='x',pady=(4,0))
        root.bind('<F8>',lambda event:self.toggle_review())
        root.bind('<Control-Shift-F9>',lambda event:self.reader.diagnostic_requests.put('capture'))
        root.bind('<Control-Shift-F10>',lambda event:self.reader.diagnostic_requests.put('export'))
        self.review_bar=tk.Frame(body,bg=hud.PANEL)
        self.earlier=tk.Button(self.review_bar,text=english('‹ 上一阶段'),command=lambda:self.step_review(-1),bg=hud.PANEL,fg=hud.TEXT,bd=0)
        self.earlier.pack(side='left')
        self.later=tk.Button(self.review_bar,text=english('下一阶段 ›'),command=lambda:self.step_review(1),bg=hud.PANEL,fg=hud.TEXT,bd=0)
        self.later.pack(side='right')
        self.switch_review=tk.Button(self.review_bar,text=english('终拍暂存'),command=self.switch_record,bg=hud.PANEL,fg=hud.MINT,bd=0)
        self.switch_review.pack(side='right')
        self.page_number=self.label(self.review_bar,hud.MUTED,9);self.page_number.config(anchor='center',bg=hud.PANEL)
        self.page_number.pack(fill='x',expand=True)
        self.summary=tk.Frame(body,bg=hud.BG)
        self.summary.pack(fill='x',pady=(6,0))
        self.caption=self.label(self.summary,hud.TEXT,10)
        self.caption.configure(height=2,anchor='nw')
        self.caption.pack(fill='x')
        amount_slot=tk.Frame(self.summary,bg=hud.BG,height=round(root.winfo_fpixels('29p')))
        amount_slot.pack(fill='x')
        amount_slot.pack_propagate(False)
        self.amount=self.label(amount_slot,hud.LIME,20)
        self.amount.pack(fill='both',expand=True)
        self.action=self.label(body,hud.AMBER,10)
        self.action.configure(height=2,anchor='nw')
        self.action.pack(fill='x')
        self.shop_region=ScrollRegion(body,hud.BG,height=round(root.winfo_fpixels('49p')))
        self.shop_region.pack(fill='x')
        self.shop=self.shop_region.content
        self.diagnostics=ScrollRegion(body,hud.BG)
        self.evidence_panel=EvidencePanel(body,reader,CLUE_CATALOG)
        content=self.diagnostics.content
        self.totals=tk.Frame(content,bg=hud.BG)
        self.totals.pack(fill='x')
        self.price_delta=self.label(self.totals,hud.RARITY['Z'],15)
        self.price_delta.configure(font=(hud.UI,15,'bold'))
        self.actual_result=self.label(self.totals,hud.TEXT,15)
        self.actual_result.configure(font=(hud.UI,15,'bold'))
        self.mean_line=tk.Frame(self.totals,bg=hud.BG)
        self.mean_label=self.label(self.mean_line,hud.TEXT,10);self.mean_label.pack(side='left')
        self.mean_number=self.label(self.mean_line,hud.LIME,17)
        self.mean_number.config(font=(hud.NUM,18,'bold'))
        self.mean_number.pack(side='left',padx=(6,0))
        self.accuracy=self.label(self.totals,hud.LIME,11)
        self.reliability=self.label(self.totals,hud.TEXT,10)
        self.case_table=RedCaseTable(self.totals)
        self.other_bands=self.label(self.totals,hud.MUTED,9)
        self.band_font=font.Font(font=self.other_bands['font'])
        self.price_font=font.Font(family=hud.NUM,size=20,weight='bold')
        self.amount.configure(font=self.price_font)
        self.read_feedback=self.label(content,hud.LIME,10)
        self.space_box=tk.Frame(content,bg=hud.BG)
        self.shop.columnconfigure(0,weight=1)
        self.shop_labels=[]
        for i in range(3):
            title=self.label(self.shop,hud.TEXT,10)
            price=self.label(self.shop,hud.TEXT,9)
            reason=self.label(self.shop,hud.MUTED,9)
            title.grid(row=i,column=0,sticky='nw',padx=(0,5))
            price.grid(row=i,column=1,sticky='ne',padx=(0,6))
            reason.grid(row=i,column=2,sticky='nw')
            self.shop_labels.append((title,price,reason))
        self.space=self.label(self.space_box,hud.MUTED,9);self.space.pack(fill='x')
        self.cell_bar=tk.Frame(self.space_box,bg=hud.BG)
        self.cell_input=tk.Entry(self.cell_bar,width=4,justify='center')
        self.cell_input.pack(side='left',padx=(0,3))
        self.cell_input.bind('<Return>',self.confirm_cells)
        self.cell_input.bind('<FocusIn>',lambda event:self.cell_input.select_range(0,'end'))
        self.cell_confirm=tk.Button(self.cell_bar,text=english('格子数已确定'),command=self.confirm_cells,
                                    bg=hud.PANEL,fg=hud.TEXT,bd=0,padx=5,cursor='hand2')
        self.cell_confirm.pack(side='left')
        self.cell_auto=tk.Button(self.cell_bar,text=english('恢复自动'),command=lambda:self.select_cells(None),
                                 bg=hud.PANEL,fg=hud.TEXT,bd=0,padx=5,cursor='hand2')
        self.cell_error=self.label(self.cell_bar,hud.RARITY['Z'],9)
        self.cell_error.pack(side='right')
        self.cell_seed=self.last_cell_controls=None
        self.valuable_labels={g:self.label(content,hud.RARITY[g],10) for g in ('Z','S')}
        self.detail_tail=tk.Frame(content,bg=hud.BG,height=1)
        self.detail_tail.pack(fill='x')
        self.details=tk.Frame(content,bg=hud.BG)
        self.evidence=self.label(self.details,hud.MUTED,9);self.evidence.pack(fill='x')
        self.tables=LiveTables(self.details,hud.BG,titles=TABLE_TITLES)
        for button in self.tables.buttons.values():button.configure(padx=4)
        self.tables.pack(fill='x');self.tables.fold.pack_forget()
        # Keep the controls on a solid input surface. Windows passes clicks
        # through pixels painted in the main window's transparent colour.
        foot=tk.Frame(body,bg=hud.PANEL);foot.pack(side='bottom',fill='x')
        self.diagnostics.pack(fill='both',expand=True)
        self.opened=False
        self.detail_button=tk.Button(foot,text=english('表格 ▾'),command=self.fold,bg=hud.PANEL,fg=hud.TEXT,bd=0,padx=6)
        self.detail_button.pack(side='left',fill='y')
        self.evidence_button=tk.Button(foot,text='Evidence',command=self.toggle_evidence,
                                       bg=hud.PANEL,fg=hud.TEXT,bd=0,padx=6,takefocus=True)
        self.evidence_button.pack(side='left',fill='y')
        root.bind('<F6>',lambda event:self.toggle_evidence())
        self.evidence_open=False
        self.pause=tk.Button(foot,text=english('暂停'),command=self.toggle,bg=hud.PANEL,fg=hud.TEXT,bd=0,padx=6)
        self.pause.pack(side='right',fill='y')
        self.backdrop=CalculatorBackdrop(root,self.tables.table,preferences)
        self.show_clues=tk.BooleanVar(root,self.backdrop.show_recommendations)
        if not self.show_clues.get():
            self.shop_region.pack_forget()
        self.clue_toggle=tk.Checkbutton(foot,text=english('线索推荐'),variable=self.show_clues,command=self.toggle_clues,
                                        font=(hud.UI,9),bg=hud.PANEL,fg=hud.TEXT,selectcolor=hud.PANEL,
                                        activebackground=hud.EDGE,activeforeground=hud.TEXT,bd=0,cursor='hand2')
        self.clue_toggle.pack(side='left',fill='y',padx=(3,0))
        self.opacity_label=self.label(foot,hud.MUTED,9)
        self.opacity_label.configure(width=15,bg=hud.PANEL)
        self.opacity_label.pack(side='left',padx=(12,2))
        self.transparency=tk.Scale(foot,from_=0,to=100,orient='horizontal',resolution=1,showvalue=False,
                                   length=90,width='5p',sliderlength='9p',bd=0,highlightthickness=1,
                                   bg=hud.PANEL,troughcolor=hud.MUTED,activebackground=hud.LIME,
                                   highlightbackground=hud.PANEL,highlightcolor=hud.LIME,takefocus=True,
                                   command=self.change_transparency)
        self.transparency.pack(side='left',fill='both',expand=True)
        self.transparency.set(self.backdrop.saved)
        self.change_transparency(self.backdrop.saved)
        self.transparency.bind('<ButtonPress-1>',self.move_transparency)
        self.transparency.bind('<B1-Motion>',self.move_transparency)
        self.transparency.bind('<ButtonRelease-1>',self.release_transparency)
        self.transparency.bind('<KeyRelease>',lambda _:self.root.after_idle(self.backdrop.save))
        screen=(root.winfo_screenwidth(),root.winfo_screenheight())
        default=(max(520,round(root.winfo_fpixels('4.8i'))),round(root.winfo_fpixels('6.3i')))
        self.width,height=dimensions(self.backdrop.settings,default,screen)
        self.backdrop.window_size=[self.width,height]
        root.minsize(460,430)
        root.geometry(f'{self.width}x{height}+{max(0,screen[0]-self.width-35)}+50')
        self.resize_save=None
        root.bind('<Configure>',self.remember_size,add='+')
        self.paint_timer=None
        root.bind('<Destroy>',self.stop_paint,add='+')
        self.paint()
    def label(self,parent,color,size):
        return tk.Label(parent,bg=hud.BG,fg=color,font=(hud.UI,size),bd=0,anchor='w',justify='left')
    def change_transparency(self,value):
        self.backdrop.set(value)
        self.opacity_label.config(text=english(f'背景透明度 {self.backdrop.percent}%'))
    def move_transparency(self,event):
        scale=self.transparency
        if event.type==tk.EventType.ButtonPress:scale.focus_set()
        # Tk's default trough click advances one step. Map the full control
        # rectangle to an absolute value, using Tk's DPI-aware thumb endpoints.
        scale.set(scale.tk.call(scale._w,'get',event.x,event.y))
        return 'break'
    def release_transparency(self,event):
        self.move_transparency(event)
        self.root.after_idle(self.backdrop.save)
        return 'break'
    def select_red(self,value):
        self.red_error.configure(text=english(''))
        if self.reader.manual_red!=value:
            self.reader.manual_red=value
            self.reader.settings_edit.set()
        self.red_input.delete(0,'end')
        if value is not None and value>2:self.red_input.insert(0,str(value))
        self.render()

    def apply_red_input(self,event=None):
        text=self.red_input.get().strip()
        if not text:self.select_red(None)
        elif text.isdecimal() and len(text)<=3 and int(text)<=144:self.select_red(int(text))
        else:self.red_error.configure(text=english('请输入 0～144'))
        return 'break'

    def select_cells(self,count):
        self.reader.manual_cells=count
        self.reader.settings_edit.set()
        self.cell_input.delete(0,'end')
        self.cell_seed=self.last_cell_controls=None
        self.cell_error.configure(text=english(''))
        self.render()

    def confirm_cells(self,event=None):
        choices=self.last.cell_counts if self.last and not self.review_mode else ()
        if not choices:return 'break'
        text=self.cell_input.get().strip()
        if len(text)<=3 and text.isdecimal() and int(text) in choices:
            self.select_cells(int(text))
        else:
            self.cell_error.configure(text=english(f'可选 {table_span(choices[0],choices[-1])} 格' if len(choices)==choices[-1]-choices[0]+1 else '该格数不符合线索'))
        return 'break'

    def show_cell_controls(self,view):
        selected=self.reader.manual_cells
        visible=bool(not self.review_mode and view.stage!='结算' and (view.cell_counts or selected is not None and view.space))
        controls=(visible,view.cell_counts,view.suggested_cells,selected)
        if controls==self.last_cell_controls:return
        self.last_cell_controls=controls
        if not visible:
            self.cell_bar.pack_forget()
            self.cell_input.delete(0,'end')
            self.cell_error.configure(text=english(''))
            self.cell_seed=None
            return
        self.cell_bar.pack(fill='x',pady=(2,0))
        seed=selected if selected is not None else view.suggested_cells
        value=self.cell_input.get()
        if self.cell_seed!=seed and (self.cell_seed is None or value==str(self.cell_seed)):
            self.cell_input.delete(0,'end')
            self.cell_input.insert(0,str(seed))
            self.cell_error.configure(text=english(''))
        self.cell_seed=seed
        locked=selected in view.cell_counts
        self.cell_confirm.configure(state='normal' if view.cell_counts else 'disabled',
                                    bg=hud.LIME if locked else hud.PANEL,fg=hud.INK if locked else hud.TEXT)
        if selected is None:self.cell_auto.pack_forget()
        elif not self.cell_auto.winfo_manager():self.cell_auto.pack(side='left',after=self.cell_confirm,padx=3)

    def choose_room(self,entry):
        self.reader.room_choice=entry
        self.room_name.set(english(ROOMS[entry][0] if entry else '自动选场'))
    def toggle_clues(self):
        self.backdrop.show_recommendations=self.show_clues.get()
        self.backdrop.save()
        if self.show_clues.get():
            self.shop_region.pack(fill='x',after=self.action)
        else:
            self.shop_region.pack_forget()
        self.last=None
        self.render()
    def toggle_evidence(self):
        self.evidence_open=not self.evidence_open
        if self.evidence_open:
            self.diagnostics.pack_forget()
            self.evidence_panel.pack(fill='both',expand=True)
            self.evidence_panel.refresh()
        else:
            self.evidence_panel.pack_forget()
            self.diagnostics.pack(fill='both',expand=True)
    def fold(self):
        self.opened=not self.opened
        if self.opened:self.details.pack(fill='x',before=self.detail_tail)
        else:self.details.pack_forget()
        self.detail_button.configure(text=english('收起 ▴' if self.opened else '表格 ▾'))
    def remember_size(self,event):
        if event.widget!=self.root or self.root.state()!='normal' or event.width<460 or event.height<430:
            return
        size=[event.width,event.height]
        if size==self.backdrop.window_size:
            return
        self.backdrop.window_size=size
        self.width=event.width
        self.last=None
        if self.resize_save is not None:
            self.root.after_cancel(self.resize_save)
        self.resize_save=self.root.after(350,self.save_size)
    def save_size(self):
        self.resize_save=None
        self.backdrop.save()
    def toggle(self):
        if self.reader.paused.is_set():self.reader.paused.clear();self.pause.config(text=english('暂停'))
        else:self.reader.paused.set();self.pause.config(text=english('继续'))
    def toggle_review(self):
        if self.review_mode:
            self.review_mode=''
            self.review_pages=()
            self.review_bar.pack_forget()
            self.review_button.config(text=english('上局结算'))
            self.picker.config(state='normal')
        else:
            self.review_mode='结算' if self.reader.last_game or not self.reader.last_final else '终拍暂存'
            self.review_pages=self.reader.last_game if self.review_mode=='结算' else self.reader.last_final
            self.review_index=len(self.review_pages)-1
            self.review_bar.pack(fill='x',before=self.summary,pady=(4,0))
            self.review_button.config(text=english('返回本局'))
            self.picker.config(state='disabled')
        self.last=None
        self.render()
    def switch_record(self):
        self.review_mode='终拍暂存' if self.review_mode=='结算' else '结算'
        self.review_pages=self.reader.last_final if self.review_mode=='终拍暂存' else self.reader.last_game
        self.review_index=len(self.review_pages)-1
        self.render()
    def step_review(self,delta):
        self.review_index=max(0,min(len(self.review_pages)-1,self.review_index+delta))
        self.render()
    def show_total(self,v):
        headline=v.amount
        caption=v.caption
        expected_label,expected=v.expectation_label,v.expectation_amount
        if v.caption=='预计藏品总值 · 期望':caption='预测期望'
        if v.price_delta:
            self.price_delta.config(text=english(f'实价差 {v.price_delta}'))
            self.price_delta.pack(fill='x',**({'before':self.actual_result} if self.actual_result.winfo_manager() else {}))
        else:self.price_delta.pack_forget()
        above=self.price_delta if v.price_delta else None
        if v.actual_net is not None:
            self.actual_result.config(text=english(f'本人实际净收益 {v.actual_net:+,}'),
                                      fg=hud.RARITY['Z'] if v.actual_net<0 else hud.LIME)
            self.actual_result.pack(fill='x',**({'after':above} if above else {}))
            above=self.actual_result
        else:self.actual_result.pack_forget()
        if expected:
            self.mean_line.pack(fill='x',**({'after':above} if above else {}))
            self.mean_label.config(text=(english('拍前'+expected_label if v.stage=='结算' else expected_label)))
            self.mean_number.config(text=english(expected),fg=hud.RARITY['Z'] if expected.startswith('-') else hud.LIME)
        else:self.mean_line.pack_forget()
        self.caption.config(text=english(caption),wraplength=self.width-30)
        for size in range(20,11,-1):
            self.price_font.configure(size=size)
            if self.price_font.measure(headline)<self.width-30:break
        self.amount.config(text=english(headline))
        if v.reliability_pct is not None:
            pct=('<0.1%' if 0<v.reliability_pct<.05 else
                 '0%' if not v.reliability_pct else f'约 {v.reliability_pct:.1f}%')
            if v.caption=='藏品总值' or v.reliability_source=='线索已确定':pct='100%'
            elif v.reliability_pct>=99.95:pct='≥99.9%'
            label=v.reliability_source or '原模型估计'
            basis='中点' if v.caption=='参考区间中点' else '期望'
            timing='拍前' if v.stage=='结算' else '当前'
            reliability=f'{timing}命中概率 {pct}　·　{basis} ±{v.reliability_tolerance_pct}%　·　{label}'
            if v.hit_window:reliability+=f'　（{span(v.hit_window)}）'
        elif v.reliability_source=='等待读取盘面':
            reliability='已保留本局线索，等待读取盘面后计算概率'
        elif v.reliability_source in ('本盘组合计算中','本盘组合已结算','本盘推演中断'):
            if v.reliability_source=='本盘推演中断':reliability='推演中断，保留当前结果'
            elif v.accepted_trials:reliability=f'已验证 {v.accepted_trials:,} 个组合'
            elif v.caption=='本盘快速估值':reliability='正在核算完整组合' if v.reliability_source=='本盘组合计算中' else '限时估值，采用盘面暂估'
            else:reliability='正在按本盘线索组合' if v.reliability_source=='本盘组合计算中' else '暂未得到完整组合，显示参考范围'
        elif v.reliability_source=='本盘模拟':
            if v.accepted_trials:
                reliability=f'本盘有 {v.accepted_trials:,} 次推演符合线索，概率尚未算稳'
            elif v.accepted_trials==0:
                reliability='本次推演尚未找到符合全部线索的组合'
            else:reliability='本盘模拟的概率尚未算稳'
        elif v.entry in ROOMS and v.caption in ('游戏参考范围','盘面与游戏参考范围'):
            reliability='当前线索下的有效样本不足，暂显示参考范围'
        elif v.amount!='—' and v.caption.startswith(('预计藏品总值','藏品总值')):
            reliability='有效估值样本不足，暂不显示概率'
        else:
            reliability=''
        if v.red_info:reliability+='\n'+v.red_info
        if v.risk_notice:reliability+='\n'+v.risk_notice
        if reliability:
            self.reliability.config(text=english(reliability),wraplength=self.width-30)
            self.reliability.pack(fill='x',**({'after':self.mean_line if expected else above} if expected or above else {}))
        else:self.reliability.pack_forget()
        if v.stage=='结算' and v.price_delta:
            accuracy=f'{v.accuracy_pct:.1f}%' if v.accuracy_pct is not None else '无法计算（实价为 0）'
            self.accuracy.configure(text=english('结算准确度　'+accuracy))
            self.accuracy.pack(fill='x',after=self.price_delta)
        else:self.accuracy.pack_forget()
        self.case_table.show(v.red_cases,v.stage=='结算')
        other_bands=v.bands[:5]
        if other_bands:
            lines=['']
            for label,pct in other_bands:
                piece=f'{label} {pct}'
                joined=f'{lines[-1]}　　{piece}' if lines[-1] else piece
                if lines[-1] and self.band_font.measure(joined)>self.width-30:lines.append(piece)
                else:lines[-1]=joined
            self.other_bands.config(text=english('\n'.join(lines)))
            self.other_bands.pack(fill='x')
        else:self.other_bands.pack_forget()
    def paint(self):
        if self.paint_timer is not None:self.root.after_cancel(self.paint_timer)
        self.render()
        if self.evidence_open:
            self.evidence_panel.refresh()
        self.evidence_button.config(text=self.evidence_panel.button_text(self.reader.evidence_view))
        self.paint_timer=self.root.after(80,self.paint)
    def stop_paint(self,event):
        if event.widget==self.root and self.paint_timer is not None:
            self.root.after_cancel(self.paint_timer)
            self.paint_timer=None
    def render(self):
        if self.review_mode:
            archive=self.reader.last_game if self.review_mode=='结算' else self.reader.last_final
            if archive and (not self.review_pages or archive[:-1]==self.review_pages[:-1]):
                if not self.review_pages:self.review_index=len(archive)-1
                self.review_pages=archive
            v=self.review_pages[self.review_index] if self.review_pages else Display('结算记录',caption='上局结算',amount='暂无已读结算')
            self.earlier.config(state='normal' if self.review_index>0 else 'disabled')
            self.later.config(state='normal' if self.review_index+1<len(self.review_pages) else 'disabled')
            other='终拍暂存' if self.review_mode=='结算' else '结算'
            available=self.reader.last_final if other=='终拍暂存' else self.reader.last_game
            self.switch_review.config(text=english(other),state='normal' if available else 'disabled')
            title='最近已读结算' if self.review_mode=='结算' else '最近终拍暂存'
            self.page_number.config(text=english(self.reader.replay_error or (f'{title}　{self.review_index+1}/{len(self.review_pages)}' if self.review_pages else title)))
        else:v=self.reader.output.at_time(time.monotonic())
        if self.review_mode or v.stage=='结算':self.red_bar.pack_forget()
        elif not self.red_bar.winfo_manager():self.red_bar.pack(fill='x')
        selected=self.reader.manual_red
        if self.last_red!=selected:
            for n,btn in self.red_buttons.items():
                btn.configure(bg=hud.LIME if n==selected else hud.PANEL,fg=hud.INK if n==selected else hud.TEXT)
            if selected is None:
                self.red_input.delete(0,'end');self.red_error.configure(text=english(''))
            self.last_red=selected
        self.show_cell_controls(v)
        if self.last!=v:
            self.last=v
            entry=v.entry if self.review_pages else self.reader.room_choice or v.entry
            self.room_name.set(english((ROOMS[entry][0]+('' if self.review_pages or self.reader.room_choice else ' · 自动')) if entry in ROOMS else '自动选场'))
            self.role.config(text=english(v.role));self.status.config(text=english(v.stage))
            self.show_total(v)
            self.evidence.config(text=english(v.evidence),wraplength=self.width-28)
            action=v.action or v.note
            self.action.config(text=english(action) if self.show_clues.get() or not action.startswith('先选 ') else '',
                               wraplength=self.width-42)
            if v.clue_notice:
                self.read_feedback.config(text=english(v.clue_notice),wraplength=self.width-42)
                self.read_feedback.pack(fill='x',after=self.totals)
            else:self.read_feedback.pack_forget()
            tail=self.details if self.opened else self.detail_tail
            valuable_lines=dict(v.valuables)
            for grade in ('S','Z'):
                label=self.valuable_labels[grade]
                if grade in valuable_lines:
                    label.config(text=english(valuable_lines[grade]),wraplength=self.width-42)
                    label.pack(fill='x',before=tail)
                    tail=label
                else:label.pack_forget()
            if v.space:
                self.space.config(text=english(v.space),wraplength=self.width-42)
                self.space_box.pack(fill='x',before=tail)
            else:self.space_box.pack_forget()
            for i,(title,price,reason) in enumerate(self.shop_labels):
                name,cost,tag=v.cards[i] if i<len(v.cards) else ('','','')
                color=hud.CLUE_COLORS.get(hud.clue_priority(tag),hud.MUTED)
                title.config(text=english(name),fg=color,wraplength=int(self.width*.53))
                price.config(text=english(cost),fg=color)
                reason.config(text=english(tag),fg=color,font=(hud.UI,10,'bold'))
            if v.tables:
                tables=v.tables
                if not self.show_clues.get() and '在售' in tables:
                    headers,rows=tables['在售']
                    end=-1 if headers[-1]=='推荐' else len(headers)
                    plain=[(r[0],str(r[1]).split(' · ')[0],*r[2:end]) for r in sorted(rows,key=lambda r:r[0])]
                    tables={**tables,'在售':(headers[:end],plain)}
                self.tables.update_data(tables)
            else:
                self.tables.data=None
                self.tables.table.delete(*self.tables.table.get_children())
        if self.reader.paused.is_set() and not self.review_mode:self.status.config(text='Paused')
        else:self.status.config(text=english(v.stage))


def main():
    try:u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError,OSError):pass
    mutex=ctypes.windll.kernel32.CreateMutexW(None,False,'Local\\ZZZOwnAuctionCalculator-v6')
    if ctypes.windll.kernel32.GetLastError()==183:
        window=u.FindWindowW(None,TITLE)
        if window:u.ShowWindow(window,9);u.SetForegroundWindow(window)
        return
    root=tk.Tk();root.title(TITLE);root.attributes('-topmost',True);root.resizable(True,True)
    appdata=Path(os.environ['LOCALAPPDATA'])
    folder=appdata/'Auction Price Calculator'
    previous=appdata/'拍卖计算器'
    reader=Calculator(folder/'last-settlement.json',previous/'上一盘.json',previous_folder=previous)
    Panel(root,reader);hud.dark_caption(root)
    def close():
        reader.stop.set();root.destroy()
    root.protocol('WM_DELETE_WINDOW',close);Thread(target=reader.run).start()
    root.mainloop()


if __name__=='__main__':main()
