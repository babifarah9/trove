# TROVE reproducibility recovery — research audit, not final publication archive

The two uploaded Python files in `original/` are preserved without modification. They are the recovered core implementation and legacy analyzer, not a verified complete historical bundle. `reference/` contains manuscript-transcribed rounded aggregates (not raw observations). The new driver `run_reproduction.py` regenerates synthetic packet/burst observations and per-seed summaries. No observations are invented or copied into the generated results. The historical results and the new diagnostic variant remain separate.

## Run
Python 3.11+ recommended; install `requirements.txt` in a virtual environment. From this directory:

```sh
python -m pip install -r requirements.txt
python run_reproduction.py --workers 1 --output-dir fresh_results
python generate_figures.py fresh_results
python deadline_audit.py
```
Use a fresh output directory on every invocation; the driver aggregates matching intermediate CSVs. `--workers 1` is recommended for timing measurements; the packaged recovery used four workers, with a concurrent audit, so timing and memory cannot be compared directly with the preprint. The legacy analyzer expects hard-coded `/mnt/data` and a different set of CSV filenames; it is preserved for provenance, not required by the new driver.

## Experiment configurations
- Uncertainty: 32 satellites, 4 planes, 6 devices, 3 gateways, 14 slots, 10 commodities, 5 seeds (1–5), 0/0.1/0.2/0.3 uncertainty. H=3, K=3, eta=4, max hops=12. Four algorithms.
- Eta: six weights 0,1,2,4,8,16; seeds 1–3, sigma=.2, K=3.
- Route set: K=1,2,3,5; seeds 1–3, eta=4, sigma=.2.
- Scale: 8,16,24,32,48 satellites; same configurations as recovered source; seeds 1–2.
- MILP PROXY ONLY: 16,32,48,64,80 commodities; 48 satellites, 6 planes, 8 devices, 4 gateways, 6 slots, sigma=.15, K=4, H=3, seed 1–2. Original manuscript's final MILP driver not recovered; this is a deliberately new scenario, not historical replication. Original uploaded driver instead uses 16 satellites, 4–28 commodities, K=3.
- Deadline audit: five-seed sigma=.2 comparison, H=1 (all deadlines < 30 seconds), strict deadline/capacity checks and no cross-slot waiting; raw and aggregate outputs separately. It is a diagnostic, not a complete corrected protocol or a replacement for historical results. Baselines reject late selected routes rather than rerouting to find a deadline-feasible alternative.

`results/` contains newly executed raw data, run summaries, and aggregates. Aggregate CI columns use the original normal approximation (1.96 SE), computed with nonmissing observations; n columns indicate sample counts. Small n, especially 2 or 3, warrants t-based or additional-seed analysis. The original code's reported p99 is scoring/selection only, excluding graph planning, final reservation, installation, telemetry and other control-plane costs. The legacy zero baseline dispatch is an instrumentation convention, not zero computation. The aggregate p99 is the mean of per-run p99 values, not a pooled tail percentile.

## Scientific issues to address before publication
1. Historical `check_and_reserve` marks a late burst as a violation but still returns success, reserves capacity and updates route state. `score_candidate` does not reject over-deadline routes. Thus historical success means delivery, not deadline-compliant admission. The diagnostic adds deadline checks before TROVE selection and strict reserve checks for all methods.
2. Historical waiting uses a 25 ms penalty for each 30 s topology step, not physical elapsed time. The historical executor also accesses realized future-slot links, giving it future information. The audit restricts the horizon to one topology slot for the stated sub-slot deadlines; it does not validate general delay-tolerant routing. Longer deadlines require causal forwarding and explicit elapsed-time accounting.
3. Route sets are generated per burst in `simulate_algorithm`; there is no persistent route-cache refresh implementation. The scoring time is not a measured asynchronous end-to-end executor latency. Policy constraints, buffering limits, route installation and concurrent reservations are not implemented as claimed in the mathematical architecture. The planning search also does not explicitly enforce simple physical-node paths or model all edge-level optimization constraints. It is a repeated penalized path-search heuristic.
4. The legacy MILP scores with initial capacity, while sequential scoring changes the utilization term as residual capacity is consumed. The recorded difference is not a certified optimality gap on a common objective. Need fixed common path costs, strict deadline filters, correct capacity coefficients for repeated resources, and solver optimality status, and then measure full comparable runtime. MILP proxy output retains the legacy measure solely to diagnose/recover behavior.
5. The exact historical 50 ms crossover and 16–80 commodity numbers cannot be claimed reproduced without the original batch driver/configuration. Fresh timing must be isolated on documented hardware.
6. Do not submit or publish this package as final until the manuscript clearly separates historical synthetic delivery from strict deadline-compliant routing and the corrected benchmark is run. The manuscript itself is not included because its original downloadable DOCX was unavailable.

## Additional corrected common-objective benchmark
`common_objective_benchmark.py` runs a separate 48-satellite, 16–80-commodity batch (two seeds, H=1, K=4) with strict deadlines, fixed realized route costs, multiplicity-aware capacity coefficients, and solver-optimality checks. The sequential algorithm uses the same fixed route costs and capacity constraints as the MILP. It records assembly plus solve time separately from route generation, and checks the greedy objective against the optimum. This is a new diagnostic, not the original MILP result. Run with `python common_objective_benchmark.py`. Outputs are in `common_objective_results/`. The new objective is a deliberately fixed utilization proxy; it is not the same dynamic residual-capacity score as historical TROVE. The new benchmark resolves the common-objective comparability issue for this diagnostic, not all remaining architecture limitations.

`comparison_to_preprint.csv` compares the reproducible non-timing metrics to the printed values. The previously missing reference N-TE p95 at sigma=0.1 is taken from Table XII (109.8 ms). Timing is not asserted to reproduce.
