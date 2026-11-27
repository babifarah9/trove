"""Static robust joint allocation, all permitted arcs, no path truncation.
Bounds describe a declared rectangular set, not a calibrated outage model."""
import time, json, platform, sys
from pathlib import Path
from collections import defaultdict
import numpy as np
import pandas as pd
import scipy
from scipy.optimize import milp, Bounds, LinearConstraint
from scipy.sparse import coo_matrix
from legacy_environment import WalkerEnvironment, generate_commodities, Link, Commodity
from trove_v2 import Policy, cost, candidates, verify
DROP=5000.

def adverse(nom,sigma):
    out={}
    for e,l in nom.items():
        u=sigma*(1.35 if l.kind=='feeder' else 1.15 if l.kind=='access' else .75)
        out[e]=Link(l.delay_ms*(1+.45*u), l.capacity_mbps*(1-u),min(.35,l.loss_prob+.25*u),l.kind,l.distance_km)
    return out

def build_solve(graph,comm,policy):
    start=time.perf_counter_ns(); cap={e:l.capacity_mbps for e,l in graph.items()}; n=len(comm)
    costs=[]; meta=[]; rows=[]; cols=[]; vals=[]; low=[]; high=[]
    def row(items,lo,hi):
        i=len(low);low.append(lo);high.append(hi)
        for j,v in items:rows.append(i);cols.append(j);vals.append(v)
    shared=defaultdict(list); var_by_c={}; drops={}
    for c in comm:
        edges={e:l for e,l in graph.items() if policy.allows(*e) and cap[e]>=c.rate_mbps and l.delay_ms<=c.max_delay_ms}
        # Remove arcs outside source-reachable / destination-co-reachable sets.
        def reach(src,rev=False):
            adj=defaultdict(list)
            for u,v in edges:adj[v if rev else u].append(u if rev else v)
            seen={src};stack=[src]
            while stack:
                for v in adj[stack.pop()]:
                    if v not in seen:seen.add(v);stack.append(v)
            return seen
        f=reach(c.src);b=reach(c.dst,True); edges={e:l for e,l in edges.items() if e[0] in f and e[1] in b}
        j=len(costs);drops[c.cid]=j;costs.append(DROP);meta.append((c.cid,None)); ix={}; node=defaultdict(list)
        for e,l in edges.items():
            k=len(costs);ix[e]=k;costs.append(cost(l,c.rate_mbps,cap[e],e,set(),0));meta.append((c.cid,e));node[e[0]].append((k,1));node[e[1]].append((k,-1));shared[e].append((k,c.rate_mbps))
        node[c.src].append((j,1));node[c.dst].append((j,-1))
        for v,items in node.items():row(items,1 if v==c.src else -1 if v==c.dst else 0,1 if v==c.src else -1 if v==c.dst else 0)
        row([(k,edges[e].delay_ms) for e,k in ix.items()],0,c.max_delay_ms)
        row([(k,1) for k in ix.values()],0,policy.max_hops)
        var_by_c[c.cid]=ix
    for e,items in shared.items():row(items,0,cap[e])
    A=coo_matrix((vals,(rows,cols)),shape=(len(low),len(costs))).tocsc(); lc=LinearConstraint(A,low,high)
    sol=milp(costs,integrality=np.ones(len(costs)),bounds=Bounds(0,1),constraints=lc,options={'mip_rel_gap':0.,'time_limit':15.})
    ms=(time.perf_counter_ns()-start)/1e6
    assert sol.x is not None,sol.message
    x=np.rint(sol.x);assert np.max(np.abs(x-sol.x))<1e-5
    assert np.all(A@x>=np.array(low)-1e-6) and np.all(A@x<=np.array(high)+1e-6)
    paths={};res=cap.copy()
    for c in comm:
        used={e for e,j in var_by_c[c.cid].items() if x[j]>.5}
        if x[drops[c.cid]]>.5:assert not used;continue
        p=[];u=c.src
        while u!=c.dst:
            es=[e for e in used if e[0]==u];assert len(es)==1; e=es[0];used.remove(e);p.append(e);u=e[1]
        assert not used; assert verify(p,graph,res,c,policy) is not None
        for e in p:res[e]-=c.rate_mbps
        paths[c.cid]=p
    assert abs(np.dot(costs,x)-sol.fun)<1e-5
    return dict(objective=sol.fun,dual_bound=sol.mip_dual_bound,solver_gap=sol.mip_gap,status=sol.status,global_ms=ms,admitted=len(paths),variables=len(costs),constraints=len(low)),paths

def cached(graph,comm,policy,k=3):
    cap={e:l.capacity_mbps for e,l in graph.items()};start=time.perf_counter_ns();opts={c.cid:[(sum(cost(graph[e],c.rate_mbps,cap[e],e,set(),0) for e in p),p) for p in candidates(graph,cap,c,policy,set(),0,k)] for c in comm}; gen=(time.perf_counter_ns()-start)/1e6
    start=time.perf_counter_ns();res=cap.copy();obj=0.;n=0
    for c in sorted(comm,key=lambda c:(-c.priority,c.cid)):
        eligible=[(w,p) for w,p in opts[c.cid] if verify(p,graph,res,c,policy) is not None and w<=DROP]
        if not eligible:obj+=DROP;continue
        w,p=min(eligible);obj+=w;n+=1
        for e in p:res[e]-=c.rate_mbps
    return dict(cache_objective=obj,cache_admitted=n,cache_gen_ms=gen,cache_select_ms=(time.perf_counter_ns()-start)/1e6)

def toy():
    l=lambda c,d:Link(d,c,0.,'isl',0.)
    graph={('s','a'):l(1,1),('a','t'):l(1,1),('s','b'):l(1,3),('b','t'):l(1,3)}
    comm=[Commodity(0,'s','t',1,10),Commodity(1,'s','t',1,2)]
    m,p=build_solve(graph,comm,Policy()); assert m['status']==0 and m['admitted']==2 and p[0][0]==('s','b') and p[1][0]==('s','a');print('Toy constrained optimum independently checked',m['objective'])

def main():
    toy(); rows=[];out=Path(__file__).parent; cert=[]
    for sats,planes,dev,gws in [(32,4,6,3),(48,6,8,4)]:
        for n in (10,20,40):
            for seed in (1,2,3):
                env=WalkerEnvironment(sats,planes,dev,gws,1,30.,550.,53.,0.,.2,seed);comm=generate_commodities(env,n,seed+100);g=adverse(env.nominal[0],.2);policy=Policy(frozenset({'G0'})) if seed==3 else Policy();m,p=build_solve(g,comm,policy);c=cached(g,comm,policy)
                assert c['cache_objective']>=m['objective']-1e-5 or m['status']!=0
                row=dict(satellites=sats,demands=n,seed=seed,**m,**c,cache_gap_pct=100*(c['cache_objective']-m['objective'])/m['objective']);rows.append(row);cert.append(dict(satellites=sats,demands=n,seed=seed,paths=p));print(row,flush=True)
    df=pd.DataFrame(rows);df.to_csv(out/'robust_runs.csv',index=False);df.groupby(['satellites','demands']).mean(numeric_only=True).to_csv(out/'robust_aggregate.csv');(out/'selected_paths.json').write_text(json.dumps(cert));(out/'environment.json').write_text(json.dumps({'python':sys.version,'platform':platform.platform(),'numpy':np.__version__,'scipy':scipy.__version__,'cpu':next((l.split(':',1)[1].strip() for l in Path('/proc/cpuinfo').read_text().splitlines() if l.startswith('model name')),'unknown')},indent=2))
if __name__=='__main__':main()
