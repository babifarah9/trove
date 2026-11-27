"""Causal slot-boundary store-and-forward extension. One hop or wait per slot."""
from dataclasses import dataclass
from collections import defaultdict
import time
@dataclass(frozen=True)
class Burst:
    bid:int; cid:int; src:str; dst:str; release:int; deadline:int; volume:float; priority:int=1
@dataclass(frozen=True)
class Step:
    slot:int; u:str; v:str
@dataclass(frozen=True)
class Plan:
    steps:tuple; costs:tuple

def budget(link,seconds):
    return max(0.,link.capacity_mbps*(seconds-link.delay_ms/1000.))
def weight(link,volume,seconds):
    return 1.+2*link.loss_prob+.1*volume/max(budget(link,seconds),1e-9)
def allows(u,v,blocked):return u not in blocked and v not in blocked

def plan_paths(graphs,b,node,start,seconds,k,blocked,buffer,first_graph=None,first_res=None):
    """DAG shortest paths with diversity penalties; only current observation is optional."""
    stop=min(b.deadline,len(graphs)); pen=defaultdict(float); out=[]; adj={}
    if node==b.dst or start>=stop or not allows(node,b.dst,blocked):return ()
    for t in range(start,stop):
        g=first_graph if t==start and first_graph is not None else graphs[t]; a=defaultdict(list)
        for (u,v),l in g.items():
            cap=first_res.get((u,v),0.) if t==start and first_res is not None else budget(l,seconds)
            if allows(u,v,blocked) and cap+1e-9>=b.volume and (v==b.dst or b.volume<=buffer):a[u].append((v,weight(l,b.volume,seconds)))
        adj[t]=a
    for _ in range(k+4):
        layer={node:(0.,(),())}; best=None
        for t in range(start,stop):
            nxt={}
            for u,(cost,steps,cs) in layer.items():
                opts=list(adj[t].get(u,()))
                if b.volume<=buffer and allows(u,u,blocked):opts.append((u,1.))
                for v,w in opts:
                    s=Step(t,u,v); val=cost+w+pen[s]; item=(val,steps+(s,),cs+(w,))
                    if v==b.dst:
                        if best is None or val<best[0]:best=item
                    elif v not in nxt or val<nxt[v][0]:nxt[v]=item
            layer=nxt
            if not layer:break
        if best is None:break
        _,steps,cs=best
        if all(p.steps!=steps for p in out):out.append(Plan(steps,cs))
        if len(out)>=k:break
        for s in steps:pen[s]+=.65
    return tuple(out)

def admissible(s,b,node,t,graph,res,nxt,buffer,blocked):
    if s.slot!=t or s.u!=node or t+1>b.deadline or not allows(s.u,s.v,blocked):return False
    if s.v!=b.dst and (t+1>=b.deadline or nxt.get(s.v,0.)+b.volume>buffer+1e-9):return False
    if s.u!=s.v and ((s.u,s.v) not in graph or res.get((s.u,s.v),0.)+1e-9<b.volume):return False
    return True

def choose(paths,b,node,t,graph,res,nxt,buffer,blocked,seconds):
    best=None
    for p in paths:
        for i,s in enumerate(p.steps):
            if s.slot!=t or s.u!=node or not admissible(s,b,node,t,graph,res,nxt,buffer,blocked):continue
            w=1. if s.u==s.v else weight(graph[s.u,s.v],b.volume,seconds)
            val=w+sum(p.costs[i+1:])
            if best is None or val<best[0]:best=(val,s)
    return None if best is None else best[1]

def execute(s,b,node,t,graph,res,nxt,buffer,blocked):
    if not admissible(s,b,node,t,graph,res,nxt,buffer,blocked):return False
    if s.u!=s.v:res[s.u,s.v]-=b.volume
    if s.v!=b.dst:nxt[s.v]=nxt.get(s.v,0.)+b.volume
    return True

