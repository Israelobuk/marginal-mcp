# M13 host-approved C sorting study

This is the retained evidence for the first actual host-approved M13
cross-language study. The C workload ran through the actual Marginal MCP server
on Ubuntu 24.04.5 LTS under WSL 2, x86_64, CPython 3.12.3. The host owner
approved workload `m13-int64-sorting-v1` and its Linux manifest before execution.
The configuration hash recorded before and after the run is unchanged.

## Reproduce the audit

From the repository root, run:

```powershell
.\.venv\Scripts\python.exe docs/evidence/m13-sorting-2026-12-13/reproduce.py
```

The script starts from `raw-database.json`, the pinned workload input files, the
persisted session, and MCP responses. It checks 7 experiment IDs, 414 raw rows,
36 result-metric medians, 138 throughput derivations, candidate and experiment
ID readbacks, the four-objective finite Pareto frontier, compiler build
provenance, and all recorded holdout correctness outcomes. It writes
`reproduced-analysis.json`. `analysis.json` and `derived-throughput.json` are
comparison artifacts only; the calculation does not use them as source data.

The standalone actual-MCP study utility is
[`src/marginal/study/m13_sorting.py`](../../../src/marginal/study/m13_sorting.py).
It uses the discovery field `implementation_ref`, checks the actual server's
native adapter/compiler metadata, writes a call trace, and retains exception
types, messages, and tracebacks. Without `--execute` it runs only the MCP
preflight. Execution requires `--execute` and an exact matching approved
manifest fingerprint.

On the owner's Linux checkout, an MCP preflight can be repeated with:

```bash
cd /home/isobu/src/marginal-mcp
uv run --locked python -m marginal.study.m13_sorting \
  --project /home/isobu/src/marginal-mcp \
  --config /home/isobu/.config/marginal/config.toml \
  --output /tmp/m13-sorting-preflight.json
```

To intentionally start a fresh exhaustive study after verifying that same
host's approval, add `--execute` and use a new output path. The runner creates
a new MCP session; it does not reuse or overwrite the retained session.

## Persisted identity and execution

| Item | ID or value |
| --- | --- |
| MCP session | `350ab02c-97ca-4f67-b633-cd5b0614ed10` |
| Repository commit used | `2b2094af1a5584811708760af0275ff4c253917e` |
| Linux manifest SHA-256 | `f7272a3f34d0c12fba59815e314bcf7c650da7a9ebc39c43d7a44bcdab0eb39d` |
| GCC executable SHA-256 | `d32b775cee11c3940d0ae8ca0cac87a0ff7d0506792b036100172134e8c0337c` |
| Session experiment count | 7 (4 optimization, 3 holdout) |
| Raw measurement count | 414 |
| Session charged time | 29.394928833 seconds |

The four registered candidates were Python baseline
`4448d58d-e8f3-5659-8455-98f2672060a4`, NumPy
`bfadbd7c-f5ec-567f-869b-c8e25abcb811`, C qsort
`c08c258b-1fbe-551f-b96f-f7a35f827da0`, and incorrect reverse
`3e8f4858-2bdf-59a6-94cf-81e083a52feb`.

| Candidate and split | Experiment ID | Status | Cases | Charged seconds | Build seconds |
| --- | --- | --- | ---: | ---: | ---: |
| Python optimization | `59c3a437-2fda-4c61-8cfc-a69c36757ea2` | passed | 15 | 5.136469223 | — |
| NumPy optimization | `4356d7c3-c747-44fe-b187-354cc878d986` | passed | 15 | 5.598439190 | — |
| C optimization | `49c69735-ddd6-4084-93db-927990c9f154` | passed | 15 | 5.958986817 | 0.561111941 |
| Incorrect reverse optimization | `500ec9d8-fadb-4a64-95f6-d45fb3b70517` | failed correctness | 15 attempts | 4.899426175 | — |
| Python holdout | `215df87b-cc12-468e-8f29-2e4c16e55be5` | passed | 8 | 2.143391057 | — |
| NumPy holdout | `25f26e2b-8e21-45f2-8ecc-352be22410c8` | passed | 8 | 2.359688384 | — |
| C holdout | `0de30c04-9666-4653-b9e9-1d290739877a` | passed | 8 | 3.298527987 | 0.539986991 |

The Python holdout ID above is `215df87b-cc12-468e-8f29-2e4c16e55be5` in the
raw database and persisted session export. The incorrect control's 15 failed or
incorrect attempts remain in the raw evidence and have no performance metrics.

C build provenance is retained for both C runs: compiler ID `cc`, resolved
executable `/usr/bin/x86_64-linux-gnu-gcc-13`, version
`x86_64-linux-gnu-gcc-13 (Ubuntu 13.3.0-6ubuntu2~24.04.2) 13.3.0`, target
`x86_64`, OS `linux`, flags `-std=c11 -O2 -Wall -Wextra`, source SHA-256
`0bbd5a7be46a2e0565f66f7a907d199289f169dd4470fd1c57961129e14e7f4c`, dependency
SHA-256 `d8f45d5289f738f1d4c4ec2c9487ad2ae1b53b2c801ad54e45e71726452647e9`,
configuration SHA-256
`8681838f51826494923ef2746adb920b1a37c1198dbbf8bb20620ca69e639ca0`, and
library SHA-256
`a7dcf2036d3d119934d2362700fd6b3cb775bb31fc338facfcbd2f8fb12b393a`. Build
time is outside function latency and included in experiment runtime accounting.

