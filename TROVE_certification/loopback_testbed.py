"""Local two-process forwarding prototype; no orbital propagation or load."""
import socket, multiprocessing as mp, time, json
from pathlib import Path
import pandas as pd, numpy as np
from legacy_environment import WalkerEnvironment,generate_commodities
from trove_v2 import Policy,candidates,search,choose,commit

def worker(conn,graph,nodes):
    sock={n:socket.socket(socket.AF_INET,socket.SOCK_DGRAM) for n in nodes}
    for s in sock.values():s.bind(('127.0.0.1',0));s.settimeout(2)
    rules={}; conn.send({n:s.getsockname() for n,s in sock.items()})
    while True:
        msg=conn.recv()
        if msg[0]=='stop':break
        if msg[0]=='telemetry':conn.send(graph)
        elif msg[0]=='install':
            _,cid,path=msg;rules[cid]=dict(path);conn.send(True)
        elif msg[0]=='probe':
            _,cid,src,dst,token=msg;u=src;data,origin=sock[u].recvfrom(1024);assert data==token
            hops=0
            while u!=dst:
                v=rules[cid][u];sock[u].sendto(data,sock[v].getsockname());data,_=sock[v].recvfrom(1024);u=v;hops+=1;assert hops<=12
            sock[u].sendto(data,origin)
    for s in sock.values():s.close()

def run(sats,planes,dev,gws):
    env=WalkerEnvironment(sats,planes,dev,gws,1,30.,550.,53.,0.,.2,1);g=env.realized[0];nom={e:env.robust_link(e,0) for e in env.nominal[0]};nc={e:l.capacity_mbps for e,l in nom.items()};cap={e:l.capacity_mbps for e,l in g.items()};policy=Policy();comm=generate_commodities(env,40,101)
    opts={c.cid:candidates(nom,nc,c,policy,set(),0,3) for c in comm};comm=[c for c in comm if choose(opts[c.cid],g,cap,c,policy,set(),0)];assert comm
    parent,child=mp.Pipe();p=mp.Process(target=worker,args=(child,g,env.nodes));p.start();child.close();addrs=parent.recv();s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.bind(('127.0.0.1',0));s.settimeout(2);rows=[]
    try:
        for i in range(520):
            c=comm[i%len(comm)]
            for mode in (('cached','reactive') if i%2==0 else ('reactive','cached')):
                t=time.perf_counter_ns();parent.send(('telemetry',));obs=parent.recv();a=time.perf_counter_ns();res={e:l.capacity_mbps for e,l in obs.items()}
                paths=opts[c.cid] if mode=='cached' else (search(obs,res,c,policy,set(),0),)
                best=choose(paths,obs,res,c,policy,set(),0);assert best is not None;_,path,_=best;assert commit(path,obs,res,c,policy) is not None;b=time.perf_counter_ns()
                parent.send(('install',c.cid,path));assert parent.recv();d=time.perf_counter_ns()
                token=f'{sats}:{i}:{mode}'.encode();parent.send(('probe',c.cid,c.src,c.dst,token));s.sendto(token,addrs[c.src]);data,_=s.recvfrom(1024);assert data==token;end=time.perf_counter_ns()
                if i>=20:rows.append(dict(satellites=sats,trial=i-20,mode=mode,commodity=c.cid,hops=len(path),telemetry_ms=(a-t)/1e6,decision_ms=(b-a)/1e6,install_ms=(d-b)/1e6,control_ms=(d-t)/1e6,probe_rtt_ms=(end-d)/1e6,total_ms=(end-t)/1e6))
    finally:
        parent.send(('stop',));p.join(3);s.close();assert p.exitcode==0
    return rows
if __name__=='__main__':
    df=pd.DataFrame(run(32,4,6,3)+run(48,6,8,4));out=Path(__file__).parent;df.to_csv(out/'loopback_trials.csv',index=False);agg=df.groupby(['satellites','mode'])[['telemetry_ms','decision_ms','install_ms','control_ms','probe_rtt_ms','total_ms']].agg(['median',lambda x:x.quantile(.99),'max']);agg.columns=['_'.join((a,{'<lambda_0>':'p99','<lambda>':'p99'}.get(b,b))) for a,b in agg.columns];agg.to_csv(out/'loopback_aggregate.csv');print(agg.to_string())
