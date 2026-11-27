"""Independent replay of saved action trace, using the same synthetic link generator."""
from collections import defaultdict
from pathlib import Path
import pandas as pd
from legacy_environment import WalkerEnvironment,generate_commodities

def audit(root=Path('results')):
    raw=pd.read_csv(root/'burst_results.csv'); acts=pd.read_csv(root/'actions.csv'); count=0; cache={}
    keys=['experiment','satellites','sigma','seed','buffer_mbit','refresh_slots','k','blocked_G0','algorithm']
    grouped=acts.groupby(keys,sort=False)
    for key,rs in raw.groupby(keys,sort=False):
        exp,sats,sigma,seed,buf,r,k,blocked,alg=key; sats=int(sats); seed=int(seed); ek=(sats,sigma,seed)
        if ek not in cache:cache[ek]=WalkerEnvironment(sats,4 if sats==32 else 6,6,3,22,30.,550.,53.,0.,sigma,seed)
        env=cache[ek]; comm={x.cid:x for x in generate_commodities(env,16 if exp=='capacity_stress' else 8,seed+100)}
        ar=grouped.get_group(key) if key in grouped.groups else acts.iloc[:0]; bybid={i:g.sort_values('slot') for i,g in ar.groupby('bid')}; volume=defaultdict(float); occupancy=defaultdict(float)
        for b in rs.itertuples():
            c=comm[b.cid]; node=c.src; t=b.release; g=bybid.get(b.bid,ar.iloc[:0]); delivered=False
            if b.reason=='ingress_buffer_or_policy':assert len(g)==0;continue
            occupancy[t,node]+=b.volume
            for a in g.itertuples():
                assert not delivered and a.slot==t and a.u==node and a.volume==b.volume
                assert not blocked or ('G0' not in (a.u,a.v)); assert t+1<=b.deadline
                if a.u!=a.v:
                    link=env.realized[t][a.u,a.v]; volume[t,a.u,a.v]+=b.volume
                    assert volume[t,a.u,a.v]<=max(0.,link.capacity_mbps*(30.-link.delay_ms/1000.))+1e-8
                t+=1;node=a.v;delivered=node==c.dst
                if not delivered:occupancy[t,node]+=b.volume;assert t<b.deadline
                count+=1
            assert bool(b.delivered)==delivered
            if delivered:assert t==b.finish and b.delay_s==(t-b.release)*30.
        assert all(x<=buf+1e-8 for x in occupancy.values())
    print(f'PASS: {len(raw)} bursts, {count} actions, {raw.delivered.sum()} deliveries; independent continuity, capacity, occupancy, policy and deadline replay.')
if __name__=='__main__':audit()
