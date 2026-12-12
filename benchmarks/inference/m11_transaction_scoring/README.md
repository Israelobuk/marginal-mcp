# Transaction scoring inference workload

This M11 workload compares four implementations of a fixed six-feature
logistic-regression inference path: the float64 scalar baseline, float32 NumPy
vectorization, scalar float32 arithmetic, and float64 NumPy vectorization.
Each request scores a batch of 1, 16, 128, or 512 synthetic transaction feature
rows. No model download or training is involved.

Optimization and holdout cases use independent deterministic seeds. Each batch
contains features and fixed binary labels for a batch-classification
evaluator, which scores every prediction in the batch. Accuracy is reported
as a quality metric against the generated labels. The fixture's labels are
synthetic and do not establish real fraud detection quality. The evaluator
reports accuracy as a ratio; the host
must set an explicit minimum accuracy constraint when creating an optimization
session. The requested production metrics are function latency (ms), worker
process latency (ms), sampled peak RSS (bytes), and CPU seconds.

The JSON cases are the approved optimization or validation inputs. Candidate
code only sees each request's feature batch. Warmups and repeated observations
help reduce startup effects, but the observation count does not support reliable
P99 tail estimates. Batch throughput can be calculated from batch size and
latency; do not present it as single-event latency. The Python adapter reports
CPU and RSS samples without enforcing OS-level caps.

The NumPy alternatives pin `numpy==2.5.5` in `requirements.txt`, matching the
repository lockfile. Marginal includes this file in the dependency fingerprint.

`generate_data.py` uses separate fixed seeds and does not import or run
candidates:

```powershell
uv run --locked python benchmarks/inference/m11_transaction_scoring/generate_data.py
```

Prepare `manifest-draft.json` with Marginal. Review every source and dataset,
then obtain explicit host approval before candidate execution. Use the actual
MCP discovery, session, repeated benchmark, comparison, Pareto optimization,
independent holdout validation, and evidence retrieval workflow. This is a
fintech-adjacent transaction-scoring example on the same generic workload
contract; no financial assumptions are added to Marginal's core.
