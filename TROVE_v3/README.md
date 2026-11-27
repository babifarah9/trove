# TROVE-TE v3 research extension

Run in Python with the supplied requirements:

```bash
python -m pip install -r requirements.txt
python test_temporal.py
OPENBLAS_NUM_THREADS=1 python run_temporal.py --out fresh_results
# To independently verify the packaged output:
python audit_trace.py
python paired.py
```

`legacy_environment.py` is the preserved original simulator used as an environment generator. `trove_temporal.py` is the new engine. `run_temporal.py` generates the new experiment matrix, per-burst data, accepted action traces, refresh timings, run summaries and aggregate Student-t intervals. `audit_trace.py` checks action continuity, deadline, policy, aggregate link budget and buffer occupancy from the CSV traces independently of the routing decision functions. `MODEL.md` documents mathematical and implementation scope. `RESULTS.md` summarizes measured findings and limitations. Timing varies by hardware. Do not mix these experiments with the historical preprint or v2 sub-slot data. No GitHub or Zenodo publication has been performed.
