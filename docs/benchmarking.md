# Benchmarking methodology

Marginal's benchmark outputs are evidence for a declared workload and environment,
not universal performance claims. Every run should identify the approved manifest,
candidate hashes, seed, data split, runtime, measurement scope, sample count and
correctness result. Compare candidates only on compatible workload, environment,
split and seed evidence. Failed correctness excludes a candidate from optimization.

The `sort-v1` workload uses paired optimization inputs, a separate seeded holdout,
two warmups and eight measured repetitions per candidate. `function_latency_ms` is
worker-only; `process_latency_ms` includes process lifecycle overhead; `cpu_seconds`
and `peak_rss_bytes` cover the worker process tree. The short demonstration sample
size makes P95/P99 unreliable, as reported by the tool. Larger tail claims require a
separately declared sampling plan and precision review.

The M11 inference workload documents its data generation, evaluation boundary,
holdout discipline, measurement scope and limitations in its workload directory.
Its accuracy scores describe only generated labels and say nothing about
production transaction-risk performance. The actual cross-domain run's input-size
results, confidence intervals, Pareto sets and persisted MCP IDs are in
[`docs/results.md`](results.md#m11-cross-domain-benchmark-status).

For database workloads, report the exact timer boundary. The M11 SQLite function
interval includes initialization and row loading, optional index creation, and
query execution; protocol v1 does not separate these phase durations. The process
interval adds the worker protocol round trip. CPU time and peak RSS from the Python
process-tree monitor are sampled observations, not enforced quotas. The host
enforces the manifest's per-experiment wall-clock deadline.

Reproduce the algorithm acceptance trace through the installed plugin as described in
[`benchmarks/algorithms/README.md`](../benchmarks/algorithms/README.md). Run the tests
and release build using the commands in [`PLAN.md`](../PLAN.md); do not infer passing
results from these instructions alone.
