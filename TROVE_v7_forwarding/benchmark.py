"""Single-host UDP contact-snapshot emulator: real software forwarding, modeled RF delays."""
import asyncio,json,time,platform,sys,concurrent.futures,argparse
from pathlib import Path
import pandas as pd
from legacy_environment import WalkerEnvironment,generate_commodities,Link
from trove_v2 import Policy,candidates,search,choose,commit
P=Policy(); PAYLOAD=512

def plan(graph,comm):
    t=time.perf_counter_ns(); cap={e:l.capacity_mbps for e,l in graph.items()}
    return {c.cid:candidates(graph,cap,c,P,set(),0.,3) for c in comm},(time.perf_counter_ns()-t)/1e6

class Bus(asyncio.DatagramProtocol):
    def __init__(self,handler):self.handler=handler
    def connection_made(self,transport):self.transport=transport
    def datagram_received(self,data,addr):self.handler(json.loads(data),addr)
    def send(self,msg,addr):self.transport.sendto(json.dumps(msg,separators=(',',':')).encode(),addr)

async def endpoint(handler):
    _,p=await asyncio.get_running_loop().create_datagram_endpoint(lambda:Bus(handler),local_addr=('127.0.0.1',0));return p,p.transport.get_extra_info('sockname')

class Network:
    def __init__(self):self.nodes={};self.rules={};self.pending={};self.tasks=set();self.next_free={};self.graph={};self.seq=0
    async def start(self,nodes):
        self.client,self.addr=await endpoint(self.receive);self.telemetry,self.teleaddr=await endpoint(self.telemetry_receive)
        for u in nodes:self.nodes[u]=await endpoint(lambda m,a,u=u:self.node_receive(u,m,a))
    def receive(self,m,a):
        f=self.pending.get((m['kind'],m['id'],m.get('node','')))
        if f and not f.done():f.set_result(m)
    def telemetry_receive(self,m,a):
        self.telemetry.send(dict(kind='state',id=m['id'],epoch=self.epoch,links=[[u,v,l.capacity_mbps,l.delay_ms,l.loss_prob] for (u,v),l in self.graph.items()]),a)
    def node_receive(self,u,m,a):
        rid=m['id']
        if m['kind']=='install':
            self.rules[u,rid]=(m['epoch'],m['next']);self.nodes[u][0].send(dict(kind='ack',id=rid,node=u),self.addr)
        elif m['kind']=='data':
            task=asyncio.create_task(self.forward(u,m));self.tasks.add(task);task.add_done_callback(self.tasks.discard)
    async def forward(self,u,m):
        rid=m['id']; rule=self.rules.get((u,rid))
        if not rule or rule[0]!=self.epoch:return
        v=rule[1]
        if v is None:
            self.nodes[u][0].send(dict(kind='delivered',id=rid,node='',hops=m['hops'],payload=m['payload'],destination=u),self.addr);return
        l=self.graph.get((u,v))
        if l is None:return
        now=asyncio.get_running_loop().time(); start=max(now,self.next_free.get((u,v),now)); end=start+len(json.dumps(m).encode())*8/(l.capacity_mbps*1e6)
        self.next_free[u,v]=end
        await asyncio.sleep(max(0,end-now+l.delay_ms/1000))
        if rule[0]==self.epoch:
            m['hops']+=1;self.nodes[u][0].send(m,self.nodes[v][1])
    def future(self,kind,rid,node=''):
        f=asyncio.get_running_loop().create_future();self.pending[kind,rid,node]=f;return f
    async def request(self,c,paths,algorithm,residual,epoch,shared=None):
        self.seq+=1; rid=self.seq
        if shared is None:
            start=time.perf_counter_ns(); f=self.future('state',rid)
            self.client.send(dict(kind='query',id=rid),self.teleaddr);state=await asyncio.wait_for(f,2);assert state['epoch']==epoch
            obs={(u,v):Link(d,cap,loss,'observed',0) for u,v,cap,d,loss in state['links']}
        else: start,obs=shared
        a=time.perf_counter_ns(); old=set()
        if algorithm=='batch_reactive':
            p=search(obs,residual,c,P,old,0.); paths=() if p is None else (p,)
        choice=choose(paths,obs,residual,c,P,old,0.); selected=None;fallback=0
        if choice is None and algorithm=='batch_hybrid':
            fallback=1;p=search(obs,residual,c,P,old,0.);choice=choose(() if p is None else (p,),obs,residual,c,P,old,0.)
        if choice:
            _,p,_=choice; selected=commit(p,obs,residual,c,P);assert selected is not None
        b=time.perf_counter_ns()
        row=dict(cid=c.cid,algorithm=algorithm,admitted=int(selected is not None),delivered=0,on_time=0,deadline_ms=c.max_delay_ms,modeled_ms=selected,decision_ms=(b-a)/1e6,control_ms=None,transaction_ms=None,probe_ms=None,hops=0,fallback=fallback)
        if selected is None:return row
        nodes=[c.src]+[v for u,v in p]; fs=[]
        for i,u in enumerate(nodes):
            fs.append(self.future('ack',rid,u));self.client.send(dict(kind='install',id=rid,epoch=epoch,next=nodes[i+1] if i+1<len(nodes) else None),self.nodes[u][1])
        await asyncio.wait_for(asyncio.gather(*fs),2); installed=time.perf_counter_ns();row['control_ms']=(installed-start)/1e6
        f=self.future('delivered',rid); payload='x'*PAYLOAD
        self.client.send(dict(kind='data',id=rid,hops=0,payload=payload),self.nodes[c.src][1]);row['hops']=len(p)
        try:
            m=await asyncio.wait_for(f,2); end=time.perf_counter_ns(); assert m['payload']==payload and m['hops']==len(p) and m['destination']==c.dst
            row.update(delivered=1,transaction_ms=(end-start)/1e6,probe_ms=(end-installed)/1e6,on_time=int((end-start)/1e6<=c.max_delay_ms))
        except asyncio.TimeoutError:pass
        return row
    def close(self):
        for p,_ in self.nodes.values():p.transport.close()
        self.client.transport.close();self.telemetry.transport.close()

