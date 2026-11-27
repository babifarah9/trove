"""Full-arc robust open-loop allocation on scheduled temporal DAG."""
from collections import defaultdict
from pathlib import Path
import json,time,sys,platform
import numpy as np
import pandas as pd
from scipy.optimize import milp, Bounds, LinearConstraint
from scipy.sparse import coo_matrix
from legacy_environment import WalkerEnvironment, Link, generate_commodities
from trove_temporal import Burst, plan_paths, budget, weight
DROP=5000.
def adverse(g,sigma):
    out=[]
    for graph in g:
        r={}
        for e,l in graph.items():
            u=sigma*(1.35 if l.kind=='feeder' else 1.15 if l.kind=='access' else .75)
            r[e]=Link(l.delay_ms*(1+.45*u),l.capacity_mbps*(1-u),min(.35,l.loss_prob+.25*u),l.kind,l.distance_km)
        out.append(r)
    return out

def arcs_for(b,g,Q,blocked):
    if b.src in blocked or b.dst in blocked or b.volume>Q:return []
    frontier={b.src};layers=[]
    for t in range(b.release,b.deadline):
        a=[(t,u,u) for u in sorted(frontier)]+[(t,u,v) for (u,v),l in g[t].items() if u in frontier and v not in blocked and budget(l,30.)>=b.volume]
        layers.append(a);frontier={v for _,_,v in a if v!=b.dst}
    reachable={b.dst};out=[]
    for a in reversed(layers):
        good=[x for x in a if x[2] in reachable];out.extend(good);reachable={b.dst}|{u for _,u,_ in good}
    return sorted(out)
def cost(a,b,g):
    t,u,v=a;return 1. if u==v else weight(g[t][u,v],b.volume,30.)
def audit(paths,bs,g,Q,blocked):
    links=defaultdict(float);storage=defaultdict(float);obj=0.
    for b in bs:
        p=paths.get(b.bid)
        if p is None:obj+=DROP;continue
        assert p and b.src not in blocked and b.dst not in blocked
        t=b.release;u=b.src;storage[t,u]+=b.volume
        for a in p:
            s,v,w=a;assert s==t and v==u and w not in blocked and u!=b.dst and t<b.deadline
            if v!=w:
                assert (v,w) in g[t];links[t,v,w]+=b.volume
            obj+=cost(a,b,g);t+=1;u=w
            if u!=b.dst:storage[t,u]+=b.volume
        assert u==b.dst and t<=b.deadline
    assert all(v<=Q+1e-6 for v in storage.values())
    assert all(x<=budget(g[t][u,v],30.)+1e-6 for (t,u,v),x in links.items())
    return obj

def exact(bs,g,Q,blocked):
    start=time.perf_counter_ns();c=[];lo=[];hi=[];ii=[];jj=[];vv=[];shared=defaultdict(list);storage=defaultdict(list);ix={};drops={}
    def var(w):j=len(c);c.append(w);return j
    def row(items,l,h):
        i=len(lo);lo.append(l);hi.append(h)
        for j,v in items:ii.append(i);jj.append(j);vv.append(v)
    for b in bs:
        d=var(DROP);drops[b.bid]=d;node=defaultdict(list);sink=[(d,1)];node[b.release,b.src].append((d,1));ix[b.bid]={}
        for a in arcs_for(b,g,Q,blocked):
            t,u,v=a;j=var(cost(a,b,g));ix[b.bid][a]=j;node[t,u].append((j,1));storage[t,u].append((j,b.volume))
            if v==b.dst:sink.append((j,1))
            else:node[t+1,v].append((j,-1))
            if u!=v:shared[a].append((j,b.volume))
        for state,items in node.items():
            rhs=int(state==(b.release,b.src));row(items,rhs,rhs)
        row(sink,1,1)
    for (t,u,v),items in shared.items():row(items,0,budget(g[t][u,v],30.))
    for state,items in storage.items():row(items,0,Q)
    A=coo_matrix((vv,(ii,jj)),shape=(len(lo),len(c))).tocsc();sol=milp(c,integrality=np.ones(len(c)),bounds=Bounds(0,1),constraints=LinearConstraint(A,lo,hi),options={'mip_rel_gap':0.,'time_limit':20.})
    ms=(time.perf_counter_ns()-start)/1e6;assert sol.x is not None,sol.message
    x=np.rint(sol.x);assert np.max(np.abs(x-sol.x))<1e-5;assert np.all(A@x>=np.array(lo)-1e-6) and np.all(A@x<=np.array(hi)+1e-6)
    paths={}
    for b in bs:
        p=[a for a,j in ix[b.bid].items() if x[j]>.5]
        if x[drops[b.bid]]>.5:assert not p
        else:paths[b.bid]=p
    assert abs(audit(paths,bs,g,Q,blocked)-sol.fun)<1e-5
    return dict(objective=sol.fun,dual_bound=sol.mip_dual_bound,solver_gap=sol.mip_gap,status=sol.status,exact_ms=ms,admitted=len(paths),variables=len(c),constraints=len(lo),waits=sum(u==v for p in paths.values() for _,u,v in p)),paths

