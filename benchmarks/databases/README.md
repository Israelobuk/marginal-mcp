# SQLite aggregation workload

This protocol-v1 database workload compares four local aggregation strategies
on seeded event tables: an unindexed SQLite scan (baseline), an index on the
filter key, a covering index on filter key and amount, and a Python aggregation
pipeline. Each case contains 1,000, 5,000, or 20,000 integer-valued records and
queries a region count and sum. Optimization and holdout use separate seeds.

The query results must match exactly. Marginal records function latency in
milliseconds, end-to-end worker latency in milliseconds, sampled peak RSS in
bytes, CPU seconds, and rows per second. The function timing is one combined
interval. It includes database initialization (table creation and row loading)
for every SQLite candidate, index creation only for indexed candidates, and
query execution for every candidate. The process timing additionally includes
the worker protocol round trip. Protocol v1 does not emit separate numeric
durations for those three database phases, so the function metric must not be
reported as query-only latency. Index storage size is not measured.

CPU seconds and sampled peak RSS are observations from the Python adapter, not
enforced CPU or memory limits. The manifest's 30-second runtime limit is
enforced by the host deadline. The moderate synthetic table sizes do not
represent production database scale. Repetition counts support aggregate
comparisons, not reliable P99 estimates. In the approved M11 run, Python
aggregation was the unique MCP Pareto choice and passed holdout validation. It
reduced measured function latency by 94.5%, 96.1%, and 96.2% at 1,000, 5,000,
and 20,000 rows relative to table scan; the interval includes setup as
described above. Both index alternatives were slower than baseline over this
tested range. Treat this as a local synthetic workload result, not a production
database recommendation.

`generate_data.py` is deterministic and imports no candidate code. Generate
inputs with:

```powershell
uv run --locked python benchmarks/databases/generate_data.py
```

Prepare the draft with `marginal prepare manifest-draft.json --project-root
benchmarks/databases`. Review every candidate and generated artifact, then
obtain explicit host approval before any execution. Use Marginal's MCP
discovery, session, benchmark, compare, optimize, independent holdout validate,
and evidence retrieval workflow. No standalone timing establishes MCP
integration.
