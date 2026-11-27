import argparse,json,platform,sys
from pathlib import Path
import numpy as np,pandas as pd,scipy,psutil
from scipy.stats import t as student
from legacy_environment import WalkerEnvironment,generate_commodities
from trove_v2 import run,Policy
ALGS=('SSP','SSP-stable','N-Cache','R-Cache','TROVE-v2');BASE=(32,4,6,3,10,14)
def matrix():
    for sigma in (0,.1,.2,.3):
        for seed in range(1,6):yield 'uncertainty',BASE,sigma,seed,3,3,ALGS,False
    for r in (1,2,4,7):
        for seed in range(1,6):yield 'refresh',BASE,.2,seed,r,3,('TROVE-v2',),False
    for k in (1,2,5):
        for seed in range(1,6):yield 'diversity',BASE,.2,seed,3,k,('TROVE-v2',),False
    for cfg in ((24,4,6,3,8,12),(48,6,8,4,12,16),(64,8,8,4,16,16)):
        for seed in range(1,4):yield 'scale',cfg,.2,seed,3,3,ALGS,False
    for seed in range(1,6):yield 'policy',BASE,.2,seed,3,3,ALGS,True

def main():
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,default=Path('results'));p.add_argument('--only',nargs='+');a=p.parse_args();a.out.mkdir(exist_ok=True,parents=True)
    allrows=[];summaries=[];allrefresh=[]
    for exp,cfg,sigma,seed,r,k,algs,blocked in matrix():
        if a.only and exp not in a.only:continue
        sats,planes,dev,gws,n,slots=cfg;env=WalkerEnvironment(sats,planes,dev,gws,slots,30.,550.,53.,0.,sigma,seed);comm=generate_commodities(env,n,seed+100);policy=Policy(frozenset({'G0'}) if blocked else frozenset())
        for alg in algs:
            rows,ref=run(env,comm,alg,r,k,4.,policy);df=pd.DataFrame(rows);ok=df[df.admitted==1]
            meta=dict(experiment=exp,algorithm=alg,sigma=sigma,seed=seed,satellites=sats,commodities=n,refresh_slots=r,k=k,policy_block_G0=blocked)
            assert (ok.delay_ms<=ok.deadline_ms+1e-9).all()
            if blocked:assert not any('G0' in x.split('->') for x in ok.route)
            plan=sum(x['planning_ms'] for x in ref);decision=df.decision_ms.sum()
            summaries.append(dict(**meta,bursts=len(df),admission_rate=df.admitted.mean(),mean_admitted_delay_ms=ok.delay_ms.mean(),mean_churn_per_burst=df.churn_edges.mean(),mean_churn_per_admitted=ok.churn_edges.mean(),p99_decision_ms=df.decision_ms.quantile(.99),mean_decision_ms=df.decision_ms.mean(),planning_ms_total=plan,amortized_total_ms=(plan+decision)/len(df),mean_refresh_ms=np.mean([x['planning_ms'] for x in ref]) if ref else 0.,max_refresh_ms=max([x['planning_ms'] for x in ref],default=0.),refresh_count=len(ref),mean_options=df.options.mean()))
            allrows.extend(dict(**meta,**x) for x in rows);allrefresh.extend(dict(**meta,**x) for x in ref)
        print(exp,cfg[0],sigma,seed,r,k,flush=True)
    df=pd.DataFrame(summaries);df.to_csv(a.out/'run_summaries.csv',index=False);pd.DataFrame(allrows).to_csv(a.out/'burst_results.csv',index=False);pd.DataFrame(allrefresh).to_csv(a.out/'refresh_events.csv',index=False)
    groups=['experiment','algorithm','sigma','satellites','commodities','refresh_slots','k','policy_block_G0'];results=[]
    for key,g in df.groupby(groups):
        row=dict(zip(groups,key));row['n']=len(g)
        for m in df.columns.difference(groups+['seed']):
            x=g[m].dropna();row[m]=x.mean();row[m+'_ci95']=student.ppf(.975,len(x)-1)*x.std(ddof=1)/np.sqrt(len(x)) if len(x)>1 else np.nan
        results.append(row)
    pd.DataFrame(results).to_csv(a.out/'aggregate.csv',index=False)
    (a.out/'metadata.json').write_text(json.dumps(dict(python=sys.version,platform=platform.platform(),cpu=platform.processor(),logical_cpus=psutil.cpu_count(),numpy=np.__version__,pandas=pd.__version__,scipy=scipy.__version__,timing='sequential wall-clock; host-specific; excludes telemetry acquisition, transport and installation'),indent=2))
if __name__=='__main__':main()