def cached(bs,g,Q,blocked,k=3):
    start=time.perf_counter_ns();opts={b.bid:[[(s.slot,s.u,s.v) for s in p.steps] for p in plan_paths(g,b,b.src,b.release,30.,k,blocked,Q)] for b in bs if b.volume<=Q};gen=(time.perf_counter_ns()-start)/1e6
    start=time.perf_counter_ns();paths={}
    for b in sorted(bs,key=lambda b:(-b.priority,b.deadline,b.bid)):
        for p in sorted(opts.get(b.bid,[]),key=lambda p:sum(cost(a,b,g) for a in p)):
            trial=paths|{b.bid:p}
            try:audit(trial,bs,g,Q,blocked)
            except AssertionError:continue
            paths=trial;break
    return dict(cache_objective=audit(paths,bs,g,Q,blocked),cache_admitted=len(paths),cache_gen_ms=gen,cache_select_ms=(time.perf_counter_ns()-start)/1e6)

def toy():
    l=Link(1.,1.,0.,'isl',1.);g=[{('s','a'):l},{('a','d'):l}];bs=[Burst(0,0,'s','d',0,2,1.),Burst(1,1,'s','d',0,2,1.)]
    for Q,n in [(1.,1),(2.,2)]:
        m,p=exact(bs,g,Q,frozenset());assert m['status']==0 and m['admitted']==n
    m,p=exact(bs[:1],[{}, {('s','d'):l}],1.,frozenset());assert m['admitted']==1 and m['waits']==1
    m,p=exact(bs,g,2.,frozenset({'d'}));assert m['admitted']==0
    # Flexible high-priority burst competes with strict-deadline burst for a scarce arc.
    small=Link(0.,1./30.,0.,'isl',1.);big=Link(0.,10.,0.,'isl',1.)
    g=[{('s','a'):small,('s','b'):big},{('a','d'):big,('b','c'):big},{('c','d'):big}]
    bs=[Burst(0,0,'s','d',0,3,1.,2),Burst(1,1,'s','d',0,2,1.,1)]
    m,p=exact(bs,g,2.,frozenset());c=cached(bs,g,2.,frozenset());assert m['admitted']==2 and c['cache_admitted']==1
    (Path(__file__).parent/'results'/'contention.json').write_text(json.dumps(dict(exact=m,cached=c,paths=p),indent=2))
    print('Five toy checks passed, including contention',flush=True)

def main():
    out=Path(__file__).parent/'results';out.mkdir(exist_ok=True);toy();rows=[];paths_all=[]
    for sats,planes,dev,gws in [(32,4,6,3),(48,6,8,4)]:
      for n in [8,16,24]:
       for seed in [1,2,3]:
        env=WalkerEnvironment(sats,planes,dev,gws,8,30.,550.,53.,0.,.2,seed);g=adverse([env.nominal[t] for t in range(8)],.2)
        rng=np.random.default_rng(seed+500);cs=generate_commodities(env,n,seed+100);bs=[]
        for c in cs:
            r=int(rng.integers(0,3));bs.append(Burst(c.cid,c.cid,c.src,c.dst,r,r+int(rng.integers(3,7)),float(rng.choice([120,240,360])),c.priority))
        Q=720.;blocked=frozenset({'G0'}) if seed==3 else frozenset();m,p=exact(bs,g,Q,blocked);c=cached(bs,g,Q,blocked)
        assert c['cache_objective']>=m['objective']-1e-5 or m['status']!=0
        row=dict(satellites=sats,demands=n,seed=seed,**m,**c,cache_gap_pct=100*(c['cache_objective']-m['objective'])/m['objective']);rows.append(row);paths_all.append(dict(satellites=sats,demands=n,seed=seed,bursts=[vars(b) for b in bs],blocked=list(blocked),paths=p));print(row,flush=True)
        pd.DataFrame(rows).to_csv(out/'runs.csv',index=False);(out/'paths.json').write_text(json.dumps(paths_all,indent=2))
    pd.DataFrame(rows).groupby(['satellites','demands']).mean(numeric_only=True).to_csv(out/'aggregate.csv');(out/'environment.json').write_text(json.dumps(dict(python=sys.version,platform=platform.platform(),numpy=np.__version__),indent=2))
if __name__=='__main__':main()
