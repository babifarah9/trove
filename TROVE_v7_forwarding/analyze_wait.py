"""Refresh-inclusive sensitivity: attribute each batch's pre-batch wait to every offer."""
from pathlib import Path
import pandas as pd
r=Path(__file__).parent/'results'
a=pd.read_csv(r/'transactions.csv').merge(pd.read_csv(r/'refresh.csv'),on=['satellites','seed','algorithm','epoch'],validate='many_to_one')
a['transaction_plus_wait_ms']=a.transaction_ms+a.blocking_wait_ms
a['control_plus_wait_ms']=a.control_ms+a.blocking_wait_ms
out=a.groupby(['satellites','algorithm'])[['transaction_plus_wait_ms','control_plus_wait_ms']].quantile(.99).reset_index()
out.to_csv(r/'refresh_inclusive_p99.csv',index=False);print(out.to_string(index=False))
assert a.admitted.sum()==a.delivered.sum()
p=a.pivot(index=['satellites','seed','epoch','cid'],columns='algorithm',values='admitted')
assert (p.legacy_cached==p.batch_cached).all()
print('All admitted probes delivered; batched and legacy cache admission decisions identical.')
