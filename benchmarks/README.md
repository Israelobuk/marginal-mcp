# Cross-domain benchmark workloads

Marginal uses one protocol-v1 workload and optimization engine across
algorithms, data processing, inference, databases, numerical computing, and
concurrency. Existing and M11 draft workloads are organized by category:

| Category | Workload | Status |
|---|---|---|
| Algorithms and data structures | [`algorithms/m11_sorting/`](algorithms/m11_sorting/README.md) | Four sorting implementations at three sizes and an incorrect control; draft pending host approval. |
| Data processing | [`data_processing/`](data_processing/README.md) | Four deterministic transaction-event aggregation pipelines; draft pending host approval. |
| Machine-learning inference | [`inference/m11_transaction_scoring/`](inference/m11_transaction_scoring/README.md) | Four fixed logistic-regression implementations at four batch sizes; draft pending host approval. |
| Databases | [`databases/`](databases/README.md) | Four SQLite/Python alternatives; draft pending host approval. |
| Numerical and scientific computing | [`numerical/`](numerical/README.md) | Four quadrature alternatives; draft pending host approval. |
| Concurrent workloads | [`concurrency/`](concurrency/README.md) | Serial baseline and nine bounded thread-pool configurations; draft pending host approval. |

Preparation validates and fingerprints artifacts without running candidate
code. Review all code and data, create a host-approved manifest, and then use
the MCP lifecycle for measurement and independent validation. A draft manifest
does not grant approval. The Python adapter samples CPU and memory but does not
enforce those resource limits; only declared timeouts are enforced. No
cross-domain result should be reported until experiments have run through MCP
and their persisted evidence has been retrieved.

Dataset generators write UTF-8 JSON with LF line endings so artifact hashes
remain stable across Windows and Linux checkouts. NumPy-using workloads pin
the NumPy version through a fingerprinted requirements artifact.

The transaction aggregation fixture is synthetic event processing. It does
not embed financial policy or introduce financial assumptions into Marginal's
core engine.
