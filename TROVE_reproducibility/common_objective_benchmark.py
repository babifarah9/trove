"""New diagnostic benchmark with one common fixed path-cost objective.
Strict deadlines; no cross-slot waiting; no historical reproduction claim.
"""
from pathlib import Path
from collections import Counter
import sys,time,math
import numpy as np,pandas as pd
from scipy.optimize import milp,Bounds,LinearConstraint
from scipy.sparse import csr_matrix
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'original'))
import ntn_routing_experiments as s
from deadline_audit import feasible
from run_reproduction import aggregate
DROP=5000.
def run(n,seed):
    env=s.WalkerEnvironment(48,6,8,4,6,30.,550.,53.,0.,.15,seed)
    comm=s.generate_commodities(env,n,seed+100);router=s.Router(env,1,12)
    nominal=s.init_residual(env,True,False);cap=s.init_residual(env,False,True)
    t=time.perf_counter_ns();routes={}
    for c in comm:
        paths=router.candidate_paths(c,0,nominal,4,True,set(),4.)
        routes[c.cid]=[(s.score_candidate(env,c,p,cap,set(),4.),Counter(p.edge_slots)) for p in paths if feasible(env,c,p,cap)[0]]
    generation=(time.perf_counter_ns()-t)/1e6
    t=time.perf_counter_ns();residual=cap.copy();greedy=0.;gselected=0
    for c in sorted(comm,key=lambda c:(-c.priority,c.cid)):
        options=[(cost,es) for cost,es in routes[c.cid] if all(residual[e]+1e-9>=count*c.rate_mbps for e,count in es.items())]
        if options:
            cost,es=min(options,key=lambda x:x[0]);greedy+=cost;gselected+=1
            for e,count in es.items():residual[e]-=count*c.rate_mbps
        else:greedy+=DROP
    gtime=(time.perf_counter_ns()-t)/1e6
    t=time.perf_counter_ns();cols=[];costs=[];rates={c.cid:c.rate_mbps for c in comm}
    for c in comm:
        for cost,es in routes[c.cid]:cols.append((c.cid,es));costs.append(cost)
        cols.append((c.cid,None));costs.append(DROP)
    resources=sorted({e for _,es in cols if es for e in es});rr={e:n+i for i,e in enumerate(resources)}
    ii=[];jj=[];vv=[]
    for j,(cid,es) in enumerate(cols):
        ii.append(cid);jj.append(j);vv.append(1.)
        if es:
            for e,count in es.items():ii.append(rr[e]);jj.append(j);vv.append(count*rates[cid])
    A=csr_matrix((vv,(ii,jj)),shape=(n+len(resources),len(cols)))
    b=LinearConstraint(A,np.r_[np.ones(n),np.full(len(resources),-np.inf)],np.r_[np.ones(n),[cap[e] for e in resources]])
    setup=(time.perf_counter_ns()-t)/1e6;t=time.perf_counter_ns();sol=milp(costs,integrality=np.ones(len(cols)),bounds=Bounds(0,1),constraints=b,options={'mip_rel_gap':1e-9,'time_limit':30})
    solve=(time.perf_counter_ns()-t)/1e6
    if sol.status!=0:raise RuntimeError(f'No optimal solve: {sol.message}')
    assert greedy>=sol.fun-1e-6
    sel=sum(1 for x,(_,es) in zip(sol.x,cols) if x>.5 and es is not None)
    return dict(commodities=n,seed=seed,paths=len(cols)-n,variables=len(cols),constraints=A.shape[0],exact_objective=sol.fun,greedy_objective=greedy,gap_pct=100*(greedy-sol.fun)/max(1e-9,sol.fun),candidate_generation_ms=generation,milp_setup_ms=setup,milp_solve_ms=solve,milp_total_ms=setup+solve,greedy_runtime_ms=gtime,exact_selected=sel,greedy_selected=gselected,status=sol.status)
if __name__=='__main__':
    out=ROOT/'common_objective_results';out.mkdir(exist_ok=True);rows=[]
    for n in (16,32,48,64,80):
        for seed in (1,2):
            r=run(n,seed);rows.append(r);print(n,seed,r['gap_pct'],flush=True)
    df=pd.DataFrame(rows);df.to_csv(out/'run_summaries.csv',index=False);aggregate(df,['commodities'],[c for c in df.columns if c not in ('commodities','seed')]).to_csv(out/'aggregate.csv',index=False)
