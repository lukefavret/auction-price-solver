"""Convert benchmark logs into zzzauctioncalc.com screen-share solver inputs. usage: convert.py RESULTS_DIR SITE_CATALOG OUT"""
import sys,os,json,glob,re
from collections import Counter
RES,SITECAT,OUT=sys.argv[1:4]
GR=os.path.join(os.environ.get('INPUTS',os.path.expanduser('~/.cache/solver_comparison')),'zzz-gavel'); WR=os.path.join(os.environ.get('INPUTS',os.path.expanduser('~/.cache/solver_comparison')),'zzz-auction')
sys.path.insert(0, os.path.join(GR,'catalog'))
from clue_lib import normalize, parse
TYPE={'工业物资':'공업 물자','日用服饰':'의류·생활용품','服饰日用':'의류·생활용품','战术装备':'전술 장비','珠宝饰品':'보석 장신구','收藏纪念':'기념 소장','音像文件':'음향·영상 파일'}
site=json.load(open(SITECAT))
def jl(p): return {r['file']:r for r in map(json.loads,open(p))}
def jg(p): return {r['file']:r for r in json.load(open(p))}
B=dict(w=jl(f'{RES}/real_w_vip.jsonl'),nerou2=jl(f'{RES}/real_nerou2_vip.jsonl'),luke=jl(f'{RES}/real_luke_vip.jsonl'),gavel=jg(f'{RES}/gavel_vip.json'))
def consistent(d):
    pre=d['pre_auction']['board']['items']; sb=d['settled_board']['items']
    pc=sum(i['cells'] for i in pre if not i.get('dashed')); sc=sum(i['cells'] for i in sb)
    pg=Counter(i['rarity'] for i in pre if i['rarity'] in 'CBASZ'); sg=Counter(i['rarity'] for i in sb)
    return sc>=pc and all(sg[g]>=n for g,n in pg.items())
num=lambda t: float(re.findall(r'\d[\d,，]*(?:\.\d+)?',t.replace('，',','))[-1].replace(',',''))
out=[]; skipped=Counter()
for f in sorted(glob.glob(WR+'/backtest_data/**/*_log.json',recursive=True)):
    d=json.load(open(f)); fn=os.path.basename(f)
    if (d.get('settled_board') or {}).get('status')!='complete': continue
    p=d['pre_auction']
    if p.get('round')!=5 or p.get('stage')!='final_bid' or not consistent(d): continue
    if not all(B[k].get(fn,{}).get('ev') for k in B): continue
    items=[]; nexact=0
    for it in p['board']['items']:
        r=it.get('rarity') if it.get('rarity') in tuple('CBASZ') else ''
        t=TYPE.get(it.get('category'),'') if it.get('category') else ''
        o={'position':it['r']*12+it['c'],'rarity':r,'type':t}
        if not it.get('dashed'): o['w']=it['w']; o['h']=it['h']
        if it.get('full_info') and it.get('exact_value') is not None and not it.get('dashed'):
            m=[c for c in site if c['price']==it['exact_value'] and c['shape']==f"{it['w']}×{it['h']}" and (not r or c['rarity']==r) and (not t or c['type']==t)]
            if len(m)==1: o['itemId']=m[0]['id']; nexact+=1
        items.append(o)
    clues=[]; highest=None; rtypes=set(); unused=[]
    for t in d.get('text_clues') or []:
        t2=t.split('：',1)[-1] if '：' in t[:6] else t
        c=parse(normalize(t2)); k=c.get('kind'); sc={}
        if c.get('quality'): sc['rarity']=c['quality']
        if c.get('category'): sc['type']=TYPE[c['category']]
        if c.get('cells') and k=='size_mean': sc['cells']=c['cells']
        if k in ('cat_mean','size_mean','qual_mean'): clues.append({'kind':'avg','value':num(t2),**sc})
        elif k=='count_eq': clues.append({'kind':'count','value':c['value'],**sc})
        elif k=='cells_eq': clues.append({'kind':'area','value':c['value'],**sc})
        elif k in ('cat_sum','value_sum'): clues.append({'kind':'sum','value':c['value'],**sc})
        elif k=='max_quality': highest=c['value']
        elif k=='reveal_cat_all': rtypes.add(TYPE[c['category']])
        elif k=='unknown' and re.search('所有藏品的总数量',t2): clues.append({'kind':'count','value':int(num(t2))})
        elif k=='unknown' and re.search('所有藏品的总占格',t2): clues.append({'kind':'area','value':int(num(t2))})
        elif k in ('reveal_random','reveal_top_quality','reveal_top_value','reveal_max_cells'): pass  # already reflected on the board
        else: unused.append(t2)
    # dedupe identical clues
    seen=set(); cl=[]
    for c in clues:
        key=json.dumps(c,sort_keys=True)
        if key not in seen: seen.add(key); cl.append(c)
    trueN=sum(i['cells'] for i in d['settled_board']['items'])
    out.append(dict(file=fn,true=d['settled_board']['box_value'],trueN=trueN,est_low=p.get('est_low'),est_high=p.get('est_high'),
        input=dict(items=items,clues=cl,highest=highest,revealedTypes=sorted(rtypes),visibleColumns=12,seat='bourgeois'),
        unused=unused,nexact=nexact,fork={k:B['luke'][fn][k] for k in ('ev','p10','p90','source')},gavel={k:B['gavel'][fn][k] for k in ('ev','p10','p90')}))
json.dump(out,open(OUT,'w'),ensure_ascii=False,indent=0); print(len(out))
print(Counter(u[:14] for b in out for u in b['unused']))