## Raw-derived performance results

Positive reduction means lower latency; negative reduction means latency
increased relative to Python. Each point estimate below was recomputed from raw
paired case measurements as `100 * (1 - candidate mean / baseline mean)`.

| Candidate | Metric | n=32 | n=4,096 | n=65,536 |
| --- | --- | ---: | ---: | ---: |
| NumPy | Function latency reduction | 48.83% | -59.30% | -38.95% |
| NumPy | Process latency reduction | 54.81% | 11.03% | -9.87% |
| C qsort | Function latency reduction | 92.57% | -6.68% | -58.01% |
| C qsort | Process latency reduction | -485.02% | -6.15% | -1.84% |

The source analysis reports 95% exploratory intervals by candidate, metric and
size. They use only five paired cases per size; the five input families are
heterogeneous and there is one case per family, not repeated independent
draws from a broad workload population. The intervals are not confirmatory and
do not adjust for the twelve comparisons.

| Candidate | Metric | n | Point reduction | Source 95% interval |
| --- | --- | ---: | ---: | ---: |
| NumPy | Function | 32 | 48.83% | [-305.15%, 66.08%] |
| NumPy | Function | 4,096 | -59.30% | [-158.64%, -0.49%] |
| NumPy | Function | 65,536 | -38.95% | [-434.17%, 17.25%] |
| NumPy | Process | 32 | 54.81% | [17.04%, 71.40%] |
| NumPy | Process | 4,096 | 11.03% | [-1.01%, 20.45%] |
| NumPy | Process | 65,536 | -9.87% | [-20.73%, -1.06%] |
| C qsort | Function | 32 | 92.57% | [-25.35%, 96.50%] |
| C qsort | Function | 4,096 | -6.68% | [-152.50%, 26.48%] |
| C qsort | Function | 65,536 | -58.01% | [-440.68%, -1.78%] |
| C qsort | Process | 32 | -485.02% | [-1,546.89%, -220.92%] |
| C qsort | Process | 4,096 | -6.15% | [-25.37%, 2.85%] |
| C qsort | Process | 65,536 | -1.84% | [-8.22%, 2.32%] |

The ratio estimator uses positive baseline latency and nonnegative candidate
latency, so a lower-is-better latency reduction cannot exceed 100%; the audit
checks this bound for source and independently re-run intervals. Large
negative endpoints remain valid latency increases. The source analysis does
not retain the bootstrap RNG seed. `reproduce.py` therefore records both the
source intervals and an independent seeded rerun (10,000 paired ratio
resamples, seed `20261213`); point estimates match exactly, while some interval
endpoints differ due to the omitted source seed. These intervals remain
exploratory.

| Candidate | Function latency (ms) | Process latency (ms) | Sampled CPU seconds | Sampled peak RSS (bytes) |
| --- | ---: | ---: | ---: | ---: |
| Python | 0.812270 | 46.655213 | 0.27 median [0.11, 0.43] | 20,107,264 median [18,116,608, 22,147,072] |
| NumPy | 0.801037 | 36.841800 | 1.45 median [1.32, 1.65] | 34,889,728 median [32,616,448, 38,785,024] |
| C qsort | 0.574450 | 46.208146 | 0.48 median [0.26, 0.73] | 69,918,720 median [69,914,624, 71,413,760] |

Resource numbers are sampled process-tree observations, with 15 optimization
samples per candidate; they are neither hard caps nor per-case guarantees.
Pareto point estimates use all four declared objectives and no constraints.
The persisted and raw-recomputed frontier is Python, NumPy, and C; there is no
unique selected candidate. Point vectors are retained in
`reproduced-analysis.json`. The incorrect candidate is infeasible because it
failed correctness and is not allowed to contribute performance metrics.

The runner reports C function latency for the complete `marginal_run` ABI call:
the candidate parses the JSON int64 array, sorts it with qsort, and serializes
the output before returning. This is not isolated qsort execution time.
Process latency adds the surrounding JSONL request/response, IPC, and worker
handling. Throughput was rederived for all 138 raw function/process rows as
input item count divided by the matching raw latency; throughput is not one of
the four optimization objectives.

## Holdout scope and retained files

All three valid candidates passed the observed holdout cases. Each holdout
subset has 8 cases across all three sizes but only four families:
already-sorted, duplicates, random-int64, and reverse-sorted. No observed
holdout contains `int64-boundaries`; the all-family optimization cases include
the int64 extrema. Holdout confirmation therefore does not establish
independent boundary-case validation.

`raw-database.json`, `persisted-session.json`, `mcp-run.json`, `analysis.json`,
`derived-throughput.json`, and `reproduced-analysis.json` are retained here.
The owner-run MCP trace confirms actual discovery of `c-native` and the exact
compiler fingerprint. The session readback confirmed all 7 experiment IDs,
candidate IDs, persisted results, and an unchanged host configuration.
