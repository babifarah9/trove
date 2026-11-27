"""Fixed-cost route selection benchmark on v2 cache; not historical MILP replication."""
import time
from pathlib import Path
import numpy as np,pandas as pd
from scipy.optimize import milp,Bounds,LinearConstraint
from scipy.sparse import csr_matrix
from legacy_environment import WalkerEnvironment,generate_commodities
from trove_v2 import RouteLibrary,Policy,verify,cost
DROP=5000.
def run(n,seed):
    env=WalkerEnvironment(48,6,8,4,6,30.,550.,53.,0.,.15,seed);comm=generate_commodities(env,n,seed+100);policy=Policy();previous={c.cid:set() for c in comm}
    t=time.perf_counter_ns();lib=RouteLibrary(1,4,True,4.);lib.refresh(env,0,comm,previous,policy);generation=(time.perf_counter_ns()-t)/1e6
    graph=env.realized[0];cap={e:l.capacity_mbps for e,l in graph.items()};rates={c.cid:c.rate_mbps for c in comm}
    t=time.perf_counter_ns();opts={c.cid:[(sum(cost(graph[e],c.rate_mbps,cap[e],e,set(),4.) for e in p),p) for p in lib.lookup(0,c.cid) if verify(p,graph,cap,c,policy) is not None] for c in comm};filter_ms=(time.perf_counter_ns()-t)/1e6
    t=time.perf_counter_ns();res=cap.copy();obj=0.;sel=0
    for c in sorted(comm,key=lambda c:(-c.priority,c.cid)):
        valid=[(w,p) for w,p in opts[c.cid] if all(res[e]+1e-9>=c.rate_mbps for e in p)]
        if not valid:obj+=DROP;continue
        w,p=min(valid,key=lambda x:x[0]);obj+=w;sel+=1
        for e in p:res[e]-=c.rate_mbps
    greedy_ms=(time.perf_counter_ns()-t)/1e6;assert min(res.values())>=-1e-8
    t=time.perf_counter_ns();cols=[];weights=[]
    for c in comm:
        for w,p in opts[c.cid]:cols.append((c.cid,p));weights.append(w)
        cols.append((c.cid,None));weights.append(DROP)
    resources=sorted({e for _,p in cols if p for e in p});ri={e:n+i for i,e in enumerate(resources)};rows=[];js=[];vals=[]
    for j,(cid,p) in enumerate(cols):
        rows.append(cid);js.append(j);vals.append(1.)
        if p:
            for e in p:rows.append(ri[e]);js.append(j);vals.append(rates[cid])
    A=csr_matrix((vals,(rows,js)),shape=(n+len(resources),len(cols)));lc=LinearConstraint(A,np.r_[np.ones(n),np.full(len(resources),-np.inf)],np.r_[np.ones(n),[cap[e] for e in resources]])
    sol=milp(weights,integrality=np.ones(len(cols)),bounds=Bounds(0,1),constraints=lc,options={'mip_rel_gap':1e-9,'time_limit':30});exact_ms=(time.perf_counter_ns()-t)/1e6
    assert sol.status==0,sol.message;assert obj>=sol.fun-1e-6;assert np.max(A@sol.x-lc.ub)<1e-6
    selected=sum(x>.5 and p is not None for x,(_,p) in zip(sol.x,cols))
    return dict(commodities=n,seed=seed,feasible_paths=len(cols)-n,route_generation_ms=generation,common_filter_ms=filter_ms,greedy_select_ms=greedy_ms,milp_build_solve_ms=exact_ms,greedy_total_ms=filter_ms+greedy_ms,milp_total_ms=filter_ms+exact_ms,greedy_objective=obj,milp_objective=sol.fun,gap_pct=100*(obj-sol.fun)/max(1e-9,sol.fun),greedy_selected=sel,milp_selected=selected,solver_status=sol.status)
if __name__=='__main__':
    rows=[run(n,s) for n in (16,32,48,64,80) for s in (1,2)];df=pd.DataFrame(rows);out=Path('results');out.mkdir(exist_ok=True);df.to_csv(out/'milp_runs.csv',index=False);a=df.groupby('commodities').mean(numeric_only=True).drop(columns='seed');a.to_csv(out/'milp_aggregate.csv');print(a.round(4).to_string())
