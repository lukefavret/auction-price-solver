import json,sys,statistics as st,glob
def load(p): return [json.loads(l) for l in open(p)]
for p in sys.argv[1:]:
    R=load(p); ok=[r for r in R if r.get('ev')]
    err=[r for r in R if r.get('err')]
    ape=[abs(r['ev']-r['true'])/r['true'] for r in ok]; b=[(r['ev']-r['true'])/r['true'] for r in ok]
    cov=sum(r['p10']<=r['true']<=r['p90'] for r in ok)
    # log-score proxy: within 10%
    w10=sum(a<=.10 for a in ape)
    print(p.split('/')[-1], 'n',len(R),'ok',len(ok),'err',len(err),'MAPE',round(st.mean(ape),3),'medAPE',round(st.median(ape),3),'bias',round(st.mean(b),3),'p10-90 cov',f'{cov}/{len(ok)}','within10%',w10,'secs med',st.median(r['secs'] for r in R),
          'sources',{s:sum(r.get('source')==s for r in ok) for s in set(r.get('source') for r in ok)})
    for r in err[:3]: print('   ERR',r['file'],r['err'])
