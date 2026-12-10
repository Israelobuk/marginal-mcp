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

The AI inference and synthetic fraud workloads document their own data generation,
evaluation boundary, fit/holdout discipline, measurement scope and limitations in
their workload directories. Synthetic fraud scores describe only the known synthetic
data-generating process; they say nothing about production fraud performance.

Reproduce the algorithm acceptance trace through the installed plugin as described in
[`benchmarks/algorithms/README.md`](../benchmarks/algorithms/README.md). Run the tests
and release build using the commands in [`PLAN.md`](../PLAN.md); do not infer passing
results from these instructions alone.
