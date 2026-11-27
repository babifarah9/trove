# TROVE v5 research supplement: temporal robust certification

This is a new extension of TROVE v4, not a replacement of the v2/v3 experimental datasets or the original ResearchGate preprint. It extends the full-edge static robust optimization from the v4 manuscript to a scheduled time-expanded graph. The existing v4 Word manuscript has not been edited in this milestone. No live NTN deployment or new forwarding latency measurement is claimed.

## Reproduction

Use Python 3.10+ and install requirements.txt in a virtual environment. The archived run was performed on the host described in results/environment.json. Preserve the archived results before rerunning:

```
OPENBLAS_NUM_THREADS=1 python temporal_certificate.py
OPENBLAS_NUM_THREADS=1 python validate_box.py
python adaptive_policy.py
```

`temporal_certificate.py` includes five toy assertions, 18 full-DAG MILP cases, an independently implemented selected-route replay and a three-candidate planning comparator. `validate_box.py` replays 20 interior points per case. `adaptive_policy.py` solves three small scenario-tree problems exactly by enumerating joint actions. The archived `run.log` is the initial 18-case run, with four toy checks; `toy.log` records the subsequently added fifth contention check. The source now includes all five checks. Wall-clock timings are host-specific and may vary. All figures in this supplement are numerical tables; no new measured data-plane latency is reported.

## Experimental scope

- The recovered v3 environment and candidate planner are preserved as `legacy_environment.py` and `trove_temporal.py`. The 30 s slot clock is unchanged.
- 32 or 48 satellites, 8 slots, 8/16/24 known requests, 3 seeds per configuration, 550 km altitude, 53° inclination. Arrivals at boundaries 0–2; deadlines 3–6 slots after release; volumes 120/240/360 Mbit; 720 Mbit buffer at each node. G0 is excluded for seed 3. The mix of unrestricted and policy-restricted cases is intentional but makes the averages exploratory rather than a controlled policy ablation.
- One hop or wait per slot, indivisible bursts, known scheduled topology and demands, no interference or shared node port constraints, no unannounced outages in the box model. At the current boundary, accepted ingress and active undelivered arrivals consume storage; delivered bursts leave storage. Dropped demands are excluded from ingress.
- Box bounds use sigma=0.2 and link-type multipliers from v4: capacity from C_nom(1-u) to C_nom; delay from delta_nom to delta_nom(1+0.45u); loss risk from l_nom to min(0.35,l_nom+0.25u), with u=sigma*kappa. These are declared stress bounds, not calibrated coverage intervals. Scheduled graph varies by time, but its presence/absence schedule is not itself uncertain in this experiment.
- Cost is 1 per wait, 1+2*loss+0.1*q/B per transmission, plus 5000 per dropped demand. This is a weighted objective, not a literal delay or a lexicographic guarantee of maximum admission for arbitrarily large instances.
- The exact model includes all eligible temporal arcs after provably safe reachability, policy, individual capacity and buffer pruning. It does not enumerate a limited candidate library. The comparator generates up to three diverse v3 routes per demand, then greedily commits complete feasible schedules under the same adverse metrics. This is an open-loop comparison, not the causal v3 executor.

## Formal extension

See `THEOREM.md` for a self-contained statement, proof, and the information-state dynamic program. In the monotone rectangular model, the worst endpoint is an admissible scenario and is componentwise worst for every fixed schedule. An optimal fixed schedule is therefore also minimax optimal over the comparable deterministic causal policy class. This theorem does not imply optimality of TROVE's fast cached selector. For correlated outages without a common adverse realization, a distinct finite-scenario adaptive formulation is necessary.

## Results and limitations

All 18 MILP solves returned status 0 and zero reported relative MIP gap. The largest absolute incumbent/dual-bound discrepancy is about 1.46e-11 in objective units. There are 288 offered demands and 70 accepted schedules, including 11 waiting actions. Independent replay checks all selected schedules, and all 360 independently sampled interior box points passed. The theorem, not the sample count, justifies robustness over the box. The restricted three-route comparator attained the same objective (to floating-point precision) in these relatively sparse cases; it does not guarantee optimality. The additional contention counterexample admits two demands under the exact model versus one under greedy cached allocation. The exact solver also costs less than cache generation plus selection in these small instances. The data therefore do not support a general speed or admission superiority claim.

The two-burst adaptive toy cases are separate from the Walker experiments and use unit capacities/volumes, 3 slots, drop penalty 100 and cost 1 for each move or wait. They establish exact finite-instance results under early and late information and an all-path failure scenario. They do not establish scalable optimal adaptive routing for commercial constellations. Future work: larger realistic connectivity and contention workloads, general scenario-tree MILP/decomposition, calibrated outage scenarios, asynchronous control and instrumented deployment testbed. Public GitHub/Zenodo archival and journal submission are not completed.
