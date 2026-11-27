import argparse,json,platform,sys,random
from pathlib import Path
import pandas as pd,numpy as np
from scipy.stats import t as student
from legacy_environment import WalkerEnvironment,generate_commodities
from trove_temporal import Burst,run
ALGS=['Reactive','Predictive-Replan','N-Cache','R-Cache','TROVE-TE']
def suite(out):
    out.mkdir(exist_ok=True,parents=True); summaries=[]; raw=[]; actions=[]; refreshes=[]
    cases=[('uncertainty',32,s,seed,60.,3,3,False) for s in (0,.2,.3) for seed in range(1,6)]
    cases += [('buffer',32,.2,seed,b,3,3,False) for b in (12.,30.) for seed in range(1,4)]
    cases += [('scale',48,.2,seed,60.,3,3,False) for seed in range(1,4)]
    cases += [('policy',32,.2,seed,60.,3,3,True) for seed in range(1,4)]
    cases += [('capacity_stress',48,.2,seed,1500.,3,3,False) for seed in range(1,6)]
    cases += [('refresh',32,.2,seed,60.,r,3,False) for r in (1,5) for seed in range(1,4)]
    cases += [('diversity',32,.2,seed,60.,3,k,False) for k in (1,5) for seed in range(1,4)]
    for exp,sats,sigma,seed,buf,r,k,block in cases:
        env=WalkerEnvironment(sats,4 if sats==32 else 6,6,3,22,30.,550.,53.,0.,sigma,seed)
        cs=generate_commodities(env,16 if exp=='capacity_stress' else 8,seed+100); rng=random.Random(seed+200)
        bursts=[Burst(i*len(cs)+c.cid,c.cid,c.src,c.dst,i*2,i*2+rng.choice([3,4,5,6]),rng.choice([120.,240.,360.]) if exp=='capacity_stress' else rng.choice([6.,12.,18.]),c.priority) for i in range(8) for c in cs]
        blocked=frozenset({'G0'}) if block else frozenset()
        for alg in (['TROVE-TE'] if exp in ('refresh','diversity') else ALGS):
            rows,ev,pl=run(env,bursts,alg,k,r,buf,blocked);d=pd.DataFrame(rows);ok=d[d.delivered==1];p=sum(x['ms'] for x in pl)
            meta=dict(experiment=exp,satellites=sats,sigma=sigma,seed=seed,buffer_mbit=buf,refresh_slots=r,k=k,blocked_G0=block,algorithm=alg)
            assert (ok.finish<=ok.deadline).all()
            if block:assert all(x['u']!='G0' and x['v']!='G0' for x in ev)
            summaries.append(dict(**meta,offered=len(d),delivered=len(ok),delivery_rate=d.delivered.mean(),mean_delay_s=ok.delay_s.mean(),waits_delivered=ok.waits.mean(),delivery_with_wait_rate=(ok.waits>0).mean(),mean_hops=ok.hops.mean(),mean_decision_ms=d.decision_ms.mean(),p99_burst_decision_ms=d.decision_ms.quantile(.99),planning_ms=p,amortized_ms=(p+d.decision_ms.sum())/len(d),cache_misses=d.cache_misses.sum()))
            raw.extend(dict(**meta,**x) for x in rows);actions.extend(dict(**meta,**x) for x in ev);refreshes.extend(dict(**meta,**x) for x in pl)
        print(exp,sats,sigma,seed,buf,flush=True)
    df=pd.DataFrame(summaries);df.to_csv(out/'run_summaries.csv',index=False);pd.DataFrame(raw).to_csv(out/'burst_results.csv',index=False);pd.DataFrame(actions).to_csv(out/'actions.csv',index=False);pd.DataFrame(refreshes).to_csv(out/'refreshes.csv',index=False)
    keys=['experiment','satellites','sigma','buffer_mbit','refresh_slots','k','blocked_G0','algorithm'];agg=[]
    for key,g in df.groupby(keys):
        row=dict(zip(keys,key));row['n']=len(g)
        for m in df.columns.difference(keys+['seed']):
            x=g[m].dropna();row[m]=x.mean();row[m+'_ci95']=student.ppf(.975,len(x)-1)*x.std(ddof=1)/np.sqrt(len(x)) if len(x)>1 else np.nan
        agg.append(row)
    pd.DataFrame(agg).to_csv(out/'aggregate.csv',index=False)
    (out/'metadata.json').write_text(json.dumps(dict(python=sys.version,platform=platform.platform(),numpy=np.__version__,pandas=pd.__version__,slot_seconds=30,model='slot-boundary atomic store-and-forward, synthetic, not millisecond NTN traffic'),indent=2))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,default=Path('results'));suite(p.parse_args().out)
