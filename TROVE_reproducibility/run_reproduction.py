"""New driver for recovered historical simulator. MILP proxy is not historical."""
import sys,time,json,platform,hashlib,argparse
from pathlib import Path
from dataclasses import asdict
from concurrent.futures import ProcessPoolExecutor,as_completed
import numpy as np,pandas as pd,scipy,psutil
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'original'))
import ntn_routing_experiments as sim
METRICS=['success_rate','violation_rate','mean_delay_ms','p95_delay_ms','mean_churn_edges','mean_planning_ms','p95_planning_ms','mean_dispatch_ms','p99_dispatch_ms','peak_memory_mb']
GROUPS={'uncertainty':['algorithm','sigma'],'eta':['eta'],'route_set':['k_candidates'],'scale':['algorithm','satellites','commodities']}
def tasks():
    base=(32,4,6,3,10,14)
    for sigma in (0,.1,.2,.3):
        for seed in range(1,6): yield ('uncertainty',base,sigma,seed,4,3,('SSP','N-TE','R-TE','TROVE'))
    for eta in (0,1,2,4,8,16):
        for seed in range(1,4): yield ('eta',base,.2,seed,eta,3,('TROVE',))
    for k in (1,2,3,5):
        for seed in range(1,4): yield ('route_set',base,.2,seed,4,k,('TROVE',))
    for cfg in [(8,2,4,2,4,8),(16,4,6,2,6,10),(24,4,6,3,8,12),(32,4,6,3,10,14),(48,6,8,4,12,16)]:
        for seed in (1,2): yield ('scale',cfg,.2,seed,4,3,('SSP','N-TE','TROVE'))
    for n in (16,32,48,64,80):
        for seed in (1,2): yield ('milp_proxy',(48,6,8,4,n,6),.15,seed,4,4,())
def run(task):
    exp,cfg,sigma,seed,eta,k,algs=task
    sats,planes,devices,gws,n,slots=cfg
    env=sim.WalkerEnvironment(sats,planes,devices,gws,slots,30.,550.,53.,0.,sigma,seed)
    comm=sim.generate_commodities(env,n,seed+100)
    if exp=='milp_proxy':
        router=sim.Router(env,3,12); residual=sim.init_residual(env,True,False)
        t=time.perf_counter_ns(); candidates={c.cid:router.candidate_paths(c,0,residual,k,True,set(),eta) for c in comm}; gen=(time.perf_counter_ns()-t)/1e6
        previous={c.cid:set() for c in comm}
        g=sim.greedy_candidate_batch(env,comm,candidates,previous,eta);e=sim.exact_candidate_milp(env,comm,0,candidates,previous,eta)
        e.update(g); e.update(experiment=exp,seed=seed,commodities=n,satellites=sats,paths=sum(map(len,candidates.values())),nonzero_commodities=sum(bool(p) for p in candidates.values()),candidate_generation_ms=gen,k_candidates=k)
        e['gap_pct']=100*(g['greedy_objective']-e['objective'])/max(1e-9,abs(e['objective']))
        return exp,[],[e]
    packets=[]; summaries=[]
    for alg in algs:
        p,s=sim.simulate_algorithm(env,comm,alg,3,12,k,eta)
        packets.extend(dict(asdict(x),experiment=exp,k_candidates=k) for x in p)
        summaries.append(dict(asdict(s),experiment=exp,k_candidates=k))
    return exp,packets,summaries

def aggregate(df,groups,metrics):
    rows=[]
    for key,g in df.groupby(groups):
        if not isinstance(key,tuple):key=(key,)
        r=dict(zip(groups,key));r['n']=len(g)
        for m in metrics:
            x=g[m].dropna().astype(float);r[m]=x.mean();r[m+'_ci95']=1.96*x.std(ddof=1)/np.sqrt(len(x)) if len(x)>1 else (0. if len(x)==1 else np.nan);r[m+'_n']=len(x)
        rows.append(r)
    return pd.DataFrame(rows)
def main():
    p=argparse.ArgumentParser();p.add_argument('--workers',type=int,default=1);p.add_argument('--output-dir',type=Path,default=ROOT/'results');p.add_argument('--only',nargs='+',choices=list(GROUPS)+['milp_proxy']);a=p.parse_args()
    out=a.output_dir;out.mkdir(exist_ok=True,parents=True);jobs=[t for t in tasks() if not a.only or t[0] in a.only];parts=out/'parts';parts.mkdir(exist_ok=True)
    with ProcessPoolExecutor(max_workers=a.workers) as pool:
        fs={pool.submit(run,t): (i,t) for i,t in enumerate(jobs)}
        for f in as_completed(fs):
            i,t=fs[f]; exp,packets,summaries=f.result(); stem=f'{i:03d}_{exp}'
            pd.DataFrame(summaries).to_csv(parts/(stem+'_summary.csv'),index=False)
            if packets: pd.DataFrame(packets).to_csv(parts/(stem+'_packets.csv'),index=False)
            print('DONE',i,exp,t[3],flush=True)
    for exp,groups in GROUPS.items():
        files=sorted(parts.glob(f'*_{exp}_summary.csv'))
        if not files:continue
        df=pd.concat([pd.read_csv(f) for f in files],ignore_index=True);df.to_csv(out/f'{exp}_run_summaries.csv',index=False)
        packets=pd.concat([pd.read_csv(f) for f in sorted(parts.glob(f'*_{exp}_packets.csv'))],ignore_index=True);packets.to_csv(out/f'{exp}_packet_results.csv',index=False)
        aggregate(df,groups,METRICS).to_csv(out/f'{exp}_aggregate.csv',index=False)
    files=sorted(parts.glob('*_milp_proxy_summary.csv'))
    if files:
        df=pd.concat([pd.read_csv(f) for f in files],ignore_index=True);df.to_csv(out/'milp_proxy_run_summaries.csv',index=False)
        aggregate(df,['commodities'],['runtime_ms','greedy_runtime_ms','candidate_generation_ms','gap_pct','peak_memory_mb','variables','constraints','paths','nonzero_commodities','success','status']).to_csv(out/'milp_proxy_aggregate.csv',index=False)
    meta={'python':sys.version,'platform':platform.platform(),'numpy':np.__version__,'pandas':pd.__version__,'scipy':scipy.__version__,'psutil':psutil.__version__,'workers':a.workers,'timing_warning':'Parallel execution; timings host-specific and subject to contention. Original simulator has deadline and future-state caveats.','milp_proxy':'48 satellites, 6 planes, 8 devices, 4 gateways, 6 slots, sigma=.15, K=4; newly chosen configuration, not historical recovery.','script_sha256':hashlib.sha256((ROOT/'original'/'ntn_routing_experiments.py').read_bytes()).hexdigest(),'task_count':len(jobs)}
    (out/'metadata.json').write_text(json.dumps(meta,indent=2))
if __name__=='__main__':main()
