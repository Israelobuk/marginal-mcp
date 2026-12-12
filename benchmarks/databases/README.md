# SQLite aggregation workload

This protocol-v1 database workload compares four local aggregation strategies
on seeded event tables: an unindexed SQLite scan (baseline), an index on the
filter key, a covering index on filter key and amount, and a Python aggregation
pipeline. Each case contains 1,000, 5,000, or 20,000 integer-valued records and
queries a region count and sum. Optimization and holdout use separate seeds.

The query results must match exactly. Marginal records function latency in
milliseconds, end-to-end worker latency in milliseconds, sampled peak RSS in
bytes, and CPU seconds. Function latency includes table creation, row loading,
index construction where applicable, and the query. This intentionally
measures the complete local query preparation and aggregation path because the
current workload contract supplies case input at `execute` time. It does not
claim to isolate steady-state SQL execution or index storage overhead.

CPU and RSS are sampled measurements in the Python adapter, not enforced
limits. The timeout is 30 seconds per experiment. The moderate synthetic table
sizes do not represent production database scale. Repetition counts support
aggregate comparisons, not reliable P99 estimates. Preserve a neutral or
negative index result if setup cost exceeds query savings.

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