def run(env,bursts,alg,k=3,refresh=3,buffer=60.,blocked=frozenset()):
    assert k>0 and refresh>0 and buffer>0
    seconds=env.slot_seconds; nominal=[env.nominal[t] for t in range(env.slots)]
    robust=[{e:env.robust_link(e,t) for e in nominal[t]} for t in range(env.slots)]
    arrivals=defaultdict(list)
    for b in bursts:arrivals[b.release].append(b)
    cache={}; active={}; records={b.bid:dict(bid=b.bid,cid=b.cid,release=b.release,deadline=b.deadline,volume=b.volume,delivered=0,finish=None,reason='',hops=0,waits=0,cache_misses=0,decision_ms=0.,path=b.src) for b in bursts}
    events=[]; plans=[]; cached=alg in ('N-Cache','R-Cache','TROVE-TE'); forecast=nominal if alg=='N-Cache' else robust
    for t in range(env.slots):
        occ=defaultdict(float)
        for b,node in active.values():occ[node]+=b.volume
        for b in sorted(arrivals[t],key=lambda x:(-x.priority,x.bid)):
            if occ[b.src]+b.volume<=buffer+1e-9 and allows(b.src,b.dst,blocked):active[b.bid]=(b,b.src);occ[b.src]+=b.volume
            else:records[b.bid].update(reason='ingress_buffer_or_policy',finish=t)
        if cached and t%refresh==0:
            begin=time.perf_counter_ns();cache={}
            for b,node in active.values():cache[b.bid]=plan_paths(forecast,b,node,t,seconds,k if alg=='TROVE-TE' else 1,blocked,buffer)
            for f in range(t+1,min(t+refresh,env.slots)):
                for b in arrivals[f]:cache[b.bid]=plan_paths(forecast,b,b.src,f,seconds,k if alg=='TROVE-TE' else 1,blocked,buffer)
            plans.append(dict(slot=t,ms=(time.perf_counter_ns()-begin)/1e6,entries=len(cache),paths=sum(map(len,cache.values()))))
        graph=env.realized[t];res={e:budget(l,seconds) for e,l in graph.items()};nxt={};pending={}
        for bid,(b,node) in sorted(active.items(),key=lambda item:(-item[1][0].priority,item[1][0].deadline,item[0])):
            rec=records[bid];begin=time.perf_counter_ns()
            if cached:paths=cache.get(bid,())
            elif alg=='Reactive':paths=plan_paths([graph]*env.slots,b,node,t,seconds,1,blocked,buffer,graph,res)
            elif alg=='Predictive-Replan':paths=plan_paths(nominal,b,node,t,seconds,1,blocked,buffer,graph,res)
            else:raise ValueError(alg)
            s=choose(paths,b,node,t,graph,res,nxt,buffer,blocked,seconds);fallback=s is None
            if fallback:rec['cache_misses']+=int(cached);s=Step(t,node,node)
            if execute(s,b,node,t,graph,res,nxt,buffer,blocked):
                rec['hops']+=int(s.u!=s.v);rec['waits']+=int(s.u==s.v);rec['path']+='>'+s.v
                if s.v==b.dst:rec.update(delivered=1,finish=t+1,reason='delivered')
                else:pending[bid]=(b,s.v)
                events.append(dict(bid=bid,slot=t,u=s.u,v=s.v,volume=b.volume,fallback=int(fallback),residual_mbit=res.get((s.u,s.v)),next_buffer_mbit=nxt.get(s.v,0.)))
            else:rec.update(reason='no_feasible_action',finish=t)
            rec['decision_ms']+=(time.perf_counter_ns()-begin)/1e6
        assert all(v>=-1e-8 for v in res.values()) and all(v<=buffer+1e-8 for v in nxt.values())
        active=pending
    for bid in active:records[bid].update(reason='horizon_end',finish=env.slots)
    for r in records.values():
        assert r['finish'] is not None and (not r['delivered'] or r['finish']<=r['deadline'])
        r['delay_s']=(r['finish']-r['release'])*seconds if r['delivered'] else None
    return list(records.values()),events,plans
