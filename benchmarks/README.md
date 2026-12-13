# Cross-domain benchmark workloads

Marginal uses one protocol-v1 workload and optimization engine across
algorithms, data processing, inference, databases, numerical computing, and
concurrency. The host-approved and measured M11 workloads are organized by category:

| Category | Workload | Status |
|---|---|---|
| Algorithms and data structures | [`algorithms/m11_sorting/`](algorithms/m11_sorting/README.md) | Five approved implementations at three sizes, including an incorrect control; measured through MCP. |
| Data processing | [`data_processing/`](data_processing/README.md) | Four approved transaction-event aggregation pipelines; measured through MCP. |
| Machine-learning inference | [`inference/m11_transaction_scoring/`](inference/m11_transaction_scoring/README.md) | Four approved logistic-regression implementations at four batch sizes; measured through MCP. |
| Databases | [`databases/`](databases/README.md) | Four approved SQLite/Python alternatives; measured through MCP. |
| Numerical and scientific computing | [`numerical/`](numerical/README.md) | Four approved quadrature alternatives, including an incorrect control; measured through MCP. |
| Concurrent workloads | [`concurrency/`](concurrency/README.md) | Serial baseline and nine approved thread-pool configurations; measured through MCP. |

Preparation validates and fingerprints artifacts without running candidate
code. Review all code and data, create a host-approved manifest, and then use
the MCP lifecycle for measurement and independent validation. A draft manifest
does not grant approval. Throughput is a generic persisted metric: each approved
case declares a positive `work_units` count and the manifest declares its unit;
the engine divides that count by the measured function or process interval.
These metrics can be compared and supplied as optimization objectives. CPU
seconds and peak RSS are sampled observations; no CPU or memory cap is enforced
by the Python adapter. The manifest runtime deadline is enforced by the host.
Actual cross-domain outcomes, Pareto sets, input-size comparisons, uncertainty,
holdout validation, and persisted experiment IDs are in
[`docs/results.md`](../docs/results.md#m11-cross-domain-benchmark-status) and
the [retained MCP evidence bundle](../docs/evidence/m11-results-2026-12-12/).
Only the database session produced a unique selected implementation; the other
frontiers preserve measured trade-offs.

Dataset generators write UTF-8 JSON with LF line endings so artifact hashes
remain stable across Windows and Linux checkouts. NumPy-using workloads pin
the NumPy version through a fingerprinted requirements artifact.

The transaction aggregation fixture is synthetic event processing. It does
not embed financial policy or introduce financial assumptions into Marginal's
core engine.
