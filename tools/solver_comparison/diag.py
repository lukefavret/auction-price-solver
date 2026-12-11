import sys,json,time,importlib,os
from pathlib import Path
WR,LR=sys.argv[1:3]; files=sys.argv[3:]
sys.path.insert(0,WR)
from auction_advisor import exact_calc_engine as ece
from auction_advisor.catalog import load_catalog
from auction_advisor.strategies import default_strategies_dir, load_strategies
from auction_advisor.valuation import ValuationEngine
sys.path.insert(1,LR)
cm=importlib.import_module('calculator_model'); cl=importlib.import_module('calculator_live'); cs=importlib.import_module('calculator_space')
ece.cm,ece.cl,ece.cs=cm,cl,cs
import calculator_groups; ece.BoardInfeasible=calculator_groups.BoardInfeasible
engine=ValuationEngine(load_catalog(Path(WR)/'assets'/'catalog'/'items.csv'),None,strategies=load_strategies(default_strategies_dir()),strategy_id='exact_calc')
for f in files:
    d=json.load(open(f)); pre=d['pre_auction']
    state=dict(board=pre['board'],round_num=pre['round'],est_low=pre['est_low'],est_high=pre['est_high'],agent_skill={})
    marks,stats,facts,rows,dt,cc,dc=ece._build_marks_and_stats(engine,state,d.get('text_clues') or [],d.get('agent_mode'),4)
    ref=(pre['est_low'],pre['est_high']) if pre.get('est_low') and pre.get('est_high') else None
    st,rec=ece._build_reconciled_state(stats,marks,rows,ref,50000,dt,4,ece.AGENT_TO_CALC_ROLE.get(d.get('agent_mode'),''),cc,dc)
    cap,interval,limits=cm.valuation(st,preview=True)
    job=cl.BoardSearch(limits,time.monotonic()+20)
    try: cl.solve_board(st,job)
    except Exception as e: print('exc',type(e).__name__)
    r=job.current()
    print(os.path.basename(f),'true',d['settled_board']['box_value'],'key',cm.sample_key(st),'roomlim',cm.room_count_limits(st),'tiles',len(st.tiles),'facts',len(st.facts),
          '| layouts',r.layouts,'draws',r.draws,'layout_ess',None if r.layout_ess is None else round(r.layout_ess,2),'attempts',r.attempts,'stop',r.stop,'mean',r.distribution.mean if r.distribution else None,'reconciled',rec,'limits',limits)
