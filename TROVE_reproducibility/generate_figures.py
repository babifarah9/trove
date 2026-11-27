"""Portable plot generation for regenerated tables; not historical plot source."""
import sys
from pathlib import Path
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
root=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent/'results'
out=root/'figures';out.mkdir(exist_ok=True)
def plot(df,x,y,xlabel,ylabel,name,group=None,log=False):
    fig,ax=plt.subplots(figsize=(7.2,4.5))
    for label,g in (df.groupby(group) if group else [(None,df)]):
        g=g.sort_values(x);err=g[y+'_ci95'] if y+'_ci95' in g else None
        ax.errorbar(g[x],g[y],yerr=err,marker='o',capsize=3,label=label)
    ax.set(xlabel=xlabel,ylabel=ylabel);ax.grid(alpha=.3)
    if group:ax.legend()
    if log:ax.set_yscale('log')
    fig.tight_layout();fig.savefig(out/(name+'.png'),dpi=220);plt.close(fig)
u=pd.read_csv(root/'uncertainty_aggregate.csv');e=pd.read_csv(root/'eta_aggregate.csv');k=pd.read_csv(root/'route_set_aggregate.csv');s=pd.read_csv(root/'scale_aggregate.csv')
plot(u,'sigma','success_rate','Uncertainty stress σ','Delivery fraction','uncertainty_success','algorithm')
plot(u,'sigma','mean_churn_edges','Uncertainty stress σ','Mean changed edges','uncertainty_churn','algorithm')
plot(e,'eta','mean_churn_edges','Churn weight η','Mean changed edges','eta_churn')
plot(e,'eta','success_rate','Churn weight η','Delivery fraction','eta_delivery')
plot(k,'k_candidates','success_rate','Route-set size K','Delivery fraction','route_set_delivery')
plot(s,'satellites','success_rate','Satellites','Delivery fraction','scale_delivery','algorithm')
# Host-dependent runtime plots explicitly marked as concurrent measurements.
plot(s,'satellites','mean_planning_ms','Satellites','Planning (ms; concurrent run)','scale_planning','algorithm',True)
plot(s[s.algorithm=='TROVE'],'satellites','p99_dispatch_ms','Satellites','p99 scoring (ms; concurrent run)','scale_dispatch')
if (root/'milp_proxy_aggregate.csv').exists():
    m=pd.read_csv(root/'milp_proxy_aggregate.csv');plot(m,'commodities','gap_pct','Commodities','Legacy objective difference (%)','milp_proxy_gap')
    fig,ax=plt.subplots(figsize=(7.2,4.5))
    for y,label in [('runtime_ms','MILP solve'),('greedy_runtime_ms','Sequential scoring')]:ax.errorbar(m.commodities,m[y],yerr=m[y+'_ci95'],marker='o',capsize=3,label=label)
    ax.axhline(50,linestyle='--',label='50 ms reference');ax.set(xlabel='Commodities',ylabel='Runtime (ms; concurrent proxy)');ax.set_yscale('log');ax.legend();ax.grid(alpha=.3);fig.tight_layout();fig.savefig(out/'milp_proxy_runtime.png',dpi=220);plt.close(fig)
