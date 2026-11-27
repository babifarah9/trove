# TROVE v7 concurrent UDP forwarding benchmark
This is a single-host software emulator, not a live NTN or physical radio deployment. Source code extends the v6 emulator (preserved as emulator.py). Each virtual node has a loopback UDP endpoint, each installed rule is an in-memory mapping with epoch and next hop; link propagation/processing and datagram serialization are modeled using timers and observed link capacity. Loss risk affects path score rather than sampled packet drops. Snapshots advance after each batch; the 30-second topology clock is not a real-time run clock. No external satellite, switch, 5G base station or standards interoperability is tested.

## Reproduce
Use a fresh environment: Python 3.10+, numpy, pandas, scipy, psutil. Install from requirements.txt, preserve archived CSVs, and run:
```
OPENBLAS_NUM_THREADS=1 python benchmark.py --seeds 5 --slots 6 --out fresh_results
```
For the archived data, run `python analyze_wait.py`. To analyze a new run, replace the archived results directory with fresh_results in a working copy. `run.log` records the four-mode rerun. Each mode uses the same offered requests, topology and random seeds; order rotates by seed. The previous v6 concurrent results are preserved separately, including unfavorable comparisons.

## Measured results and limits
2,880 offers, 2,014 admitted and delivered probes, 1,837 on-time transactions; 360 offers per mode/constellation. Decision timings cover all offers. Control/transaction timing percentiles are conditional on admission/delivery, and exclude blocking refresh wait before the batch; the separate sensitivity adds the measured wait to each applicable transaction. The hybrid falls back to constrained reactive search only after cache miss and uses the same verification and reservation checks. Batched reactive shares the telemetry optimization. All 720 paired legacy/batched cache admissions match. Actual host and scheduling effects influence timing; do not interpret p99 as hard real-time bounds. The batched cache improves same-run legacy full-transaction p99 at both 32 and 48 satellites. Hybrid increases admission and on-time counts but worsens the 32-satellite p99 transaction relative to legacy. The 32-satellite pure-cache control p99 benefit reverses if blocking wait is included. Read all results, not just favorable metrics.
