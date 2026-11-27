import glob, math, json
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

root=Path('/mnt/data/ntn_experiment_results')
figdir=root/'figures';figdir.mkdir(exist_ok=True)

def load(pattern):
    files=glob.glob(str(root/pattern))
    return pd.concat([pd.read_csv(f) for f in files],ignore_index=True) if files else pd.DataFrame()

def agg_ci(df, groups, metrics):
    rows=[]
    for key,g in df.groupby(groups):
        if not isinstance(key,tuple):key=(key,)
        row=dict(zip(groups,key));row['n']=len(g)
        for m in metrics:
            x=g[m].astype(float).to_numpy();mean=float(np.nanmean(x));ci=1.96*float(np.nanstd(x,ddof=1)/math.sqrt(len(x))) if len(x)>1 else 0
            row[m]=mean;row[m+'_ci95']=ci
        rows.append(row)
    return pd.DataFrame(rows)

unc=load('unc_summary_*.csv')
eta=load('eta_summary_*.csv')
kdf=load('k_summary_*.csv')
scale=load('scale_summary_*.csv')
# avoid duplicated incomplete legacy file if any; files used are per-case/seed files.
milp=load('milp_*.csv')

# Drop duplicate exact rows by commodities/seed, keeping last.
if not milp.empty:
    milp=milp.drop_duplicates(['commodities','seed'],keep='last')

metrics=['success_rate','violation_rate','mean_delay_ms','p95_delay_ms','mean_churn_edges','mean_planning_ms','p95_planning_ms','mean_dispatch_ms','p99_dispatch_ms','peak_memory_mb']
unc_a=agg_ci(unc,['algorithm','sigma'],metrics); unc_a.to_csv(root/'uncertainty_aggregate.csv',index=False)
eta_a=agg_ci(eta,['eta'],metrics); eta_a.to_csv(root/'eta_aggregate.csv',index=False)
k_a=agg_ci(kdf,['k_candidates'],metrics); k_a.to_csv(root/'route_set_aggregate.csv',index=False)
scale_a=agg_ci(scale,['algorithm','satellites','commodities'],metrics); scale_a.to_csv(root/'scale_aggregate.csv',index=False)
milp_a=agg_ci(milp,['commodities'],['runtime_ms','greedy_runtime_ms','candidate_generation_ms','gap_pct','peak_memory_mb','variables','constraints','paths','nonzero_commodities']); milp_a.to_csv(root/'milp_aggregate.csv',index=False)

# Plot 1 success vs uncertainty
fig,ax=plt.subplots(figsize=(7.2,4.5))
for alg,g in unc_a.groupby('algorithm'):
    g=g.sort_values('sigma');ax.errorbar(g.sigma,g.success_rate,yerr=g.success_rate_ci95,marker='o',capsize=3,label=alg)
ax.set_xlabel('Uncertainty standard deviation, σ');ax.set_ylabel('Delivery success rate');ax.set_ylim(0,1);ax.grid(True,alpha=.3);ax.legend();fig.tight_layout();fig.savefig(figdir/'uncertainty_success.png',dpi=220);plt.close(fig)

# Plot 2 churn vs uncertainty
fig,ax=plt.subplots(figsize=(7.2,4.5))
for alg,g in unc_a.groupby('algorithm'):
    g=g.sort_values('sigma');ax.errorbar(g.sigma,g.mean_churn_edges,yerr=g.mean_churn_edges_ci95,marker='o',capsize=3,label=alg)
ax.set_xlabel('Uncertainty standard deviation, σ');ax.set_ylabel('Mean changed edges per routing decision');ax.grid(True,alpha=.3);ax.legend();fig.tight_layout();fig.savefig(figdir/'uncertainty_churn.png',dpi=220);plt.close(fig)

# Plot 3 performance-stability tradeoff at sigma 0.2
sub=unc_a[np.isclose(unc_a.sigma,0.2)]
fig,ax=plt.subplots(figsize=(7.2,4.5))
for _,r in sub.iterrows():
    ax.scatter(r.mean_churn_edges,r.success_rate,s=70);ax.annotate(r.algorithm,(r.mean_churn_edges,r.success_rate),xytext=(5,5),textcoords='offset points')
ax.set_xlabel('Mean changed edges per decision');ax.set_ylabel('Delivery success rate');ax.set_ylim(0,1);ax.grid(True,alpha=.3);fig.tight_layout();fig.savefig(figdir/'performance_stability_tradeoff.png',dpi=220);plt.close(fig)

# Plot 4 eta tradeoff
fig,ax=plt.subplots(figsize=(7.2,4.5))
ax.errorbar(eta_a.eta,eta_a.mean_churn_edges,yerr=eta_a.mean_churn_edges_ci95,marker='o',capsize=3,label='Route churn')
ax.set_xlabel('Churn penalty η');ax.set_ylabel('Mean changed edges per decision');ax.grid(True,alpha=.3)
ax2=ax.twinx();ax2.errorbar(eta_a.eta,eta_a.success_rate,yerr=eta_a.success_rate_ci95,marker='s',capsize=3,label='Success rate');ax2.set_ylabel('Delivery success rate');ax2.set_ylim(0,1)
lines=ax.get_lines()+ax2.get_lines();ax.legend(lines,[l.get_label() for l in lines],loc='best');fig.tight_layout();fig.savefig(figdir/'eta_tradeoff.png',dpi=220);plt.close(fig)

