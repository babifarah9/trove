"""Exact finite-scenario minimax routing with observed current graph and nonanticipativity.
Two unit bursts, common source and destination, one action per slot, shared integer
capacity and buffer limits. All arrive at t=0, same deadline H. Drop penalty 100.
"""
from functools import lru_cache
from itertools import product
from collections import Counter
from pathlib import Path
import json
DROP=100
D='d';X='DROP';S='s';Q=2

def freeze(edges):return tuple(sorted((u,v,c) for (u,v),c in edges.items()))
def solve(scenarios, M=2, Q=Q):
    H=len(scenarios[0]); policy={}
    @lru_cache(None)
    def V(t, pos, ids):
        if t==H:return DROP*sum(u not in (D,X) for u in pos)
        # Nature reveals the current graph, not the future scenario ID.
        groups={}
        for i in ids:groups.setdefault(scenarios[i][t],[]).append(i)
        worst=0
        for obs,group in groups.items():
            caps={(u,v):c for u,v,c in obs};opts=[]
            for u in pos:
                opts.append([u] if u in (D,X) else [X,u]+sorted(v for a,v in caps if a==u))
            best=float('inf');choice=None
            for nxt in product(*opts):
                used=Counter((u,v) for u,v in zip(pos,nxt) if u not in (D,X) and v not in (X,u));stored=Counter(v for v in nxt if v not in (D,X))
                if any(n>caps[e] for e,n in used.items()) or any(n>Q for n in stored.values()):continue
                val=sum(DROP if v==X else 1 for u,v in zip(pos,nxt) if u not in (D,X))+V(t+1,nxt,tuple(group))
                if val<best:best=val;choice=nxt
            assert choice is not None
            policy[t,pos,tuple(group)]=choice;worst=max(worst,best)
        return worst
    assert M<=Q
    objective=V(0,(S,)*M,tuple(range(len(scenarios))));traces=[]
    for i,scenario in enumerate(scenarios):
        ids=tuple(range(len(scenarios)));pos=(S,)*M;trace=[pos];cost=0
        for t,obs in enumerate(scenario):
            ids=tuple(j for j in ids if scenarios[j][t]==obs);nxt=policy[t,pos,ids]
            cost+=sum(DROP if v==X else 1 for u,v in zip(pos,nxt) if u not in (D,X));trace.append(nxt);pos=nxt
        cost+=DROP*sum(u not in (D,X) for u in pos);traces.append(dict(scenario=i,states=trace,delivered=pos.count(D),objective=cost))
    assert max(x['objective'] for x in traces)==objective
    return dict(worst_objective=objective,guaranteed_delivered=min(x['delivered'] for x in traces),states_explored=V.cache_info().currsize,traces=traces)

def intersection(scenarios):
    common=[]
    for t in range(len(scenarios[0])):
        gs=[{(u,v):c for u,v,c in s[t]} for s in scenarios];edges=set(gs[0]).intersection(*(set(g) for g in gs[1:]));common.append(freeze({e:min(g[e] for g in gs) for e in edges}))
    return [tuple(common)]

def main():
    z=freeze({});a=freeze({('s','a'):2});b=freeze({('s','b'):2});both=freeze({('s','a'):2,('s','b'):2});ad=freeze({('a','d'):2});bd=freeze({('b','d'):2})
    cases={'early_observed':[(z,a,ad),(z,b,bd)],'late_observed':[(z,both,ad),(z,both,bd)],'both_paths_can_fail':[(z,a,ad),(z,b,bd),(z,z,z)]}
    out={}
    for name,sc in cases.items():out[name]={'adaptive':solve(sc),'static':solve(intersection(sc))}
    assert out['early_observed']['adaptive']['guaranteed_delivered']==2 and out['early_observed']['static']['guaranteed_delivered']==0
    assert out['late_observed']['adaptive']['guaranteed_delivered']==1
    assert out['both_paths_can_fail']['adaptive']['guaranteed_delivered']==0
    p=Path(__file__).parent/'results'/'adaptive.json';p.write_text(json.dumps(out,indent=2));print(json.dumps({k:{m:{j:v for j,v in r.items() if j!='traces'} for m,r in x.items()} for k,x in out.items()},indent=2))
if __name__=='__main__':main()
