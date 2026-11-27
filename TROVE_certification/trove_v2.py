"""Causal sub-slot route-library prototype. Legacy orbit model; new routing engine."""
from dataclasses import dataclass
from collections import defaultdict
from itertools import count
import heapq,time

@dataclass(frozen=True)
class Policy:
    forbidden_nodes: frozenset=frozenset()
    forbidden_edges: frozenset=frozenset()
    max_hops: int=12
    def allows(self,u,v):return u not in self.forbidden_nodes and v not in self.forbidden_nodes and (u,v) not in self.forbidden_edges

def cost(link,rate,cap,edge,prev,eta):
    return link.delay_ms+75*link.loss_prob+12*rate/max(cap,1e-9)+eta*bool(prev and edge not in prev)

def search(graph,cap,c,policy,prev,eta,penalty=None):
    """Minimum additive-cost simple path, subject to deadline and hop limit.
    Walk labels use cost, delay and hop-count dominance; strictly positive
    edge costs imply a minimum-cost feasible walk is simple. Worst case exponential."""
    penalty=penalty or {};adj=defaultdict(list)
    for (u,v),l in graph.items():
        if cap.get((u,v),0)+1e-9>=c.rate_mbps and policy.allows(u,v):
            adj[u].append((v,l,cost(l,c.rate_mbps,cap[(u,v)],(u,v),prev,eta)+penalty.get((u,v),0)))
    if c.src in policy.forbidden_nodes or c.dst in policy.forbidden_nodes:return None
    seq=count(); labels=defaultdict(list);labels[c.src].append((0.,0.,0));heap=[(0.,next(seq),0.,(c.src,))]
    while heap:
        w,_,d,nodes=heapq.heappop(heap);u=nodes[-1];h=len(nodes)-1
        if (w,d,h) not in labels[u]:continue
        if u==c.dst:
            assert len(set(nodes))==len(nodes), "Positive-cost optimum must be simple"
            return tuple(zip(nodes,nodes[1:]))
        if h>=policy.max_hops:continue
        for v,l,x in adj[u]:
            nd=d+l.delay_ms;nw=w+x;nh=h+1
            if nd>c.max_delay_ms+1e-9:continue
            old=labels[v]
            if any(a<=nw and b<=nd and j<=nh for a,b,j in old):continue
            labels[v]=[(a,b,j) for a,b,j in old if not(nw<=a and nd<=b and nh<=j)]
            labels[v].append((nw,nd,nh));heapq.heappush(heap,(nw,next(seq),nd,nodes+(v,)))
    return None

def candidates(graph,cap,c,policy,prev,eta,k):
    paths=[];pen=defaultdict(float)
    for _ in range(k+2):
        p=search(graph,cap,c,policy,prev,eta,pen)
        if p is None:break
        if p not in paths:paths.append(p)
        if len(paths)>=k:break
        for e in p:pen[e]+=4.
    return tuple(paths)

def verify(path,graph,residual,c,policy):
    if not path or len(path)>policy.max_hops:return None
    node=c.src;seen={node};delay=0.
    for u,v in path:
        if u!=node or v in seen or not policy.allows(u,v):return None
        l=graph.get((u,v))
        if l is None or residual.get((u,v),0)+1e-9<c.rate_mbps:return None
        delay+=l.delay_ms;seen.add(v);node=v
    return delay if node==c.dst and delay<=c.max_delay_ms+1e-9 else None

def choose(paths,graph,residual,c,policy,prev,eta):
    best=None
    for p in paths:
        d=verify(p,graph,residual,c,policy)
        if d is None:continue
        score=sum(cost(graph[e],c.rate_mbps,residual[e],e,prev,eta) for e in p)
        if best is None or score<best[0]:best=(score,p,d)
    return best

def commit(path,graph,residual,c,policy):
    d=verify(path,graph,residual,c,policy)
    if d is None:return None
    for e in path:residual[e]-=c.rate_mbps
    assert all(residual[e]>=-1e-8 for e in path)
    return d

class RouteLibrary:
    def __init__(self,r,k,robust,eta):
        assert r>=1 and k>=1
        self.r=r;self.k=k;self.robust=robust;self.eta=eta;self.entries={};self.expiry=0
    def refresh(self,env,start,comm,prev,policy):
        self.entries={};self.expiry=min(env.slots,start+self.r)
        for slot in range(start,self.expiry):
            graph={e:env.robust_link(e,slot) if self.robust else l for e,l in env.nominal[slot].items()};graph={e:l for e,l in graph.items() if l is not None};cap={e:l.capacity_mbps for e,l in graph.items()}
            for c in comm:self.entries[slot,c.cid]=candidates(graph,cap,c,policy,prev[c.cid],self.eta,self.k)
    def lookup(self,slot,cid):return self.entries.get((slot,cid),())

def run(env,comm,alg,r=3,k=3,eta=4.,policy=Policy()):
    cached=alg in ('N-Cache','R-Cache','TROVE-v2');weight=eta if alg in ('SSP-stable','R-Cache','TROVE-v2') else 0.
    lib=RouteLibrary(r,k if alg=='TROVE-v2' else 1,alg!='N-Cache',weight) if cached else None
    prev={c.cid:frozenset() for c in comm};rows=[];refresh=[];order=sorted(comm,key=lambda c:(-c.priority,c.cid))
    for slot in range(env.slots):
        if cached and slot>=lib.expiry:
            t=time.perf_counter_ns();lib.refresh(env,slot,comm,prev,policy);ms=(time.perf_counter_ns()-t)/1e6
            refresh.append(dict(slot=slot,planning_ms=ms,entries=len(lib.entries),routes=sum(map(len,lib.entries.values())),covered_bursts=(lib.expiry-slot)*len(comm)))
        graph=env.realized[slot];res={e:l.capacity_mbps for e,l in graph.items()}
        for c in order:
            t=time.perf_counter_ns();old=prev[c.cid]
            paths=lib.lookup(slot,c.cid) if cached else (() if (p:=search(graph,res,c,policy,old,weight)) is None else (p,))
            best=choose(paths,graph,res,c,policy,old,weight);d=None;churn=0;route=''
            if best:
                _,p,_=best;d=commit(p,graph,res,c,policy);assert d is not None
                now=frozenset(p);churn=len(old^now) if old else 0;prev[c.cid]=now;route='->'.join([c.src]+[v for u,v in p])
            elapsed=(time.perf_counter_ns()-t)/1e6
            rows.append(dict(slot=slot,cid=c.cid,admitted=int(d is not None),delay_ms=d,churn_edges=churn,decision_ms=elapsed,options=len(paths),route=route,deadline_ms=c.max_delay_ms,rate_mbps=c.rate_mbps))
        assert all(x>=-1e-8 for x in res.values())
    return rows,refresh
