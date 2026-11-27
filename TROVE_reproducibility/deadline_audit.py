"""Diagnostic variant, not the historical simulator: compare strict sub-slot deadlines.
All workloads have deadlines < topology slot length. A next-slot wait cannot meet
those deadlines. Filter candidate routes on realized deadline and capacity; no
future realized link state is needed. No claims of deployed forwarding or policy.
"""
import sys,math,time
from pathlib import Path
from collections import Counter
from dataclasses import asdict
import pandas as pd
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'original'))
import ntn_routing_experiments as s
from run_reproduction import aggregate,METRICS
old_score=s.score_candidate

def feasible(env,c,p,residual):
    delay=p.waiting_slots*env.slot_seconds*1000
    for es,count in Counter(p.edge_slots).items():
        u,v,k=es;link=env.realized[k].get((u,v))
        if link is None or residual.get(es,0)+1e-9 < count*c.rate_mbps:return False,delay
        delay+=count*link.delay_ms
    return delay<=c.max_delay_ms,delay

def score(env,c,p,residual,previous,eta):
    ok,_=feasible(env,c,p,residual)
    return old_score(env,c,p,residual,previous,eta) if ok else float('inf')

def reserve(env,c,p,residual):
    ok,delay=feasible(env,c,p,residual)
    if not ok:return False,delay,1
    for es in p.edge_slots:residual[es]-=c.rate_mbps
    return True,delay,0

def main():
    s.score_candidate=score;s.check_and_reserve=reserve
    rows=[];packets=[]
    for seed in range(1,6):
        env=s.WalkerEnvironment(32,4,6,3,14,30.,550.,53.,0.,.2,seed)
        comm=s.generate_commodities(env,10,seed+100)
        for alg in ('SSP','N-TE','R-TE','TROVE'):
            p,r=s.simulate_algorithm(env,comm,alg,1,12,3,4.)
            rows.append(asdict(r));packets.extend(asdict(x) for x in p)
        print('DEADLINE AUDIT seed',seed,flush=True)
    out=ROOT/'deadline_audit_results';out.mkdir(exist_ok=True)
    df=pd.DataFrame(rows);df.to_csv(out/'run_summaries.csv',index=False);pd.DataFrame(packets).to_csv(out/'packet_results.csv',index=False)
    aggregate(df,['algorithm','sigma'],METRICS).to_csv(out/'aggregate.csv',index=False)
if __name__=='__main__':main()
