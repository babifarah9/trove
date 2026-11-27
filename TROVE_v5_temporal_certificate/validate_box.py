"""Replay saved optimal schedules on independently sampled interior box points."""
from pathlib import Path
import json, csv
import numpy as np
from temporal_certificate import adverse,audit,Burst,WalkerEnvironment,Link

def main():
    out=Path(__file__).parent/'results';cases=json.loads((out/'paths.json').read_text());rows=[]
    for c in cases:
        n=c['satellites'];seed=c['seed'];planes,dev,gws=(4,6,3) if n==32 else (6,8,4)
        env=WalkerEnvironment(n,planes,dev,gws,8,30.,550.,53.,0.,.2,seed);nom=[env.nominal[t] for t in range(8)];bad=adverse(nom,.2);bs=[Burst(**b) for b in c['bursts']];paths={int(k):v for k,v in c['paths'].items()};block=frozenset(c['blocked']);bound=audit(paths,bs,bad,720.,block);rng=np.random.default_rng(seed*1000+c['demands']+n)
        for i in range(20):
            graphs=[]
            for gn,gb in zip(nom,bad):
                graph={}
                for e,l in gn.items():
                    a=gb[e];r=rng.random(3);graph[e]=Link(l.delay_ms+r[0]*(a.delay_ms-l.delay_ms),l.capacity_mbps+r[1]*(a.capacity_mbps-l.capacity_mbps),l.loss_prob+r[2]*(a.loss_prob-l.loss_prob),l.kind,l.distance_km)
                graphs.append(graph)
            obj=audit(paths,bs,graphs,720.,block);assert obj<=bound+1e-6
            rows.append(dict(satellites=n,demands=c['demands'],seed=seed,trial=i,objective=obj,adverse_bound=bound,feasible=1))
    with (out/'box_replay.csv').open('w') as f:w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    print(f'{len(rows)} interior box realizations passed feasibility and objective-bound checks')
if __name__=='__main__':main()