async def run(pool,out,seeds,slots):
    rows=[]; refresh=[];loop=asyncio.get_running_loop()
    for sats in (32,48):
      for seed in range(1,seeds+1):
        env=WalkerEnvironment(sats,4 if sats==32 else 6,6,3,slots,30.,550.,53.,0.,.2,seed); comm=generate_commodities(env,12,seed+100)
        modes=['legacy_cached','batch_cached','batch_hybrid','batch_reactive'];offset=(seed-1)%len(modes)
        for alg in modes[offset:]+modes[:offset]:
          net=Network();await net.start(env.nodes)
          def launch(t):
            g={e:env.robust_link(e,t) for e in env.nominal[t]};return loop.run_in_executor(pool,plan,g,comm)
          future=launch(0) if alg!='batch_reactive' else None
          for epoch in range(slots):
            wait=0.; generation=0.;cache={}
            if future is not None:
                t=time.perf_counter_ns();cache,generation=await future;wait=(time.perf_counter_ns()-t)/1e6
            future=launch(epoch+1) if alg!='batch_reactive' and epoch+1<slots else None
            net.epoch=epoch;net.graph=env.realized[epoch];net.rules.clear();net.pending.clear();net.next_free.clear()
            res={e:l.capacity_mbps for e,l in net.graph.items()}
            shared=None
            if alg!='legacy_cached':
                net.seq+=1;rid=net.seq;start=time.perf_counter_ns();f=net.future('state',rid)
                net.client.send(dict(kind='query',id=rid),net.teleaddr);state=await asyncio.wait_for(f,2);assert state['epoch']==epoch
                shared=(start,{(u,v):Link(d,cap,loss,'observed',0) for u,v,cap,d,loss in state['links']})
            batch=await asyncio.gather(*(net.request(c,cache.get(c.cid,()),alg,res,epoch,shared) for c in sorted(comm,key=lambda x:(-x.priority,x.cid))))
            assert min(res.values(),default=0)>=-1e-8
            for r in batch:r.update(satellites=sats,seed=seed,epoch=epoch);rows.append(r)
            refresh.append(dict(satellites=sats,seed=seed,algorithm=alg,epoch=epoch,planning_ms=generation,blocking_wait_ms=wait))
          net.close();print(sats,seed,alg,flush=True)
    df=pd.DataFrame(rows);df.to_csv(out/'transactions.csv',index=False);pd.DataFrame(refresh).to_csv(out/'refresh.csv',index=False)
    a=[]
    for (s,alg),g in df.groupby(['satellites','algorithm']):
        a.append(dict(satellites=s,algorithm=alg,offers=len(g),admitted=int(g.admitted.sum()),delivered=int(g.delivered.sum()),on_time=int(g.on_time.sum()),fallbacks=int(g.fallback.sum()),p99_decision_ms=g.decision_ms.quantile(.99),p99_control_ms=g.control_ms.quantile(.99),p99_transaction_ms=g.transaction_ms.quantile(.99),median_transaction_ms=g.transaction_ms.median(),p99_probe_ms=g.probe_ms.quantile(.99)))
    pd.DataFrame(a).to_csv(out/'aggregate.csv',index=False);print(pd.DataFrame(a).to_string(index=False))
    (out/'environment.json').write_text(json.dumps(dict(python=sys.version,platform=platform.platform(),cpu=platform.processor(),seeds=seeds,slots=slots,payload_bytes=PAYLOAD),indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,default=Path('results'));p.add_argument('--seeds',type=int,default=5);p.add_argument('--slots',type=int,default=6);a=p.parse_args();a.out.mkdir(exist_ok=True,parents=True)
    with concurrent.futures.ProcessPoolExecutor(max_workers=1) as pool:asyncio.run(run(pool,a.out,a.seeds,a.slots))
