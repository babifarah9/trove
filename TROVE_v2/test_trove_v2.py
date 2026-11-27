import unittest,itertools
from types import SimpleNamespace
from legacy_environment import Link,Commodity
from trove_v2 import Policy,search,candidates,verify,choose,commit,RouteLibrary,cost,run

def link(d,cap=10):return Link(d,cap,.01,'isl',1.)
class Tests(unittest.TestCase):
    def setUp(self):
        self.g={('A','B'):link(1),('B','D'):link(10),('A','C'):link(3),('C','D'):link(3),('B','C'):link(1),('C','B'):link(1)};self.cap={e:l.capacity_mbps for e,l in self.g.items()};self.c=Commodity(0,'A','D',4,7)
    def test_search_deadline_and_bruteforce(self):
        p=search(self.g,self.cap,self.c,Policy(),set(),0)
        opts=[]
        for n in range(3):
            for mid in itertools.permutations(['B','C'],n):
                nodes=('A',)+mid+('D',);q=tuple(zip(nodes,nodes[1:]))
                if verify(q,self.g,self.cap,self.c,Policy()) is not None:opts.append(sum(cost(self.g[e],4,self.cap[e],e,set(),0) for e in q))
        self.assertAlmostEqual(sum(cost(self.g[e],4,self.cap[e],e,set(),0) for e in p),min(opts))
        self.assertLessEqual(verify(p,self.g,self.cap,self.c,Policy()),7)
    def test_policy_rechecked_after_planning(self):
        p=search(self.g,self.cap,self.c,Policy(),set(),0)
        self.assertIsNone(choose([p],self.g,self.cap,self.c,Policy(frozenset({'C'})),set(),0))
        self.assertIsNone(verify(p,self.g,self.cap,self.c,Policy(forbidden_edges=frozenset([p[0]]))))
    def test_reservation_all_or_nothing(self):
        p=search(self.g,self.cap,self.c,Policy(),set(),0);r=self.cap.copy();r[p[-1]]=3;before=r.copy()
        self.assertIsNone(commit(p,self.g,r,self.c,Policy()));self.assertEqual(r,before)
        r=self.cap.copy();self.assertIsNotNone(commit(p,self.g,r,self.c,Policy()));self.assertTrue(all(r[e]==6 for e in p))
        self.assertIsNotNone(commit(p,self.g,r,self.c,Policy()));before=r.copy();self.assertIsNone(commit(p,self.g,r,self.c,Policy()));self.assertEqual(r,before)
    def test_missing_link_and_loop(self):
        p=search(self.g,self.cap,self.c,Policy(),set(),0);g=self.g.copy();g.pop(p[0]);self.assertIsNone(verify(p,g,self.cap,self.c,Policy()))
        self.assertIsNone(verify((('A','B'),('B','C'),('C','B'),('B','D')),self.g,self.cap,self.c,Policy()))
    def test_planner_no_future_realized_and_persistence(self):
        g=self.g
        class ForecastOnly:
            slots=4;nominal={i:g for i in range(4)}
            @property
            def realized(self):raise AssertionError('planner read realized telemetry')
            def robust_link(self,e,slot):return g[e]
        lib=RouteLibrary(3,3,True,4);lib.refresh(ForecastOnly(),0,[self.c],{0:set()},Policy());self.assertEqual(lib.expiry,3)
        p=lib.lookup(1,0);self.assertTrue(p);self.assertIs(p,lib.lookup(1,0));self.assertEqual(lib.lookup(3,0),())
        lib.refresh(ForecastOnly(),3,[self.c],{0:set()},Policy());self.assertEqual(lib.lookup(1,0),());self.assertEqual(lib.expiry,4)
    def test_executor_reads_each_slot_once_and_no_future(self):
        g=self.g
        class Guard:
            def __init__(self):self.next=0
            def __getitem__(self,k):
                if k!=self.next:raise AssertionError('noncausal telemetry access')
                self.next+=1;return g
        env=SimpleNamespace(slots=4,nominal={i:g for i in range(4)},realized=Guard(),robust_link=lambda e,slot:g[e])
        rows,refresh=run(env,[self.c],'TROVE-v2',r=3);self.assertEqual(env.realized.next,4);self.assertEqual([x['slot'] for x in refresh],[0,3]);self.assertTrue(all(x['admitted'] for x in rows))
    def test_candidates_unique_and_bounded(self):
        p=candidates(self.g,self.cap,self.c,Policy(),set(),0,3);self.assertEqual(len(p),len(set(p)));self.assertLessEqual(len(p),3)
        self.assertTrue(all(verify(x,self.g,self.cap,self.c,Policy()) is not None for x in p))
if __name__=='__main__':unittest.main(verbosity=2)
