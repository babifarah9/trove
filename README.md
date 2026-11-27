# TROVE

**Time-Expanded Robust Optimization with Causal Verified Execution for Dynamic 5G/6G Non-Terrestrial Networks**

Research artifact v7.0.0 | Bassem Abi-Farah | Independent researcher, Canada

TROVE separates predictive network planning from bounded, current-state route verification and selection. This repository preserves the experiments supporting the revised journal manuscript, including negative results. It is a collection of research prototypes, not a production NTN router or a single integrated forwarding stack.

## Repository map

| Directory | Purpose |
|---|---|
| [TROVE_reproducibility](TROVE_reproducibility/) | Historical preprint reproduction and deadline/objective audit; not current validation evidence |
| [TROVE_v2](TROVE_v2/) | TROVE-S: strict modeled millisecond-deadline admission and persistent cached routes |
| [TROVE_v3](TROVE_v3/) | TROVE-TE: causal temporal routing, buffers, waiting and trace audit |
| [TROVE_certification](TROVE_certification/) | TROVE-R: exact static robust allocation and local loopback forwarding |
| [TROVE_v5_temporal_certificate](TROVE_v5_temporal_certificate/) | TROVE-RTE and TROVE-AR: exact temporal box-robust planning and small adaptive minimax examples |
| [TROVE_v6_emulator](TROVE_v6_emulator/) | Initial concurrent UDP emulator; retained for transparency |
| [TROVE_v7_forwarding](TROVE_v7_forwarding/) | Latest shared-telemetry, cached and hybrid forwarding benchmark; matched reactive comparison |

## Quick start

Python 3.13 is recommended (the archived environment used Python 3.13.5). From the repository root:

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python verify_artifacts.py
(cd TROVE_v2 && python test_trove_v2.py)
(cd TROVE_v3 && python test_temporal.py && python audit_trace.py)
```

For a fresh v7 experiment (local UDP sockets and multiprocessing required):

```bash
cd TROVE_v7_forwarding
OPENBLAS_NUM_THREADS=1 python benchmark.py --seeds 5 --slots 6 --out fresh_results
```

The archived `results/` directory is intentionally preserved. Follow each component README for full reproduction. Several older experiment scripts write to their own `results/` directory or adjacent CSVs; execute those in a disposable working copy. Timing is host dependent. Do not overwrite the archival files when comparing reproductions.

## Evidence and interpretation

- [Sub-slot aggregate data](TROVE_v2/results/aggregate.csv) and [temporal aggregate data](TROVE_v3/results/aggregate.csv) distinguish modeled admission from multi-slot delivery.
- [Static robust benchmark](TROVE_certification/robust_aggregate.csv) and [temporal robust benchmark](TROVE_v5_temporal_certificate/results/aggregate.csv) report solver-certified optimality for the declared rectangular uncertainty models. The [theorem](TROVE_v5_temporal_certificate/THEOREM.md) explains the assumptions and limits. Cached or greedy routing is not guaranteed globally optimal.
- [Latest aggregate results](TROVE_v7_forwarding/results/aggregate.csv), [raw transactions](TROVE_v7_forwarding/results/transactions.csv) and [refresh-inclusive sensitivity](TROVE_v7_forwarding/results/refresh_inclusive_p99.csv) preserve the favorable and unfavorable results. The v7 comparison uses a same-run legacy implementation and a batched reactive baseline. Full-transaction timing comes from a single-host software emulator with modeled propagation, not real satellite links.
- Synthetic impairments are not calibrated field telemetry. Results do not establish production performance, standards interoperability, universal superiority or hard real-time guarantees.

See the component READMEs for detailed assumptions, metrics, configurations and reproducibility instructions. `ARCHIVE_README.md` preserves the original supplement overview. `SHA256SUMS.txt` verifies the expanded research artifact (excluding generated working files and repository metadata).

## Citation and release

The earlier non-peer-reviewed preprint is available on [ResearchGate](https://www.researchgate.net/publication/411417625_TROVE_Time-Expanded_Robust_Optimization_with_Verified_Execution_for_Low-Latency_5G6G_Non-Terrestrial_Networks). The revised manuscript is a separate work. Cite this software artifact using `CITATION.cff`; an archival DOI has not yet been assigned. The journal manuscript and private submission correspondence are not included in this public artifact.

License: not yet specified by the author. Public visibility alone does not grant permission to redistribute or modify the code or data. Confirm rights and select an appropriate license before formal archival publication.
