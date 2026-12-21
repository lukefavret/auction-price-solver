import sys,json,glob,os
TYPE={'工业物资':'공업 물자','日用服饰':'의류·생활용품','服饰日用':'의류·생활용품','战术装备':'전술 장비','珠宝饰品':'보석 장신구','收藏纪念':'기념 소장','音像文件':'음향·영상 파일'}
B={b['file']:b for b in json.load(open(sys.argv[1]))}
R={}
for f in sys.argv[2:]:
    for l in open(f): r=json.loads(l); R[r['file']]=r
bad=0; tot=0; badboards=set()
for f in glob.glob(os.path.join(os.environ.get('INPUTS',os.path.expanduser('~/.cache/solver_comparison')),'zzz-auction/backtest_data/**/*_log.json'),recursive=True):
    fn=os.path.basename(f)
    if fn not in B: continue
    items=[dict(rarity=i['rarity'],type=TYPE[i['category']],cells=i['cells'],price=i['exact_value']) for i in json.load(open(f))['settled_board']['items']]
    for c in B[fn]['input']['clues']:
        s=[i for i in items if all(not c.get(k) or c[k]==i[k] for k in ('rarity','type','cells'))]
        v={'count':len(s),'area':sum(i['cells'] for i in s),'sum':sum(i['price'] for i in s),'avg':sum(i['price'] for i in s)/len(s) if s else 0}[c['kind']]
        tot+=1
        ok=abs(v-c['value'])<=0.6 if c['kind']=='avg' else v==c['value']
        if not ok: bad+=1; badboards.add(fn); print(fn[:6],'site ok' if R[fn].get('mean') else 'site FAIL',c,'truth',round(v,2))
print(bad,'of',tot,'clues disagree with settlement; boards',len(badboards))
