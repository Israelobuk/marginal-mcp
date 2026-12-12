# CPU inference benchmark

This workload compares one fixed six-feature logistic-regression model using a
float64 Python reference and a NumPy float32 vectorized candidate. It is a small
synthetic methodology fixture, not a claim about general model or quantization
performance. The float32 path uses the existing NumPy dependency; no model is
downloaded and no training step is run. The larger M11 workload is in
[`m11_transaction_scoring/`](m11_transaction_scoring/README.md).

## Data and measurement boundaries

- `reference.py` and `float32_vectorized.py` contain the fixed model coefficients
  and are pinned candidate artifacts in `manifest.json`.
- `optimization.json` and `holdout.json` are fixed, independently seeded
  synthetic Bernoulli-label datasets. The holdout seed differs from the
  optimization seed and is intended for independent validation.
- Each input is a batch of 1, 4, or 16 six-value feature rows. Expected outputs
  are class labels; the workload's exact evaluator therefore gates correctness
  without masking numerical differences. Reproducible quality is classification
  accuracy computed against the fixed labels. Numerical drift is reported
  separately as absolute probability difference from float64.
- The manifest's `function_latency_ms` measures candidate function execution
  for one requested batch. `process_latency_ms` includes worker protocol
  request/response overhead. `peak_rss_bytes` is the worker-process-tree sampled
  peak RSS and is a lower-bound approximation, not an exact per-inference
  allocation measurement. Neither latency scope includes model artifact
  acquisition or training; the coefficients are already fixed in the
  candidate code. Batch throughput must be interpreted together with batch
  size, not as single-request tail latency.
- Twelve batches per split provide correctness/holdout fixtures. They are too
  small to support precise P95/P99 tail estimates; report sample-count warnings
  and do not infer production performance.

## Reproduce

From the repository root with the locked environment installed:

```sh
uv run --locked python benchmarks/inference/generate_data.py
uv run --locked pytest tests/integration/test_inference_benchmark.py
uv run --locked python benchmarks/inference/benchmark.py --repetitions 100
```

The generator uses only Python's standard library. Regeneration must leave both
dataset files byte-for-byte unchanged; hashes are pinned in `manifest.json`.
Run each candidate through Marginal's approved `inference-v1` manifest on both
the `optimization` and `holdout` splits to obtain correctness-gated timing and
resource samples. Register each candidate with an empty configuration. Use the
same seed and split for both candidates; choose batch-size cohorts from the
record IDs when reporting throughput. Do not combine worker function latency
with process latency or treat the holdout as optimization evidence.

`benchmark.py` is a supplementary direct-call measurement tool. It reports
actual local batch latency samples, throughput, sampled process RSS, accuracy,
and float32 probability deviation; it excludes MCP and worker protocol costs.
Use Marginal's worker measurements for the controlled end-to-end comparison.

The printed metrics from a real run belong in `docs/results.md` with host,
Python/NumPy versions, experiment IDs, uncertainty and all warnings. This
fixture itself contains no pre-filled or fabricated benchmark results.
