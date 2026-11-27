# TROVE-R certificate and local forwarding benchmark

This supplement is additional to the archived TROVE v2 and v3 packages. It contains original new runs for the full-edge static rectangular robust model and the local software forwarding prototype. It is not a replication of the historical preprint's MILP crossover.

## Reproduce

Python 3.13.5 was used on the Linux host recorded in environment.json. Create a virtual environment and install requirements.txt. From this directory run:

```
OPENBLAS_NUM_THREADS=1 python robust_certificate.py
OPENBLAS_NUM_THREADS=1 python loopback_testbed.py
```

Both scripts write CSVs beside the scripts; preserve the archived results separately before rerunning. Wall-clock measurements vary across machines and runs. The testbed requires permission to create local UDP sockets and a multiprocessing child. The archived results use 18 exact MILP runs and 2,000 post-warmup loopback observations. All 18 MILP runs returned status 0 and zero reported relative gap. Selected path records are keyed by scenario and commodity; absent commodities were dropped. The code checks incumbent integrality, constraint satisfaction, path continuity, capacity and deadline. The box is one-sided and fixed-topology; it excludes unannounced outages. The bounded cache is an approximate comparator using the same fixed adverse edge costs, not a certificate of global optimality. The latency test is serialized and cache-admissible, with fixed synthetic graph telemetry and no concurrent refresh, real switches, radio propagation, or physical NTN links. It measures actual local IPC, software rule installation and UDP probe returns, not satellite deployment latency.

The two figures are replacement graphics for the commented manuscript. They are not field imagery.
