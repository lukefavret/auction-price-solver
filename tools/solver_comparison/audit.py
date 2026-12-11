import os as _os
RES=_os.environ.get('RESULTS',_os.path.join(_os.path.dirname(_os.path.abspath(__file__)),'results'))
INP=_os.environ.get('INPUTS',_os.path.expanduser('~/.cache/solver_comparison'))
FORK=_os.environ.get('FORK',_os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)),'..','..')))

import json,glob,os,statistics as st
L={r['file']:r for r in map(json.loads,open(RES+'/real_luke.jsonl'))}
G={r['file']:r for r in json.load(open(RES+'/gavel.json'))}
rows=[]
for f in sorted(glob.glob(INP+'/zzz-auction/backtest_data/**/*_log.json',recursive=True)):
    b=os.path.basename(f)
    if b not in L or not L[b].get('ev'): continue
    d=json.load(open(f)); sb=d['settled_board']; pre=d['pre_auction']
    z=sum(1 for it in sb['items'] if it['rarity']=='Z'); s=sum(1 for it in sb['items'] if it['rarity']=='S')
    zv=sum(it['exact_value'] for it in sb['items'] if it['rarity']=='Z')
    seenz=sum(1 for it in pre['board']['items'] if it.get('rarity')=='Z')
    zclue=[t for t in d.get('text_clues') or [] if 'Z' in t]
    l,g=L[b],G[b]; t=sb['box_value']
    rows.append(dict(f=b,true=t,Lo=pre.get('est_low'),Hi=pre.get('est_high'),z=z,zv=zv,seenz=seenz,zclue=len(zclue),s=s,
        lev=l['ev'],lp10=l['p10'],lp90=l['p90'],src=l['source'],gev=g['ev'],relax=g['relax'],
        lape=abs(l['ev']-t)/t,gape=abs(g['ev']-t)/t))
json.dump(rows,open(RES+'/audit_rows.json','w'))
print('n',len(rows),'boards with Z',sum(r['z']>0 for r in rows),'Z value share median',st.median([r['zv']/r['true'] for r in rows if r['z']]))
for grp,fn in (('Z present',lambda r:r['z']>0),('no Z',lambda r:r['z']==0)):
    x=[r for r in rows if fn(r)]
    print(grp,len(x),'fork MAPE',round(st.mean(r['lape'] for r in x),3),'bias',round(st.mean((r['lev']-r['true'])/r['true'] for r in x),3),'gavel MAPE',round(st.mean(r['gape'] for r in x),3),'bias',round(st.mean((r['gev']-r['true'])/r['true'] for r in x),3), 'true mean',round(st.mean(r['true'] for r in x)), 'Z seen on board',sum(r['seenz']>0 for r in x),'Z clue',sum(r['zclue']>0 for r in x))
print('fork ev below L',sum(bool(r['Lo']) and r['lev']<r['Lo'] for r in rows),'fork p10 below L',sum(bool(r['Lo']) and r['lp10']<r['Lo'] for r in rows),'gavel ev below L',sum(bool(r['Lo']) and r['gev']<r['Lo'] for r in rows))
coll=[r for r in rows if r['lp10']==r['lp90']]
print('collapsed',len(coll))
# contribution: excess error fork-gavel
tot=sum(r['lape']-r['gape'] for r in rows); print('total excess',round(tot,2))
for name,fn in (('collapsed',lambda r:r['lp10']==r['lp90']),('fallback 可行摆放粗估',lambda r:r['src']=='可行摆放粗估' and r['lp10']!=r['lp90']),('quick/none',lambda r:r['src']=='' and r['lp10']!=r['lp90']),('sampler',lambda r:r['src']=='本盘组合推演' and r['lp10']!=r['lp90'])):
    x=[r for r in rows if fn(r)]
    print(f'{name}: n={len(x)} excess={round(sum(r["lape"]-r["gape"] for r in x),2)} fork MAPE={round(st.mean(r["lape"] for r in x),3)} gavel={round(st.mean(r["gape"] for r in x),3)} gavel wins={sum(r["gape"]<r["lape"] for r in x)}')
print()
for r in sorted(rows,key=lambda r:-(r['lape']-r['gape']))[:15]:
    print(r['f'],r['true'],'L',r['Lo'],'z',r['z'],'seenZ',r['seenz'],'| fork',r['lev'],r['lp10'],r['lp90'],r['src'],'| gavel',r['gev'],'relax',r['relax'],'| d',round(r['lape']-r['gape'],2))
