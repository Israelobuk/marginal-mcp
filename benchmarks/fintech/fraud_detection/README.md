# Synthetic fraud scoring benchmark

This reproducible workload demonstrates leakage-aware model comparison and the
measurement boundaries needed for a transaction-scoring service. The records
and labels are synthetic. Results are a methodology demonstration, not a claim
about real fraud detection.

The adjacent manifest.json is descriptive benchmark metadata; it is not a
Marginal approved-workload manifest. This harness trains scikit-learn pipelines
on chronological partitions and measures them in process. Marginal's approved
worker uses pinned source snapshots and JSON input/expected-output cases, which
is not the same measurement or model-training boundary. Do not point
ApprovalRegistry at this descriptive file.

## Generate and split the data

Run from the repository root with the optional benchmark dependencies:

~~~sh
uv sync --locked --extra benchmarks
uv run python -m benchmarks.fintech.fraud_detection.generate_data \
  --seed 1847 --count 30000 --output /tmp/marginal-fraud/transactions.jsonl
uv run python -m benchmarks.fintech.fraud_detection.split_data \
  --input /tmp/marginal-fraud/transactions.jsonl \
  --output-dir /tmp/marginal-fraud/splits
~~~

Each generated row has a stable transaction ID, UTC timestamp, stable synthetic
customer and merchant IDs, amount, channel, country, prior customer and merchant
transaction counts, and label. Transactions arrive in time order every 45
seconds. The toy label probability is a logistic function of amount, current
hour, cross-border status, a hidden fixed merchant-risk flag, whether the
customer has appeared previously, online channel, and smooth temporal drift.
Labels use a seeded random draw. Entity counters are read before each new
transaction and incremented afterwards. Labels and future events never enter
these counters. The hidden merchant flag is deliberately not a model feature.

The split is deterministic and chronological: first 60% for training, next 20%
for optimization, final 20% for one independent test validation. There is no
shuffle. Features are limited to the transaction fields and prior-only counters
available at scoring time. Customer and merchant IDs are retained for audit
but not encoded as model features. Any scaler is fitted only on the training
partition.

## Run end-to-end

~~~sh
uv run python -m benchmarks.fintech.fraud_detection.run_benchmark \
  --seed 1847 --count 30000 \
  --output-dir /tmp/marginal-fraud/run-1847
~~~

Optional flags: --timed-requests 2000 sets the number of single-row
measurement calls after 100 warm-up calls; --bootstrap-replicates 500
sets the number of contiguous-block resamples for the test average-precision
interval. The generated results.json contains the environment, split counts,
candidate configurations, source hashes, raw per-request latencies, resource
snapshots, optimization frontier, selected/fallback candidate, and independent
holdout evidence. It is an external artifact by default and is not committed as
a static benchmark result.

## Candidates and selection

The workload compares full-feature logistic regression, reduced-feature
logistic regression and a full-feature histogram gradient boosting model.
All use the same train/optimization/test partitions. Logistic preprocessing is
standardization fitted only on train. Models are deterministic for the
specified seed.

Average precision is the primary optimization metric. The decision threshold
is learned on the optimization split by maximizing recall subject to at least
0.80 precision. The estimated candidate frontier maximizes optimization
average precision while minimizing request-latency P99, subject to that
precision target and the illustrative 50 ms P99 limit. If nothing is feasible,
the report records no recommendation and evaluates the optimization-ranked
candidate diagnostically on test without using test data to reorder candidates.
The final threshold is the one already learned on optimization data.

The test split is evaluated once for the chosen (or explicitly diagnostic)
candidate. The average-precision interval uses a seeded bootstrap over
contiguous 100-row blocks to retain some short-range temporal dependence. This
does not capture all entity dependence, regime uncertainty or model-selection
uncertainty.

## Measurement boundaries and limitations

- Quality sample sizes are the complete optimization and final chronological
  partitions. They are separate from the 2,000 request timing samples.
- A timed request includes feature extraction and one predict_proba call. It
  excludes model training, worker/process startup, serialization, storage,
  network and MCP transport.
- P50/P95/P99 are computed from measured single-row request latencies.
  2,000 calls yield only about 20 observations in the upper 1%; P99 is a coarse
  tail estimate, not release-grade precision evidence.
- Throughput is measured over the timed in-process loop; it is not concurrent
  server throughput.
- RSS is a whole-process snapshot after fitting and after holdout inference. It
  includes all fitted models and the dataset and is not an isolated
  per-candidate peak. No dollar cost is stated without metered rates.
- The synthetic prevalence and temporal patterns are chosen for a small
  deterministic fixture. Performance, calibration and the illustrative
  constraints should not be generalized to production.

Python, NumPy, scikit-learn and platform versions plus exact source SHA-256
values are recorded in the generated results file. Rerun with the commands
above to create fresh results rather than copying measurements from another
machine.
