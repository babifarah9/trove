import pandas as pd
from scipy.stats import t
import numpy as np
from pathlib import Path
import argparse
p=argparse.ArgumentParser();p.add_argument('--out',type=Path,default=Path('results'));out=p.parse_args().out
x=pd.read_csv(out/'run_summaries.csv');rows=[]
for exp in ['uncertainty','capacity_stress','scale']:
    for sigma,g in x[x.experiment==exp].groupby('sigma'):
        a=g.pivot(index='seed',columns='algorithm',values='delivery_rate')
        for base in ['Reactive','Predictive-Replan','R-Cache']:
            d=a['TROVE-TE']-a[base];ci=t.ppf(.975,len(d)-1)*d.std(ddof=1)/np.sqrt(len(d));rows.append(dict(experiment=exp,sigma=sigma,baseline=base,n=len(d),difference_pp=100*d.mean(),ci95_halfwidth_pp=100*ci))
pd.DataFrame(rows).to_csv(out/'paired_delivery_differences.csv',index=False)