# Plot 5 candidate count tradeoff
fig,ax=plt.subplots(figsize=(7.2,4.5))
ax.errorbar(k_a.k_candidates,k_a.success_rate,yerr=k_a.success_rate_ci95,marker='o',capsize=3,label='Success rate');ax.set_xlabel('Candidate-route count K');ax.set_ylabel('Delivery success rate');ax.set_ylim(0,1);ax.grid(True,alpha=.3)
ax2=ax.twinx();ax2.errorbar(k_a.k_candidates,k_a.mean_planning_ms,yerr=k_a.mean_planning_ms_ci95,marker='s',capsize=3,label='Planning time');ax2.set_ylabel('Mean planning time (ms)')
lines=ax.get_lines()+ax2.get_lines();ax.legend(lines,[l.get_label() for l in lines],loc='best');fig.tight_layout();fig.savefig(figdir/'candidate_count_tradeoff.png',dpi=220);plt.close(fig)

# Plot 6 scale planning runtime
fig,ax=plt.subplots(figsize=(7.2,4.5))
for alg,g in scale_a.groupby('algorithm'):
    g=g.sort_values('satellites');ax.errorbar(g.satellites,g.mean_planning_ms,yerr=g.mean_planning_ms_ci95,marker='o',capsize=3,label=alg)
ax.set_xlabel('Number of satellites');ax.set_ylabel('Mean planning time per decision (ms)');ax.set_yscale('log');ax.grid(True,which='both',alpha=.3);ax.legend();fig.tight_layout();fig.savefig(figdir/'scale_planning_runtime.png',dpi=220);plt.close(fig)

# Plot 7 TROVE dispatch latency scale
r=scale_a[scale_a.algorithm=='TROVE'].sort_values('satellites')
fig,ax=plt.subplots(figsize=(7.2,4.5));ax.errorbar(r.satellites,r.p99_dispatch_ms,yerr=r.p99_dispatch_ms_ci95,marker='o',capsize=3);ax.axhline(1.0,linestyle='--',label='1 ms');ax.set_xlabel('Number of satellites');ax.set_ylabel('99th-percentile dispatch time (ms)');ax.grid(True,alpha=.3);ax.legend();fig.tight_layout();fig.savefig(figdir/'dispatch_latency_scale.png',dpi=220);plt.close(fig)

# Plot 8 exact vs greedy runtime
fig,ax=plt.subplots(figsize=(7.2,4.5));ax.errorbar(milp_a.commodities,milp_a.runtime_ms,yerr=milp_a.runtime_ms_ci95,marker='o',capsize=3,label='Exact route-set MILP');ax.errorbar(milp_a.commodities,milp_a.greedy_runtime_ms,yerr=milp_a.greedy_runtime_ms_ci95,marker='s',capsize=3,label='Instant sequential verified execution');ax.axhline(50,linestyle='--',label='50 ms control budget');ax.set_xlabel('Simultaneous commodities');ax.set_ylabel('Runtime (ms)');ax.set_yscale('log');ax.grid(True,which='both',alpha=.3);ax.legend();fig.tight_layout();fig.savefig(figdir/'milp_break_even_runtime.png',dpi=220);plt.close(fig)

# Plot 9 gap
fig,ax=plt.subplots(figsize=(7.2,4.5));ax.errorbar(milp_a.commodities,milp_a.gap_pct,yerr=milp_a.gap_pct_ci95,marker='o',capsize=3);ax.set_xlabel('Simultaneous commodities');ax.set_ylabel('Greedy objective gap to exact MILP (%)');ax.grid(True,alpha=.3);fig.tight_layout();fig.savefig(figdir/'milp_objective_gap.png',dpi=220);plt.close(fig)

# Tables in JSON for manuscript generation.
summary={
 'uncertainty':unc_a.to_dict(orient='records'),
 'eta':eta_a.to_dict(orient='records'),
 'candidate':k_a.to_dict(orient='records'),
 'scale':scale_a.to_dict(orient='records'),
 'milp':milp_a.to_dict(orient='records'),
}
(root/'aggregates.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
print('Generated',len(list(figdir.glob('*.png'))),'figures')
print('\nUncertainty aggregate:\n',unc_a.round(4).to_string(index=False))
print('\nEta aggregate:\n',eta_a[['eta','success_rate','mean_delay_ms','mean_churn_edges','mean_planning_ms','p99_dispatch_ms']].round(4).to_string(index=False))
print('\nCandidate aggregate:\n',k_a[['k_candidates','success_rate','mean_delay_ms','mean_churn_edges','mean_planning_ms','p99_dispatch_ms']].round(4).to_string(index=False))
print('\nScale aggregate:\n',scale_a[['algorithm','satellites','commodities','success_rate','mean_planning_ms','p99_dispatch_ms']].round(4).to_string(index=False))
print('\nMILP aggregate:\n',milp_a[['commodities','runtime_ms','greedy_runtime_ms','candidate_generation_ms','gap_pct']].round(4).to_string(index=False))
