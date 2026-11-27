# Experimental findings (new temporal model)

172 runs, 12,608 offered bursts, 37,175 executed actions, 4,428 on-time deliveries, 557 delivered bursts containing at least one wait (153 of these are TROVE-TE deliveries). Nine automated tests passed. Independent trace replay passed all 12,608 bursts and 37,175 actions, including aggregate capacity, boundary buffer occupancy, policy, continuity and deadline checks. No late delivered burst. These are synthetic results, not operational performance.

## Main 32-satellite scenario, five seeds
| sigma | Reactive | Predictive-Replan | N-Cache | R-Cache | TROVE-TE |
|---|---:|---:|---:|---:|---:|
| 0 |35.3125%|43.4375%|43.4375%|43.4375%|43.4375%|
| .2 |31.5625%|40.3125%|39.6875%|39.6875%|40.3125%|
| .3 |30.3125%|40.0000%|38.1250%|38.1250%|40.0000%|

At sigma .2, paired TROVE-TE minus Reactive delivery difference +8.75 pp, 95% Student-t CI [7.02,10.49] pp. Against Predictive-Replan the mean difference is 0 pp, CI [-1.37,1.37] pp; equality of sample means is not equivalence. Against R-Cache +0.625 pp, CI [-0.44,1.69] pp. Average per-run p99 cumulative burst computation 0.03246 ms vs 1.74954 ms for predictive replanning (53.9x); amortized planning + execution 0.8634 vs 0.8508 ms/burst. No overall compute saving established in this case. Mean delivered burst elapsed time 114.49 vs 114.64 seconds.

## Capacity stress, 48 satellites, 16 commodities, five seeds
120/240/360 Mbit bursts, 1,500 Mbit buffers, sigma=.2. TROVE-TE 28.125% vs Reactive 24.375%, N-Cache 24.84375%, R-Cache 24.21875%, Predictive-Replan 30.3125%. Paired difference vs R-Cache +3.906 pp (95% CI [0.34,7.47]); vs Predictive-Replan -2.188 pp (95% CI [-3.00,-1.38]). Average per-run p99 cumulative burst computation 0.04226 vs 4.43813 ms for predictive replanning; amortized 1.5915 vs 1.6958 ms/burst. Timings are host-specific. No blanket superiority claim. Small samples and unadjusted exploratory confidence intervals.

## Submission implication
Use v2 for the strict millisecond-deadline evaluation, v3 for actual contact-spanning behavior. They use different traffic and time abstractions; never pool their delivery rates or treat the temporal computation measurements as end-to-end low-latency evidence. v3 does not yet include route churn in its objective, does not perform joint optimization of planned shared capacities, assumes scheduled demand and slot-boundary forwarding, and has no trace-calibrated or distributed deployment validation. A defensible revision should present two distinct realizations of the common two-timescale architecture rather than claim one unified implementation already validates both workloads.
