# Transaction event aggregation workload

This protocol-v1 workload compares four standard-library pipelines for parsing
JSON Lines transaction events, filtering by region and inclusive date range, and
aggregating count, cents, and daily cents. It uses deterministic synthetic event data with
three record counts (512, 2,048, and 8,192), four query shapes per size, and
separate optimization and holdout seeds. It is a data-processing workload, not
a financial decision system: values are synthetic integer cents and the output
is descriptive aggregation only.

## Implementations

- `materialized`: baseline; parse into a full intermediate list, filter it, then
  aggregate.
- `fused`: parse, filter, and aggregate in one pass with a dictionary.
- `chunked`: aggregate fixed 256-row batches and merge partial aggregates.
- `sorted_groups`: parse and filter, sort qualifying events by date, then
  aggregate adjacent day groups.

All four must return the same `{count, total_cents, daily_cents}` object. The evaluator is
exact equality. Use `function_latency_ms` as the primary minimization metric;
the workload also persists events per second for the function and process
timing scopes using each case's event count. `process_latency_ms`, sampled
`peak_rss_bytes`, and sampled `cpu_seconds` are also recorded by the Python
adapter where supported. Suggested constraints are exact evaluator
success and `peak_rss_bytes` below a host-selected budget. Python mode samples
memory but does not enforce an OS memory cap. The per-experiment wall-time limit
is 30 seconds.

## Data and reproducibility

`generate_data.py` uses explicit seeds `20261212` (optimization) and `991712`
(holdout), writes six cases per split, and rejects output files over the
protocol's 64 MiB artifact limit. Each case has a size, a region, an inclusive
date interval, JSON-encoded event rows, and a precomputed expected aggregate.
Optimization and holdout use disjoint deterministic seeds. The generator uses
only the Python standard library.

Regenerate with:

```powershell
python benchmarks/data_processing/generate_data.py
```

Prepare with `marginal prepare manifest.draft.json --project-root
benchmarks/data_processing`. Preparation only validates and fingerprints; it
does not run candidates or grant approval. Review the generated prepared
manifest and every pinned artifact, then obtain explicit host approval. The
Python adapter is a subprocess, not an OS sandbox; candidate code must be
reviewed and host-approved. Do not interpret small local timing differences as
portable claims. Repetitions are for paired empirical comparison; these sample
counts do not support P99 claims.

## Limitations

The source rows are JSON strings already resident in the case input, so measured
function latency includes JSON parsing and transformation but excludes disk I/O
and network ingestion. Dataset sizes exercise small through moderate local
batches, not production-scale streaming. The holdout uses fresh generated rows
from a separate seed, but the workload remains synthetic. Resource sampling is
measurement, not an enforced memory limit.
