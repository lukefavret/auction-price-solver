import json,sys,glob
n=0;match=0;rows=[]
for f in sorted(glob.glob(sys.argv[1]+'/**/*_log.json',recursive=True)):
    d=json.load(open(f)); s=d.get('settle') or {}
    if not s: continue
    bv,wc,rb=s.get('box_value'),s.get('winner_cost'),s.get('rebate')
    rows.append((f.split('/')[-1],s.get('won'),bv,wc,rb,s.get('my_pnl'),s.get('winner_pnl'),(d.get('pre_auction') or {}).get('spent')))
for r in rows: 
    f,won,bv,wc,rb,mp,wp,spent=r
    pred=None if None in (bv,wc) else 0.25*max(wc-bv,0)
    print(f,won,bv,wc,rb,pred,mp,wp,spent)
