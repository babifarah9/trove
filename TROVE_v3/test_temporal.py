import unittest
from types import SimpleNamespace
from trove_temporal import Burst,Step,budget,plan_paths,execute,run
from legacy_environment import Link
L=Link(10.,1.,0.,'isl',100.)
class Observed:
    def __init__(self,graphs):self.graphs=graphs;self.seen=[]
    def __getitem__(self,t):
        assert t==len(self.seen),'future or repeated realized graph read';self.seen.append(t);return self.graphs[t]
class Env:
    def __init__(self,nom,real=None):self.slots=len(nom);self.slot_seconds=30.;self.nominal=nom;self.realized=Observed(nom if real is None else real)
    def robust_link(self,e,t):return self.nominal[t][e]
class Tests(unittest.TestCase):
    def test_wait_required(self):
        b=Burst(0,0,'A','C',0,3,5.);g=[{('A','B'):L},{},{('B','C'):L}]
        p=plan_paths(g,b,'A',0,30.,3,frozenset(),10.)[0]
        self.assertEqual(p.steps,(Step(0,'A','B'),Step(1,'B','B'),Step(2,'B','C')))
        env=Env(g);rows,ev,_=run(env,[b],'TROVE-TE',refresh=3,buffer=10.)
        self.assertEqual(rows[0]['delay_s'],90);self.assertEqual(rows[0]['waits'],1);self.assertEqual(env.realized.seen,[0,1,2])
    def test_deadline(self):
        b=Burst(0,0,'A','C',0,2,5.);g=[{('A','B'):L},{},{('B','C'):L}]
        self.assertFalse(plan_paths(g,b,'A',0,30.,3,frozenset(),10.))
        rows,_,_=run(Env(g),[b],'TROVE-TE',buffer=10.);self.assertFalse(rows[0]['delivered'])
    def test_atomic_capacity(self):
        b=Burst(0,0,'A','C',0,2,6.);s=Step(0,'A','B');g={('A','B'):L};res={('A','B'):5.};nxt={}
        self.assertFalse(execute(s,b,'A',0,g,res,nxt,10.,frozenset()));self.assertEqual(res[('A','B')],5);self.assertFalse(nxt)
    def test_atomic_buffer(self):
        b=Burst(0,0,'A','C',0,2,6.);s=Step(0,'A','B');g={('A','B'):L};res={('A','B'):10.};nxt={'B':5.}
        self.assertFalse(execute(s,b,'A',0,g,res,nxt,10.,frozenset()));self.assertEqual(res[('A','B')],10);self.assertEqual(nxt['B'],5)
    def test_policy(self):
        b=Burst(0,0,'A','C',0,2,5.);g=[{('A','B'):L},{('B','C'):L}];self.assertFalse(plan_paths(g,b,'A',0,30.,3,frozenset({'B'}),10.))
    def test_future_outage_not_known(self):
        b=Burst(0,0,'A','C',0,3,5.);g=[{('A','B'):L},{('B','C'):L},{('B','C'):L}]
        a=run(Env(g),[b],'TROVE-TE',refresh=3,buffer=10.);z=run(Env(g,[g[0],{},g[2]]),[b],'TROVE-TE',refresh=3,buffer=10.)
        self.assertEqual(a[1][0],z[1][0]);self.assertEqual(a[0][0]['finish'],2)
    def test_ingress_contention(self):
        bs=[Burst(i,i,'A','C',0,1,6.) for i in range(2)];g=[{('A','C'):L}];rows,_,_=run(Env(g),bs,'TROVE-TE',buffer=10.);self.assertEqual(sum(r['delivered'] for r in rows),1)
    def test_budget_guard(self):self.assertAlmostEqual(budget(L,30.),29.99)
    def test_diversity(self):
        b=Burst(0,0,'A','C',0,2,5.);g=[{('A','B'):L,('A','D'):L},{('B','C'):L,('D','C'):L}];p=plan_paths(g,b,'A',0,30.,2,frozenset(),10.);self.assertEqual(len(p),2);self.assertNotEqual(p[0].steps,p[1].steps)
if __name__=='__main__':unittest.main()
