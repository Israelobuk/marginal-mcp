# Reproducible benchmark results

These are measurements from one local acceptance run, not claims of general
performance. The reports preserve actual tool experiment IDs and their stated sample
uncertainty. Re-run on the target machine before using the numbers to make a deployment
decision.

## General software workload: `sort-v1`

- **Session:** `0dbce995-90f5-420f-b377-0d461174b432`
- **Client:** Codex CLI 0.174.0-alpha.17; installed local Marginal plugin and skill
- **Environment:** Windows 11 (10.0.26300), CPython 3.12.13 x64, 16 logical CPUs,
  AMD64 Family 25 Model 117 Stepping 2
- **Policy:** seed 42, two warmups, eight measured observations, exact-output oracle
- **Selection:** minimize `function_latency_ms`; native baseline was the only feasible
  non-dominated candidate under this single objective

| Candidate | Correctness | Optimization experiment | Worker function latency (ms) | Process latency (ms) |
|---|---|---|---:|---:|
| Native baseline | passed | `caa10961-7639-4365-b472-bb15222f3853` | 0.00285 | 0.48435 |
| Alternative | passed | `f923bc88-9b44-40ef-992b-bed0f7d6f3e4` | 0.00420 | 0.27995 |
| Merge sort | passed | `e29e6206-5a64-4587-ac35-937594d89464` | 0.01595 | 0.43175 |
| NumPy candidate | passed | `a8f20b50-c707-4f7d-b001-bc43ddaa296d` | 0.01875 | 0.36575 |
| Incorrect control | failed | `b4b7b9d8-934c-47ae-acf8-bb6647f39f20` | excluded | excluded |

The primary metric estimate is the tool's median worker function latency. The
corresponding 95% seeded percentile bootstrap intervals were 0.0012–0.0185 ms
(native), 0.0015–0.0496 ms (alternative), 0.0013–0.3681 ms (merge sort), and
0.0111–0.0260 ms (NumPy). All tool responses warn that eight observations cannot
support reliable P95/P99 estimates. Process latency gives a different ordering
because startup and teardown dominate these small integer arrays; do not conflate it
with function latency.

Independent holdout validation of the selected native baseline **passed**, experiment
`988eae25-bdd7-49b8-81f0-2aa14fecd592`, with estimated function latency 0.00295 ms
(95% interval 0.0013–0.0189 ms, eight observations). The full session charged six
trials and 2.439 seconds against its 300-second experiment-time limit. The tool's
final retrieval from the previously cached M5 plugin reported validation confirmed
but retained a stale warning that independent validation was pending. M6 clears this
warning when holdout validation confirms and adds a regression assertion to the stdio
integration test.

Reproduction instructions and scope definitions are in
[`benchmarks/algorithms/README.md`](../benchmarks/algorithms/README.md).

## CPU inference fixture: `inference-v1`

This direct local measurement complements the approved-worker integration tests; it
measures candidate calls in process and does not include Marginal's worker or MCP
overhead. The fixed logistic model used 84 optimization rows across batch sizes 1, 4
and 16, with 100 repetitions per batch (1,200 measured calls per candidate). Both
implementations had accuracy 0.785714 on the same rows.

| Candidate | Median batch latency (ms) | P95 batch latency (ms) | Throughput (rows/s) | Sampled RSS increase (bytes) |
|---|---:|---:|---:|---:|
| Float64 reference | 0.0045 | 0.0215 | 852,636 | 122,880 |
| Float32 vectorized | 0.0076 | 0.0127 | 747,670 | 32,768 |

Across the 84 rows, the maximum absolute probability deviation was 8.6429e-8, the
mean was 1.7738e-8, and class predictions did not disagree. These small batch
measurements are noisy and do not show a general speed or quantization benefit. The
environment was Windows 11 (10.0.26300), CPython 3.12.13 and NumPy 2.5.5. The
approved-worker integration tests separately exercised both candidates on the
optimization and independent holdout splits.

## Synthetic fraud workload: `fraud-detection-synthetic-v1`

The standalone runner generated 30,000 seeded synthetic transactions (`seed=1847`)
with 695 positives (2.3167%). Chronological partitions contained 18,000 training,
6,000 optimization and 6,000 final test rows. The models and scaler were fit only on
the training partition; thresholds and candidate assessment used optimization data.
Each model used 100 warmup calls and 2,000 measured single-row requests; timing
includes feature extraction and `predict_proba`, but excludes training, process
startup, serialization and MCP transport.

| Candidate | Optimization AP | P99 request latency (ms) | Precision at learned threshold | Recall |
|---|---:|---:|---:|---:|
| Full-feature logistic regression | 0.04455 | 0.49272 | 0.1600 | 0.03279 |
| Reduced-feature logistic regression | 0.04671 | 0.54041 | 0.3333 | 0.00820 |
| Full-feature histogram gradient boosting | 0.03445 | 1.19358 | 0.06593 | 0.04918 |

No candidate met the declared 0.80 optimization precision target, so the run returned
no feasible recommendation. The reduced-feature logistic model had the highest
optimization average precision and was evaluated **diagnostically** on the untouched
test partition; it was not promoted as a feasible choice. Test AP was 0.03082 (95%
contiguous 100-row block-bootstrap interval 0.02191–0.04631; 500 resamples), ROC-AUC
0.63937, and precision/recall at the optimization-selected threshold (0.81824) were
both 0. Its holdout P99 latency was 0.52694 ms, below the illustrative 50 ms latency
limit, while the quality constraint remained unmet. P99 has only about 20 observations
in the upper 1% and is coarse. Whole-process RSS was 151,146,496 bytes after fitting
and 151,400,448 bytes after holdout; these snapshots include every fitted model and
the dataset, not isolated per-candidate peaks.

The run took 4.86 seconds on Windows 11 (10.0.26300), CPython 3.12.13, NumPy 2.5.5,
scikit-learn 1.10.0 and psutil 7.2.2. The generated raw result, including per-request
latencies, was saved outside the repository at
`%TEMP%/marginal-mcp-m6/fraud-1847/results.json`. This fraud manifest is descriptive
metadata for the standalone training/selection workflow; it is not accepted by
Marginal's host approval registry. The generic approved-worker API is separately
demonstrated by `sort-v1` and `inference-v1`. Synthetic measurements make no claim
about production fraud detection.

## Release acceptance

`uv build` produced a wheel and source distribution. Both include the SQL database
migration; the wheel includes the MIT license file. The wheel was installed with its
runtime dependencies into a fresh Python 3.12.13 environment and reported
`marginal 0.1.0`. A clean-install stdio client discovered all eight tools, created a
session, registered the native baseline, benchmarked it, optimized, validated it on
holdout, and retrieved the persisted session. Session
`babfaa1b-1770-4768-acb3-172fa9ac2fc1` finished with confirmed validation; benchmark
experiment `8ce03a27-1e4a-4980-8687-50dcd2ef9be3` and holdout experiment
`d2941d0f-f9ae-42fc-9aa7-9903632d7781` were recorded.

The portable plugin archive was built and checked for the local marketplace metadata,
MCP manifest, skill, lockfile, migration and approved fixture artifacts. The archive
excludes host configuration and local database files. After extraction, its exact
`uv run --locked --project <PLUGIN_ROOT> marginal serve --config <host-config>` launch
was exercised through stdio MCP: all eight tools were discovered and the client
completed benchmark, optimization, holdout validation and retrieval. That run used
session `c4837b86-8314-4283-a641-f6843ed4a6f8`, benchmark experiment
`35612aa3-fe13-4ee8-9fd5-f9a78423623d` and validation experiment
`607576b0-644f-45b6-89be-33b5c1dba88e`. The zip and test database were kept in the
temporary release-check directory rather than committed.

Final local checks on the M6 branch: `uv run --locked --offline --extra benchmarks
pytest -q -rs` reported **138 passed, 1 skipped**. The skip was the symlink-escape
test because symlink creation is unavailable in this Windows environment. Ruff check,
Ruff format check, strict mypy on `src/marginal`, the dependency lock check, and source
and wheel builds passed.

## M7 adaptive-search policy simulation

The reproducible runner is `benchmarks/adaptive/run.py`. It compares Optuna 4.9.0
multi-objective TPE with a seeded random policy and an exhaustive grid policy. The
synthetic search space is an 8-by-8 integer lattice (`x`, `y` in -4 through 3); all
policies receive exactly 64 search trials per replicate. A configuration is feasible
when `x + y >= 1`. The search objective is mean squared distance to 64 seeded target
pairs drawn around `(1.1, 1.8)` with standard deviation `0.55`. Optuna receives the
objective and the separately declared synthetic evaluation-cost model
`0.001 + 0.0002 * (abs(x + 1) + 0.8 * abs(y))` seconds as separate minimization
objectives, with the feasibility violation as a constraint. The cost values are a
deterministic simulation input, not measured candidate runtime or infrastructure
charges.

Each of eight replicates uses a different search seed and an independently seeded
test split of 64 target pairs from the same declared distribution. Search completes
before test targets are generated. Each selected feasible configuration is then
scored on the held-out split. A feasible grid oracle is computed on that split after
search solely to calculate test regret; its 64 evaluations are outside the equal
search budget and are never provided to a policy. The exhaustive policy enumerates
all 64 configurations on the search split. Random search samples with replacement.

Run on Windows 11 (10.0.26300), CPython 3.12.13, seed `20261210`:

| Policy | Search trials per replicate | Unique configurations median | Synthetic search-cost median (modeled seconds) | Held-out regret median (range) | Feasible held-out selections |
|---|---:|---:|---:|---:|---:|
| Optuna TPE | 64 | 34.5 | 0.10616 | 0.000000 (0.000000–0.604375) | 8/8 |
| Seeded random | 64 | 42 | 0.10922 | 0.000000 (0.000000–0.951127) | 8/8 |
| Exhaustive | 64 | 64 | 0.11008 | 0.000000 (0.000000–0.000000) | 8/8 |

Per-replicate held-out regrets were TPE `[0, 0, 0, 0, 0.604375, 0, 0.597012, 0]`,
random `[0.951127, 0, 0.717825, 0, 0.604375, 0, 0, 0]`, and exhaustive all zero. The
median regret ties at zero, while exhaustive has zero regret in all eight replicates.
This run therefore does not demonstrate an adaptive-policy improvement. TPE also
revisited configurations more often than random in this workload and has visibly
higher policy overhead: median control-plane wall time was 0.112556 seconds for TPE,
0.001552 seconds for random and 0.001261 seconds for exhaustive. These wall times
cover policy/search-loop work on this machine, not candidate runtime, and are not a
portable performance comparison.

Reproduce with `uv run --locked --extra adaptive python -m benchmarks.adaptive.run
--replicates 8 --grid-size 8 --samples-per-split 64 --seed 20261210`. The simulation
is a small convex synthetic problem with one deterministic feasibility boundary. It
does not establish behavior on noisy, high-dimensional or real workloads, nor does
the modeled cost represent actual machine time. The exhaustive policy is an oracle
for this intentionally enumerable lattice; no recommendation should be inferred
outside the evaluated configurations. Optuna currently emits an experimental-API
warning for its constrained-sampling callback.

## M8 learned-model gate assessment

M8 is deferred. Current measured evidence covers a small number of distinct software
and inference workloads, and the recorded environment does not provide diverse
hardware. The M7 adaptive-policy run is a synthetic single-boundary simulation, not
additional real workload evidence. This is insufficient to assess cross-task or
cross-hardware calibration, out-of-distribution uncertainty, and model overhead. Do
not fit or ship a learned performance model from this evidence. Reassess after Marginal
collects a materially broader set of high-quality experiments across tasks and
hardware, then begin with tree or Gaussian-process baselines as the plan specifies.

## M9 general-purpose workloads

The demonstrations use three newly initialized project directories, the installed
Codex client with the Marginal MCP configured, and locally prepared manifests that
were explicitly host-approved before candidate execution. Candidate scripts and
fixture data are pinned by the exact manifest hash; results are also summarized in
[`examples/m9/README.md`](../examples/m9/README.md).

| Workload | Session | Optimization experiments | Holdout experiment | Result |
|---|---|---|---|---|
| Sort (`m9-sort-local-v1`) | `ae6c37b7-2c45-4512-8118-b1c077f9c743` | Built-in sort `7cce861d-714d-4eed-8a17-a408c5a648b1`; merge sort `9aa8e6b8-ebba-4061-bf8e-ebd19a5d0f08` | `583d09a9-6800-4af6-95b5-b35c65f3d836` | Built-in sort selected and confirmed. Both candidates passed exact output checks. |
| Classification (`m9-linear-classifier-local-v1`) | `49873883-5c2a-47ca-ba84-720a323e43cf` | Probability threshold `ccc4ccc7-6c5c-4b69-9ea9-2dd643893860`; logit threshold `b57fed93-1328-497f-b4c7-cbfc723cbbc1` | `68c75f14-803c-4f85-84a6-b493ae42eb71` | Logit threshold selected and confirmed. Both candidates passed correctness and accuracy >= 1.0 on the approved fixture. Optimization used 64 reps (approved max); validation used default 32. |
| SQLite aggregate (`m9-sqlite-region-aggregate-v1`) | `0384340e-7cd0-4494-b8e4-e9198f8d31f2` | Table scan `a7cfdf03-00e9-4637-9730-af684a4e0f9d`; region index `b600a084-f917-4bb7-9a1d-21473370d5c0` | `db9b99dc-5567-4ac9-9c28-871c47546438` | Region index selected and confirmed. All candidates passed exact output checks. |

Selected measured function latencies were 0.02175 ms for sort, 0.0011 ms for
classification inference, and 0.33745 ms for the indexed SQLite query on the
optimization split. Corresponding holdout estimates were 0.02025 ms, 0.0011 ms,
and 0.37905 ms. The classification workload's accuracy estimate and interval
were 1.0 and [1.0, 1.0] on the fixed local data. That interval is based on two
repeated quality blocks; it does not estimate generalization to unseen data.
Algorithm and SQLite used eight repetitions per candidate. All three sessions
used no more than three trials and 90 seconds of declared budget; their observed
charged time was under two seconds each. P95/P99 tails are unreliable at the
sample counts used.

Environment: Windows 11 (10.0.26300), CPython 3.12.13, AMD64. The Python adapter
has a 30-second experiment timeout, but Windows Python execution has no OS-level
CPU or memory cap; RSS and CPU samples are measurements, not enforcement. No
general hardware performance claim is implied.

## M10 controlled agent evaluation status

No agent trials were run for M10 during implementation. In particular, there are
no measured A/B comparisons, agent traces, token totals, or Marginal overhead
results to report. A no-model Windows MXC canary later verified denied reads to
14 protected manifest, holdout, final-evaluation, and scorer files with Codex
CLI 0.177.3; that CLI's ChatGPT authentication and endpoint diagnostics also
passed. The exact provider-resolved version for the approved model remains
unavailable, so the pilot has not run. The trusted Condition C adapter is
implemented but has not been run as a pilot. Task fixtures remain
repository-visible and are protected only by the tested OS boundary. See
[`evaluation-methodology.md`](evaluation-methodology.md) for controls, supported
claims, and the remaining execution gates.

## M11 cross-domain benchmark status

M11 workloads cover algorithms/data structures, transaction event processing,
machine-learning inference, database aggregation, numerical integration, and
concurrent shard processing. On December 12, 2026, the refreshed cached
Marginal MCP server verified all six host approvals and exact manifest
fingerprints, then ran the approved candidates with deterministic clients.
Optimization and holdout results were retrieved again through MCP and matched
the persisted experiment IDs and result payloads in DuckDB. The final sessions
and per-size analysis are retained in
[`docs/evidence/m11-results-2026-12-12/`](evidence/m11-results-2026-12-12/).

Throughput is a generic first-class metric. Approved dataset records declare a
positive `work_units` count and the manifest declares the unit. Marginal
computes and persists function-scoped and/or process-scoped throughput from the
same measured intervals as the corresponding latency metrics. The existing
metric-based comparison and optimization objective interfaces can use either
throughput metric. CPU seconds and peak RSS are sampled observations, not
enforced CPU or memory limits. The host enforces the declared runtime deadline.
The planned repetition counts do not establish reliable P99 tails.

The manifest hashes below identify the exact bytes reviewed and approved by
the host and verified by the actual MCP server before execution. Candidate
source, dependency and data file digests were checked against disk. See
[`m11-approval-review.md`](m11-approval-review.md) for the complete inventory
and execution/resource policy. Objectives and hard constraints are described
with the measured session results.

| Category | Workload | Main alternatives | Input variation | Prepared manifest SHA-256 |
|---|---|---|---|---|
| Algorithms | `m11-sorting-scalability-v1` | Built-in, merge, heap, NumPy, incorrect control | 256, 8,192, 65,536 values; random and duplicate-heavy | `c1b2f52c410afd56e0151e2950d09743ed55e72aa0c4384d1fd20342745164b0` |
| Data processing | `m11-transaction-event-aggregation-v1` | Materialized, fused, chunked, sorted groups | 512, 2,048, 8,192 events | `91ec54077b410d25cb565b67e0c9406da2faa380e05e2e74ad5f8a16f0e4a22f` |
| Inference | `m11-transaction-scoring-inference-v1` | Float64 scalar, float32 vectorized/scalar, float64 vectorized | Batch sizes 1, 16, 128, 512 | `32fde62c95236d3f53ef7dd88f43f9792f60107f156983fc544700ce25f62e9c` |
| Databases | `m11-sqlite-region-aggregation-v1` | Table scan, region index, covering index, Python aggregate | 1,000, 5,000, 20,000 rows | `6c1e79f47c697ce891a48d8cb84c5c962ab65b4742c520dd1c39bbc8064f012b` |
| Numerical | `m11-numerical-integration-v1` | Scalar, compensated, chunked NumPy midpoint, trapezoid | 256–65,536 intervals across independent ranges | `804d85bb043ebb3c839c9519de8c6255be27ca3c6348fade8004740ea4cd4ec0` |
| Concurrency | `concurrent-shard-aggregation-v1` | Serial baseline, thread pool with 9 worker/batch combinations | 8–64 shards; 512–4,096 values per shard | `470c95d5b3859942ec4953069fc89a96ef3cef7a0223d69aebb4d062bed6ea0b` |

The inference evaluator scores generated synthetic labels, not a real
transaction-risk outcome. The approved workload declared no accuracy floor, so
accuracy was measured and maximized as an objective but not used as a minimum
quality constraint. For the
database workload, the function-latency interval includes initialization
(table creation and row loading), index creation only for indexed candidates,
and query execution. The process interval also includes the worker protocol
round trip. Protocol v1 does not separately time those database phases, so
query-only latency and index storage size remain unavailable. Thread-based
parallelism may regress on CPU-bound Python because of the GIL. Preserve these
limitations and any later unfavorable or inconclusive findings.

### M11 actual MCP experiments (December 12, 2026)

The final corrected pass used Windows 11 10.0.26300, CPython 3.12.13, AMD64,
and the Python execution adapter. All six approved manifest hashes in the
table above matched both the unchanged host configuration and the live MCP
`list_workloads`/`describe_workload` responses. Every manifest-approved
implementation/configuration was registered and benchmarked with its fixed
seed and default repetition count. The incorrect sorting control and
trapezoid integration alternative failed correctness and were excluded from
the feasible frontier. No candidate timed out. No session declared a numeric
CPU, memory, or accuracy floor; exact correctness and the manifest runtime
deadlines were the applicable hard gates. CPU and memory remained sampled
observations, not enforced limits.

| Workload | MCP session | Benchmarked | MCP Pareto frontier | Holdout validations |
|---|---|---:|---|---:|
| Sorting | `2f3a142d-02d3-475f-8384-4122ac0a9c67` | 5 | Built-in, heap, NumPy | 3 confirmed |
| Event aggregation | `d7e30d7d-65a6-4e28-ad21-0026343ebcf7` | 4 | Fused, chunked, sorted groups | 3 confirmed |
| Inference | `3482989b-ab1a-4d67-acfd-3486b5c5f084` | 4 | Float64 reference, float64 vectorized | 2 confirmed |
| SQLite aggregation | `ff7de736-778a-4748-ba18-37f9e20fb102` | 4 | Python aggregate (selected) | 1 confirmed |
| Numerical integration | `ce1ccc42-deab-4cf3-9bd6-eb238b74726f` | 4 | Baseline midpoint, NumPy chunked, compensated midpoint | 3 confirmed |
| Concurrent aggregation | `71c8b976-bbde-4961-9716-c53526b83cab` | 10 | Serial plus 8 of 9 thread-pool configurations | 9 confirmed |

The multi-objective frontiers do not force a winner when latency, throughput,
CPU and memory trade off. SQLite Python aggregation was the only unique
frontier point and was selected by MCP. All frontier alternatives were
validated on the independent holdout. The additional per-size latency and
throughput Pareto sets are in the retained analysis JSON.

The table below preserves the point estimates and intervals from the reviewed
M11 analysis for audit. A post-review mathematical audit found five latency
intervals whose upper bounds exceed the maximum possible 100% reduction for
non-negative latency. Those five intervals are withdrawn, not clipped. The
analysis bundle retains only experiment-level aggregates and cannot reproduce
the paired per-case ratio bootstrap; therefore the remaining percentage
intervals and the paired percentage point estimates have not been independently
recalculated from raw observations. Do not use this table's percentage
comparisons for confirmatory claims until raw paired observations are retained
and the analysis is rerun. The persisted experiment aggregates, correctness,
Pareto and independent holdout results remain available as recorded evidence.

| Workload / size | Candidate | Function latency improvement vs baseline (95% CI) | Function throughput improvement (95% CI) |
|---|---|---:|---:|
| Sorting / 256 | NumPy | +24.6% [2.2, 47.0] | +13.8% [12.0, 15.5] |
| Sorting / 8,192 | NumPy | +60.8% [16.2, 105.4] | +42.3% [31.0, 53.5] |
| Sorting / 65,536 | NumPy | +46.6% [33.5, 59.8] | +143.8% [143.6, 144.0] |
| Events / 512 | Chunked | +8.5% [0.2, 16.8] | +8.5% [−3.3, 20.2] |
| Events / 2,048 | Sorted groups | +49.2% [29.4, 69.0] | +84.1% [53.9, 114.2] |
| Events / 8,192 | Fused | +40.2% [31.6, 48.9] | +78.6% [39.1, 118.2] |
| Inference / batch 1 | No alternative improved both measures | None | None |
| Inference / batch 16 | No alternative improved the baseline | None | None |
| Inference / batch 128 | Float64 vectorized | +17.3% [12.6, 49.1] | +23.4% [19.2, 50.0] |
| Inference / batch 512 | Float64 vectorized | +58.9% [41.4, 64.1] | +90.0% [78.3, 108.6] |
| SQLite / 1,000 | Python aggregate | +94.5% [94.0, 95.0] | +1,862.9% [1,835.2, 1,890.7] |
| SQLite / 5,000 | Python aggregate | +96.1% [92.6, 99.5] | +1,453.2% [1,395.2, 1,511.2] |
| SQLite / 20,000 | Python aggregate | +96.2% [89.4, 103.0] | +1,351.6% [1,342.9, 1,360.3] |
| Numerical / 256 intervals | NumPy chunked midpoint | +11.6% [3.6, 41.4] | +14.3% [3.7, 35.3] |
| Numerical / 4,096 | NumPy chunked midpoint | +86.5% [74.8, 106.9] | +640.5% [601.8, 845.3] |
| Numerical / 32,768 | NumPy chunked midpoint | +92.2% [90.2, 108.1] | +1,232.3% [1,126.5, 1,517.0] |

The following latency intervals are specifically invalidated by the bound
check: sorting/8,192 NumPy function latency; SQLite/20,000 Python aggregation
function latency; numerical/4,096 NumPy chunked midpoint function latency;
numerical/4,096 NumPy chunked midpoint process latency; and numerical/32,768
NumPy chunked midpoint function latency. Their original values remain above
unchanged in `statistical-analysis.json`; the machine-readable audit is
`m11-relative-analysis-correction.json`. This audit does not replace or edit
the prior MCP evidence.

Process latency and process throughput were measured and persisted alongside
worker-only metrics. Process latency includes worker startup/teardown and the
protocol round trip, so small workloads can have a different ranking. For
example, the best point estimate for process latency improved 8.0% for NumPy
sorting at 8,192 values (95% CI 6.1–10.0%), 20.0% for chunked events at 2,048
(8.8–31.2%), 30.2% for Python database aggregation at 20,000 rows (7.0–53.5%),
and 85.6% for NumPy midpoint integration at 32,768 intervals (85.0–99.4%).
At the best inference point (float64 vectorized, batch 1), the 6.8% process
latency improvement interval crossed zero (−3.3–24.3%). The recorded best
concurrency point estimates also have one independent case per size and are
not inferential evidence. These are size-specific process-scope comparisons,
not a separate implementation selection; all process-scope per-candidate
estimates, intervals and throughput are in the retained
[`statistical-analysis.json`](statistical-analysis.json).

For concurrency, the thread pool was slower at 4,096 values in each of the
nine tested configurations. Some points were faster at 32,768 and 131,072,
but improvements were small and inconsistent at 262,144 (the largest point
was +0.2%). Each concurrency size has one distinct input case repeated six
times; its latency/throughput intervals cannot support a general crossover
claim. No concurrency configuration was selected. This workload needs more
independent cases per size before claiming a crossover or winner.

The inference accuracy estimate on the optimization split was 0.9137 (95% CI
0.9100–0.9174, two quality blocks); holdout accuracy for the two frontier
implementations was 0.9117 (0.9110–0.9124, two quality blocks). These scores
describe only the generated fixture and do not establish transaction-risk
quality. Sampled whole-experiment CPU and peak RSS also showed trade-offs: the
NumPy sorting candidate used about 15.7% more terminal sampled CPU and 28.0%
more sampled peak RSS than built-in sort; vectorized float64 inference used
about 81.0% more sampled CPU and 33.9% more sampled peak RSS than the scalar
float64 reference; Python database aggregation used about 29.7% less sampled
CPU and 6.2% less sampled peak RSS than table scan. These resource figures are
single experiment-level observations, not per-size measurements or confidence
intervals.

The block-bootstrap implementation now supports unequal repetition counts
per independent input case. Measurement pairing retains the original case ID
instead of assigning each repeated sample a distinct independent-block ID.
The worker frame default was raised to its existing 16 MiB hard cap after the
approved concurrency input was shown to require about 1.94 MiB. The earlier
failed concurrency attempts and the pre-correction sessions remain in the
host database; they are retained as superseded execution failures and were not
used to calculate final results. See the evidence bundle for those IDs and
reasons.

The exact database scope remains important: function latency includes table
initialization and row loading, index creation for indexed candidates, and
query execution. Protocol v1 does not report separate phase timings. CPU
seconds and peak RSS are sampled by the Python process-tree monitor; they are
not OS-enforced resource ceilings. The host enforces the 20/30-second
per-experiment deadline. Results are from one Windows host, and no P95/P99
claim is supported.

The M11 branch passed GitHub Actions checks on both `ubuntu-latest` and `windows-latest`, including locked dependency sync, Ruff check and format, strict mypy, the full coverage-enabled test suite, source/wheel builds, installed-wheel smoke test, and the Linux digest-pinned Docker probe. Local Windows reported 317 passed and 5 environment skips. PR #27 was merged to `main` with a merge commit after all four Ubuntu/Windows push and pull-request checks passed. The owner has reviewed and accepted M11. A subsequent audit withdrew five mathematically impossible latency intervals listed above. The original host database raw observations were later recovered read-only and reanalysed with a paired ratio-of-means block bootstrap; see the M12 correction section and retained raw-data evidence. The earlier reviewed artifacts remain unchanged. M8 and M10 remain deferred.

## M12 adaptive experimentation status

M12 is in progress on `milestone/m12-cost-aware-adaptive-experimentation`. The MCP decision path applies experiment-count, cumulative charged-execution-time, wall-clock, and per-candidate repetition budgets; persists each choice with rationale, estimated cost, uncertainty, feasibility probability, seed, and budget; and rechecks its execution ceilings at the approved benchmark boundary. It uses cost-normalized expected improvement for one declared primary objective after baseline and initial candidate coverage. Ordinary measured Pareto analysis remains authoritative for all declared objectives.

A controlled, reproducible synthetic policy simulation was run over 12 paired seeds, 8- and 16-arm spaces, two synthetic input scales, and budgets equal to one and two observations per arm. It compares this policy with exhaustive, random, greedy, uniform repetition, and cost-unaware TPE. The complete per-seed runs, independent synthetic holdout observations, and paired bootstrap intervals are retained in [`evidence/m12-adaptive-2026-12-12/controlled-comparison.json`](evidence/m12-adaptive-2026-12-12/controlled-comparison.json); reproduction and limitations are in [`benchmarks/adaptive/README.md`](../benchmarks/adaptive/README.md). At the one-observation-per-arm budget, the adaptive policy covers every candidate and therefore uses the same number of experiments as exhaustive search. At twice that budget, it uses the full larger budget after coverage, while exhaustive stops after one observation per arm. Thus this run establishes no experiment-count or total-cost savings. Some synthetic runs reached feasible or high-quality arms earlier in the seeded order, but those timing results are model-dependent and do not establish real workload improvement. Policy overhead was measured on this Windows host; candidate costs and outcomes were deterministic synthetic values.

For a concrete scenario only, with 16 arms, 4× modeled input scale and a 32-experiment cap, the paired adaptive-minus-exhaustive effect on time to first feasible candidate was −5.25 experiments (95% paired bootstrap CI −5.75 to −4.67); time to a high-quality candidate was −5.00 experiments (CI −6.67 to −3.08). This earlier discovery came with 16 additional experiments (CI 16 to 16), 1.141 additional synthetic execution seconds (CI 1.013 to 1.242), and 7.16 ms additional median optimizer overhead (CI 6.15 to 8.27). The final frontier regret and recovery matched exhaustive in this scenario. These effects describe only the artificial landscape, and the added work makes them unsuitable as a general efficiency claim.

### Actual MCP policy evaluation (December 12, 2026)

The cached Marginal capability was refreshed while retaining the host-owned configuration. A deterministic stdio client queried the active Marginal MCP server and confirmed that the server exposed one approved workload, `sort-v1`, with manifest SHA-256 `1efc7212afef0d70aa54e8d6885864de1df5dfd731d45cf5f2b53f5848ad9df6`, five approved candidate references, eight optimization input cases, exact correctness evaluation and pinned input seed 42. The previously discussed six M11 workload approvals were not present in this live server catalog, so no M11 manifest was changed or executed under a substitute identity.

The corrected actual comparison used the native baseline and all four alternatives (including the incorrect control), six policies (adaptive cost-aware, exhaustive, random, greedy, uniform repetition and cost-unaware TPE), budgets 5 and 10, and three search seeds: 36 sessions total. Each measured 4 repetitions; every session also ran one independent holdout validation. There were 255 benchmark records (225 correct and 30 incorrect-control failures) and 36 confirmed holdouts. The independently selected candidate was native in all 36 sessions; each holdout confirmed that selected baseline. The incorrect implementation remained infeasible. All stored benchmark and holdout experiment IDs matched a fresh `get_session` response for every session; 36 sessions and their adaptive decisions were reread through MCP, and the separate raw measurement analysis used a read-only DuckDB connection. The complete request/response and session records are retained in [`evidence/m12-adaptive-2026-12-12/approved-sort-mcp-comparison.json`](approved-sort-mcp-comparison.json); fresh readbacks and paired analyses are in [`evidence/m12-adaptive-2026-12-12/actual-policy-analysis.json`](actual-policy-analysis.json).

All policy sessions used the same host-pinned data seed, so the three search seeds measure policy scheduling variation rather than independent workload datasets. Paired metric comparisons use the eight input-case blocks per session. These are exploratory intervals, not broad workload-generalization estimates. With a budget of 5, adaptive and exhaustive each evaluated five candidates. Adaptive-minus-exhaustive charged execution time was +0.177 s (paired 95% bootstrap CI −0.080 to +0.687; three search seeds); optimizer overhead was +0.115 s (CI +0.112 to +0.118). At budget 10, adaptive used all ten trials while exhaustive stopped after one pass at five: +5 experiments (CI +5 to +5), +2.490 charged seconds (CI +2.248 to +2.844), and +0.302 s optimizer overhead (CI +0.277 to +0.339). The policy therefore demonstrated no savings in this actual study. Across the exhaustive five-trial runs, no alternative showed a supported function-latency improvement over native; the very short sort cases produced large and noisy relative slowdowns for alternatives. The measured Pareto sets varied with seed/order, but native was always MCP's lexicographic selection. No implementation crossover can be established from one pinned dataset seed and eight cases.

The live workload exposes function latency, process latency, CPU seconds and peak RSS only. It has no throughput metric or quality score beyond exact correctness, and its `resource_limits` are empty. CPU and RSS are sampled process-tree observations, not enforced caps; workload/session deadlines and adaptive trial, charged-time, wall-clock and repetition budgets are enforced. The separate process timer includes protocol/startup overhead. The sort workload covers multiple fixture sizes, but available independent blocks do not support a robust size-crossover claim. The report retains negative, failed, noisy and inconclusive observations rather than interpreting them as gains.

This actual run does not satisfy the requested six-workload cross-domain evaluation: the active MCP server offered only `sort-v1`. M12 remains incomplete pending the six approved M11 workloads being visible through the live server, precision-aware stopping for `minimum_confidence`, and restart/replay and failure-path verification. Local Windows verification passed: 327 passed, 5 skipped, 80% total branch coverage; Ruff check/format, strict mypy (43 source files), and sdist/wheel builds passed. The M12 branch was pushed without rewriting history, and [GitHub Actions run #105](https://github.com/Israelobuk/marginal-mcp/actions/runs/49061253746) passed on Ubuntu and Windows, including the Linux Docker probe. M8 and M10 remain deferred, and M13 must not begin before review. See [`adaptive-methodology.md`](adaptive-methodology.md) and the evidence README for reproduction details.

### M12 configuration and policy follow-up (December 12, 2026)

The prior actual-policy report used a stale isolated host configuration and therefore does not describe the approved MCP catalog. A read-only `marginal doctor` check against the existing host-approved configuration verified seven pins, including all six unchanged M11 manifest hashes. A deterministic stdio client launched the current repository server with that exact configuration and retrieved all seven as `approved`. No approval, manifest, or host configuration changed. The six M11 candidate sets are visible through the actual MCP server. The earlier 36-session sort-only study remains preserved as a sort-only study under the isolated configuration; it is not cross-domain evidence.

The proposal API now supports `full_coverage` (default) and explicit `budgeted_subset` exploration. The latter requires a positive cap and leaves other approved candidates untested and unknown. Exploration and repetition proposals both check estimated affordability. Incumbent selection includes the best correct measured candidate even after its repetition cap. Constraint inputs are checked and missing constraint evidence no longer receives a fabricated 50% feasibility probability. A finite candidate-by-repetition Bonferroni adjustment now uses `minimum_confidence` for a normal-model upper-improvement gate and explicit practical-improvement threshold. Its assumptions are normality and independent observations; this is not an anytime-valid method for arbitrary dependent or non-normal data. Estimated cost is an admission estimate. Count, charged runtime, wall clock and repetition budgets remain host-enforced; CPU and RSS are sampled observations, not enforced ceilings.

A real stdio integration test confirms that a persisted adaptive decision is visible after restarting the server against the same database, that its seeded proposal replays, and that its immutable budget cannot be reset. Interrupted execution, full budget exhaustion, concurrent duplicate requests and recovery with an active reservation still need coverage. The proposal still optimizes one declared primary objective and does not implement EHVI; broad measured cross-domain evaluation is needed before deciding whether that smaller method is adequate for Pareto-oriented use.

The M11 raw-data audit found the original observations in the host database. Read-only analysis used six final sessions, 31 benchmark records, 3,176 raw metric samples, and 10,000 seeded bootstrap resamples of paired input-case blocks. Examples across all sizes: sorting NumPy function latency +54.5% (95% CI +45.1 to +59.9; 6 independent cases) and throughput +75.4% (+27.3 to +113.8); SQLite Python aggregation function latency +93.5% (+93.1 to +94.1; 6 cases) and throughput +1,548.5% (+1,403.0 to +1,720.6); chunked NumPy integration function latency +91.6% (+89.0 to +92.5; 16 cases) and throughput +689.0% (+435.1 to +943.5). Most workloads still have few independent cases, so these aggregate effects do not establish broad generalization or every size-specific result. The five impossible latency intervals remain withdrawn. Raw observations and the reanalysis are retained in `docs/evidence/m11-results-2026-12-12/`.

Windows verification so far: the complete suite before the new restart integration case passed 331 tests with 5 skips and 80% branch coverage; the new restart test passed separately. Ruff and strict mypy passed, including the 44 package source files. A final full-suite rerun, package builds, Linux/Windows CI, expanded six-workload policy evaluation, multiobjective policy justification and remaining failure/recovery checks remain open. M12 is incomplete; M8 and M10 remain deferred, and M13 must not begin before owner review.

### Fresh actual-MCP M12 policy study using the approved configuration (December 12, 2026)

After correcting the configuration path, the deterministic sort-only policy study was rerun through the actual MCP server using the existing seven-pin host-approved config. The workload and candidate fingerprint were rechecked by MCP. The 36 sessions cover six policies, budgets 5 and 10, and three policy seeds. The run persisted 255 benchmark records (225 correct and 30 incorrect-control failures) and 36 holdout validations. A fresh `get_session` read matched all benchmark and holdout experiment IDs for all 36 sessions; 30 pairwise `compare` calls and a read-only raw-database analysis were retained. The complete run is `evidence/m12-adaptive-2026-12-12/actual-policy-study-active-config.json`; corrected fresh readback and analysis are `evidence/m12-adaptive-2026-12-12/actual-policy-readback-active-config-corrected.json`. The earlier isolated-config output is preserved unchanged.

At budget 5, adaptive and exhaustive both used five trials; adaptive charged runtime was +0.062 seconds (paired 95% CI +0.001 to +0.169 across three policy seeds), and its optimizer overhead was +0.122 seconds (CI +0.110 to +0.133). At budget 10, adaptive used five more trials than exhaustive and charged +3.155 seconds (CI +2.811 to +3.438); optimizer overhead was +0.354 seconds (CI +0.341 to +0.366). The observed frontier-recovery fraction was 0.667 for adaptive versus 1.0 exhaustive at budget 5, and 0.778 versus 1.0 at budget 10. Each selected candidate was the native baseline, and all 36 independent holdout validations confirmed it. The greedy comparison policy selected only the baseline repeatedly, so it did not compare alternatives.

The three correctly implemented alternatives (alternative, merge sort and NumPy) had slower function-latency estimates than native in all three exhaustive budget-5 runs; each per-run paired 95% interval across eight input cases remained below zero improvement. Relative slowdowns are very large because sub-millisecond timings amplify timer noise. The incorrect control failed correctness and remains excluded. This sorting contract exposes function/process latency, CPU and peak RSS, but no throughput or numeric CPU/RSS caps; CPU and RSS are sampled, and correctness is the only quality outcome. The fixture's seed is fixed at 42, so the three optimizer seeds are not independent datasets. No size crossover is established.

The readback's signed hypervolume comparison is named `mean_hypervolume_exhaustive_minus_policy`: it is computed from noisy in-sample points against the exhaustive one-pass frontier and can be negative. It is not true frontier regret. Three policy seeds also make the paired intervals exploratory. This actual run shows no trial or cost savings from adaptive full coverage on `sort-v1`; it does not establish cross-domain performance or six-workload M12 policy behavior.

### Actual six-workload MCP policy evaluation (December 13, 2026)

Using the original host-approved configuration, the actual Marginal MCP server verified all six unchanged M11 manifest hashes before the deterministic client created sessions. The study compared adaptive full coverage, adaptive budgeted subset and fixed order at half/full candidate-arm budgets with two policy seeds. It covered concurrency, numerical integration, sorting, SQLite aggregation, event aggregation and transaction inference, with 4–10 registered arms per domain. The host-pinned dataset seed was preserved.

The retained run contains 72 sessions, 276 candidate executions, 72 selected-candidate holdout validations, 72 fresh MCP session readbacks and 72 paired comparisons over the measured candidates. All holdouts passed correctness. Fourteen incorrect/infeasible candidate executions and 130 indeterminate candidate-session classifications remain visible. The complete session data and readback are `evidence/m12-adaptive-2026-12-12/cross-domain-policy-study.json` and `cross-domain-policy-readback.json`; paired intervals, per-session Pareto estimates and cost/selection summaries are in `cross-domain-policy-analysis.json` and `.md`.

Candidate-level paired 95% intervals are bootstrap intervals over repeated workload cases. Only two policy seeds and one pinned input seed were used per condition, so policy-level ranges are descriptive. Full-coverage adaptive used the same experiment count as fixed order at matched budgets and showed no consistent charged-execution-time savings. Budgeted subset can leave untested candidates indeterminate. No baseline-relative M12 policy improvement is claimed. Adaptive acquisition remains scalar latency; there is no EHVI implementation, and inference accuracy has no declared feasibility floor.

CPU and peak RSS are sampled process-tree measurements. Host runtime deadlines and session experiment/runtime/wall-clock budgets are enforced. SQLite function latency combines database initialization/loading, optional index creation and query execution; process latency includes protocol overhead, and protocol v1 does not expose separate database phase timing or index storage. The initial sorting session setup supplied `values/s`, which the server rejected before any candidate execution; the failed setup is retained, the unit was corrected to the approved manifest's `items/s`, and the run resumed.

The six-domain evaluation closes one M12 gap, not the milestone. Independent workload data seeds, medium/large candidate spaces, broader stable/noisy/dominant/infeasible landscapes, policy-level uncertainty, multiobjective acquisition evaluation, active-reservation/interruption recovery, concurrent duplicate prevention and full failure/restart coverage remain open. Final local verification passed: 333 tests, 5 skipped, 80% branch coverage; repository Ruff check/format; strict mypy for 60 package/script sources; offline sdist/wheel builds; and an installed-wheel import smoke test. GitHub Actions run [#109](https://github.com/Israelobuk/marginal-mcp/actions/runs/49070997910) passed on Ubuntu and Windows for commit `c46a6e3`, including the Linux Docker probe. M8 and M10 remain deferred; do not begin M13.

### M12 synthetic scenario matrix (December 13, 2026)

A separate controlled simulation evaluated 1,152 matched policy runs across 4-, 16- and 64-arm spaces (small/medium/large), four landscapes (baseline dominant, superior alternative, Pareto trade-off and infeasible trap), stable and noisy observations, six paired synthetic seeds, and N/2N budgets. It compared adaptive cost-aware, exhaustive, random and greedy policies. Dataset-seed jitter and observation streams were held matched among policies; costs varied by candidate. Full per-run outcomes and 288 paired 95% seeded bootstrap effects are retained in `evidence/m12-adaptive-2026-12-12/scenario-matrix.json` and `.md`.

This simulation does not execute candidate programs and is not real-workload evidence. Across 48 matched scenario/size/noise/budget conditions, adaptive had no interval-supported reduction in experiments or synthetic execution cost versus exhaustive: 22 conditions had higher adaptive use and 26 were tied or inconclusive. Its measured optimizer overhead was higher in all 48 conditions. Across 48 conditions, one showed an interval-supported frontier-regret/recovery difference favoring adaptive; the remaining 47 were inconclusive. Time-to-first-feasible differences were inconclusive in all 48. The negative and inconclusive effects are preserved. The matrix covers broader landscape structure, but does not prove benefit or resolve multiobjective acquisition. Actual M11 dataset seeds remain host-pinned.

### M12 final policy decision and verification

This section supersedes earlier M12 status paragraphs above that describe work as pending. M12 retains three separate policies: exhaustive evaluation (recommended by default for small affordable finite spaces), explicitly budgeted subset evaluation, and optional experimental adaptive repetition allocation for uncertain or expensive observations. Budgeted evaluation leaves candidates outside its measured subset untested and indeterminate.

Measured Pareto analysis over every declared objective remains the authoritative optimization result. Adaptive acquisition uses one declared scalar primary objective with a finite-family normal expected-improvement-per-estimated-cost rule. Its confidence adjustment assumes independent, approximately normal observations with meaningful uncertainty; it is not anytime-valid for arbitrary dependent or non-normal data. Missing objective uncertainty requests another observation, and absent constraint evidence remains unknown. Statistical confidence, practical significance, feasibility, expected improvement, and experimental cost are separate quantities. The expected-improvement score is model-based; the practical-improvement gate is a threshold on its confidence-adjusted upper bound; feasibility is an estimated probability; and cost is an admission estimate. Charged runtime is the measured budget consumption. CPU/RSS are sampled observations, not caps.

The six-workload actual-MCP result and the 1,152-run synthetic matrix provide no consistent experiment-count, execution-cost, or Pareto-quality advantage over simpler search under tested conditions. Full-coverage adaptive matched fixed-order experiment counts and showed no consistent charged-cost savings. Across 48 synthetic conditions, adaptive had no interval-supported experiment-count or modeled-cost savings over exhaustive, optimizer overhead was higher in all 48, and 47 of 48 frontier comparisons were inconclusive. Simulated outcomes are not measured workload improvements. The actual evaluation has two policy seeds and one host-pinned dataset seed per workload, so its policy-level ranges are descriptive. No adaptive-superiority claim is made; adaptive remains optional.

EHVI and other joint-posterior acquisitions are deferred until there are sufficient independent observations per objective, calibrated uncertainty, and a demonstrated use case. This is an explicit scope decision, not an implemented capability. No BoTorch, Gaussian-process infrastructure, or additional heavy dependencies were added.

Reliability coverage now includes actual MCP restart/replay and immutable-budget behavior; concurrent duplicate request execution and retry at the completed budget cap; persisted stop decisions and indeterminate untested candidates; host artifact approval rechecks; and actual MCP failed and timed-out experiments charged against the adaptive cap. The timeout integration asserts worker termination, persisted charge, and the resulting stop decision. Budget ledger and orchestration integration tests cover atomic reservations, interrupted active-reservation recovery charged at its full allowance, incomplete observations stored as unknown, failure/timeout accounting, and concurrent single-flight reservation accounting. A real-MCP retry uncovered and fixed an ordering bug: completed duplicate requests now resolve before adaptive exhaustion checks, after host approval is revalidated, so retries return the original persisted experiment without new execution or budget use.

Final Windows verification: 335 tests passed, 5 skipped, 80% total branch coverage; Ruff check and format passed; strict mypy passed for 43 package source files; source and wheel builds passed; the installed-wheel CLI smoke test reported `marginal 0.1.0`. The local Docker daemon was unavailable, but GitHub Actions run [#117](https://github.com/Israelobuk/marginal-mcp/actions/runs/49142232633) passed on Ubuntu and Windows for the actual MCP failure/timeout coverage. Linux ran the digest-pinned Docker integration probe. Both platforms passed their full suite, builds, and installed-wheel smoke. No new workload data or artifacts were created, and no host approval was changed. M12 is technically complete at this scope and was accepted by the owner on December 13, 2026. M8 and M10 remain deferred.

### M13 start — multi-language execution (December 13, 2026)

The owner authorized M13 after accepting M12. Final M12 reliability/documentation commits are merged through PR [#29](https://github.com/Israelobuk/marginal-mcp/pull/29), whose head is `bff0a07` and merge commit is `fbe0933`. GitHub Actions run [#119](https://github.com/Israelobuk/marginal-mcp/actions/runs/49144374886) passed on Ubuntu and Windows. The dedicated M13 branch was fast-forwarded to merged `main` without rewriting history or altering unrelated working-tree edits; draft PR [#30](https://github.com/Israelobuk/marginal-mcp/pull/30) is open.

The initial implementation adds a Linux C shared-library adapter with a fixed ABI, the existing protocol-v1 handshake/setup/run/teardown lifecycle, strict JSON input/output handling, pinned compiler and source fingerprints, bounded compiler output/deadline, separate compile-time reporting, and persisted build provenance. Workload discovery reports native adapters and toolchain fingerprint availability. The live-MCP C regression covers Python compatibility, a wide integer case, correctness, Pareto optimization, holdout validation, persistence, and structured unsupported-platform/toolchain outcomes. CI exposed and fixed two positive-path issues: the fixture now pins the resolved compiler identity, and immutable approved configuration mappings are normalized before protocol serialization. Successful C compilation and MCP execution now pass on Linux CI; Windows validates structured unsupported-platform behavior.

The Windows host has Java 21 but no C, Rust, or C++ compiler, and Docker Desktop's Linux engine is stopped. Linux CI run [#131](https://github.com/Israelobuk/marginal-mcp/actions/runs/49149970620) and pull-request run [#132](https://github.com/Israelobuk/marginal-mcp/actions/runs/49149977359) passed: Ubuntu 348 tests, Windows 347 tests with 1 platform skip, 79% branch coverage on both, Ruff check/format, strict mypy, source/wheel builds, installed-wheel smoke, and the Linux digest-pinned Docker probe. The Linux suite exercised successful C compilation and MCP execution; the Windows suite exercised the unsupported-platform result. The new C workload artifacts and approval packet remain drafts; compiler identity and owner approval are incomplete. These are integration checks, not a measured cross-language performance study: no workload performance, build-cost comparison, confidence interval, or empirical Pareto comparison is claimed. The native C adapter is not an OS sandbox and remains unavailable on this Windows host. Actual experiments must wait until the exact workload and compiler/toolchain artifacts have been explicitly approved. M13 remains in progress; M14 must wait for owner review of its complete implementation and empirical report.

### M13 sorting workload preparation (December 13, 2026)

The first actual workload draft is `benchmarks/algorithms/m13_sorting/`. It is a new protocol-v1 manifest and does not change the approved M11 sorting workload. It contains equivalent Python `sorted`, NumPy int64 sort, C `qsort`, and descending-order incorrect-control candidates; 15 optimization cases and 15 separately seeded holdout cases cover sizes 32, 4,096, and 65,536 across random int64, duplicate-heavy, sorted, reverse-sorted, and int64-extreme families. Correctness is exact, and throughput is normalized by item count. NumPy is pinned to 2.5.5; the C candidate uses only the C standard library.

Preparation on Windows Python 3.12 produced a provisional manifest fingerprint `ea8e9da8cd55bf7de71e93c09c8d6166180a5ff4fc00165383404eb17e5f92ab`, optimization data fingerprint `11912d21b6281d1505ea88074cbc2d217d3d4095fda3ede7596dd6c82e97d125`, holdout data fingerprint `9712fec6590b69ff5e5cbe60d06100d7aaab3b0e3c9d637f38475e3700153744`, and NumPy dependency fingerprint `8532953aa6cef3597602c2a8763b6eeb59c3cc9034eaf19185bc58a6d72090ae`. These hashes identify draft inputs, not approval. The C source fingerprint is `0bbd5a7be46a2e0565f66f7a907d199289f169dd4470fd1c57961129e14e7f4c`; Python baseline is `8aa29aef049dd84d14a8e4849042a22260a88f77066df3a5b2d6fe782af9024c`, NumPy candidate is `183be73ed0f6efb565a124ee0095ba525254cb3e7efeccac4c2a123284f42067`, and incorrect control is `db53150bf3c9a9bf097542919a78f58159f69613912ba2efb40d978772119b6a`.

The compiler executable path, hash, exact version line, target architecture, and distribution remain unknown because `wsl --status` and `wsl --list --verbose` fail with `Wsl/E_ACCESSDENIED`; Docker's Linux engine is stopped and Windows has no native C compiler. Therefore this packet cannot be exact or approved yet. The owner commands and prerequisites are in the workload README and `approval-packet.md`. No workload candidate was compiled or executed, no approval/config/database was changed, and no performance claim is made. Actual MCP execution must wait until a Linux-local checkout and complete owner-reviewed compiler/workload approval are available.

Windows verification after the native reliability test additions passed: 362 tests, 5 environment skips, and 79% total branch coverage. The C adapter module reached 70% branch coverage and the protocol-native worker 76% through deterministic mocked checks; the Linux-only compile/run and crash fixtures cannot execute on this host. Ruff check/format, strict mypy for 45 package sources, offline source/wheel builds, and installed-wheel CLI/import smoke passed. This does not replace Linux CI or test the unapproved sorting candidate.

GitHub Actions PR run [#140](https://github.com/Israelobuk/marginal-mcp/actions/runs/49155750259) passed on the current M13 head: Ubuntu 367 passed with 80% total branch coverage; Windows 366 passed, 1 skipped, with 80% total branch coverage. Both jobs passed Ruff, formatting, strict mypy, package builds and installed-wheel smoke. Linux CI exercised the temporary compiler/provenance/correctness MCP fixture and the deliberate C worker crash fixture; these remain reliability tests, not approval for the M13 sorting candidate. The current sort workload is still neither compiled nor benchmarked.

### M13 owner-approved C sorting study (December 13, 2026)

**This section supersedes the preparation-only M13 status above.** The owner configured Ubuntu 24.04.5 LTS under WSL 2, prepared and approved the exact Linux manifest, passed `marginal doctor`, and explicitly approved the four candidates. The actual Marginal MCP server discovered the approved `c-native` execution adapter and matching compiler before the study. The manifest SHA-256 was `f7272a3f34d0c12fba59815e314bcf7c650da7a9ebc39c43d7a44bcdab0eb39d`; the host configuration was unchanged by the run. The evidence comes from commit `2b2094af1a5584811708760af0275ff4c253917e`, session `350ab02c-97ca-4f67-b633-cd5b0614ed10`.

The session persisted seven experiments: Python `59c3a437-2fda-4c61-8cfc-a69c36757ea2`, NumPy `4356d7c3-c747-44fe-b187-354cc878d986`, C `49c69735-ddd6-4084-93db-927990c9f154`, incorrect control `500ec9d8-fadb-4a64-95f6-d45fb3b70517`, and holdouts `215df87b-cc12-468e-8f29-2e4c16e55be5`, `25f26e2b-8e21-45f2-8ecc-352be22410c8`, and `0de30c04-9666-4653-b9e9-1d290739877a`. It retained 414 raw measurements. Python, NumPy, and C passed exact correctness. The reverse control failed correctness on all 15 attempts and is excluded from performance evidence.

| Candidate | Function-latency reduction vs Python (n=32 / 4,096 / 65,536) | Process-latency reduction vs Python (n=32 / 4,096 / 65,536) |
| --- | --- | --- |
| NumPy | 48.83% / -59.30% / -38.95% | 54.81% / 11.03% / -9.87% |
| C qsort | 92.57% / -6.68% / -58.01% | -485.02% / -6.15% / -1.84% |

Negative values indicate increased latency. Raw-database reanalysis reproduces these point estimates and all 36 per-experiment aggregate medians. All 138 throughput rows independently match pinned item counts divided by their paired raw latencies. The four-objective point-estimate frontier contains Python, NumPy, and C; there are no numeric constraints and no unique selected candidate. Resource observations use 15 samples per candidate: sampled CPU median/range was Python 0.27 [0.11, 0.43] s, NumPy 1.45 [1.32, 1.65] s, and C 0.48 [0.26, 0.73] s. Sampled peak RSS median/range was Python 20,107,264 [18,116,608, 22,147,072] bytes, NumPy 34,889,728 [32,616,448, 38,785,024] bytes, and C 69,918,720 [69,914,624, 71,413,760] bytes. These are sampled observations, not enforced limits.

The four objective estimates from the persisted optimization results (function latency, process latency, sampled CPU, sampled peak RSS) are:

| Candidate | Function latency (ms) | Process latency (ms) | CPU (s) | Peak RSS (bytes) |
| --- | ---: | ---: | ---: | ---: |
| Python | 0.812270 | 46.655213 | 0.27 | 20,107,264 |
| NumPy | 0.801037 | 36.841800 | 1.45 | 34,889,728 |
| C qsort | 0.574450 | 46.208146 | 0.48 | 69,918,720 |

GCC 13.3.0 was resolved at `/usr/bin/x86_64-linux-gnu-gcc-13`, executable SHA-256 `d32b775cee11c3940d0ae8ca0cac87a0ff7d0506792b036100172134e8c0337c`, target `x86_64-linux-gnu`. C compilation took 0.5611 s for optimization and 0.5400 s for holdout, excluded from function latency and included in charged experiment runtime. Build provenance includes source, dependencies, flags, configuration, and library hashes. C function latency measures the complete `marginal_run` ABI call, including JSON parsing, qsort, and output serialization; it is not isolated qsort time. Process latency includes the surrounding worker protocol and IPC.

All three valid candidates passed the observed holdout validations, but each holdout included only eight cases across the three sizes and four families. The `int64-boundaries` family was absent, so independent boundary-case validation remains unobserved. Relative 95% intervals use five paired case-family measurements per size and are exploratory; they do not represent broad repeated workload draws or account for the twelve comparisons. Their upper endpoints are mathematically bounded by 100% for positive latency observations and a nonnegative candidate latency; large negative endpoints describe latency increases. The source interval export omitted its RNG seed. The retained raw audit stores both source intervals and an independently seeded rerun.

Raw files, fresh MCP readback, reproduced results, per-candidate objective vectors, detailed coverage, and file hashes are retained in [`docs/evidence/m13-sorting-2026-12-13/`](evidence/m13-sorting-2026-12-13/README.md). The C approval record is [`approval-packet.md`](../benchmarks/algorithms/m13_sorting/approval-packet.md). M13 remains in progress. Rust adapter work has begun on the same native ABI and shared experiment pipeline, with a separate draft packet; no Rust compiler pin or owner approval is available to this Codex session, and no Rust code was executed. C++ waits for Rust's empirical and reliability gates. M8 and M10 remain deferred; do not begin M14 before owner review of complete M13 results.

### M13 Rust adapter and approved-study preparation — December 13, 2026

PR #30 was already merged as `7bacb99`; the new follow-up belongs on `milestone/m13-rust-evidence`, not on or through reopening PR #30. Scoped starting commit `c545504` contains the accepted C evidence, raw-driven reproduction, standalone actual-MCP runner, and first Rust adapter. The new branch parent tree is identical to `origin/main`, so the follow-up diff is based on the merged content without rewriting history. Unrelated pre-existing working-tree changes remain untouched.

The owner supplied the exact Rust toolchain: executable `/home/isobu/.rustup/toolchains/stable-x86_64-unknown-linux-gnu/bin/rustc`, `rustc 1.100.1 (20ddd0171 2026-11-25)`, host `x86_64-unknown-linux-gnu`, LLVM 23.1.5, and executable SHA-256 `4b5fa0c9e8728ad557ac46724cfeee63b8e5849dd3c3e93f9f21ff32967730df`. The adapter now verifies and invokes this canonical compiler path directly, bypassing a Rustup proxy on `PATH`; discovery fingerprints the exact file. Builds use a fixed `rustc` argument vector, standard-library-only sources, and `cdylib`; no Cargo dependency resolution or build scripts run. Compiler version, host target, flags, approved source/dependency/config hashes, artifact digest, and build duration are checked or persisted. Compilation remains separate from invocation latency.

New workload `m13-int64-sorting-rust-v1` reuses the same Python, NumPy, C, and negative-control implementations under a new manifest ID, then adds stable and unstable Rust standard-library sorting from one reviewed source. It uses new optimization and holdout data files with 30 cases per split: the original 15 plus an independently seeded cohort of 15. Both splits cover sizes 32, 4,096 and 65,536, all five families, and signed-int64 boundaries. Two optimization blocks use forward and reverse candidate order to expose coarse order/drift effects; this is not a complete randomized crossover. The runner retains all benchmark failures, compares candidates through the shared engine, and validates every candidate that passes optimization correctness on all 30 holdout cases.

At the time of the initial report, the owner-run two-process persistence audit was still outstanding because this Codex session could not access the WSL database or Marginal MCP server. That audit later passed and is documented below; no study was repeated.

At that historical point the local/source follow-up and PR/CI synchronization were pending. PR #32 has since merged at `2500d973`; the current follow-up is draft PR [#33](https://github.com/Israelobuk/marginal-mcp/pull/33) on `milestone/m13-rust-evidence`. C results remain preserved at the accepted documented scope. M13 remains in progress; M8/M10 remain deferred; do not begin M14.


### M13 approved Rust sorting study (December 2026)

The actual host-configured Marginal MCP server completed session `5f8d33a1-e561-4931-b02b-352fb3020fab` for manifest SHA-256 `86bde8a8077968e120629c9cbd2d952f30473c9404864e77b4cefe4d4bb94f93`. The retained raw export has 17 experiments and 2,700 raw metric observations: two optimization blocks across six candidates, plus five valid-candidate holdouts. All five valid implementations passed exact correctness in both optimization blocks and all 30 holdout correctness checks; the incorrect control failed in both blocks. All three sizes and five families were covered. Six boundary entries in each holdout overlap optimization inputs (three vectors repeated twice), leaving 24 disjoint holdout inputs per candidate as independent generalization evidence; the full 30-case holdout remains correctness regression coverage.

Rust stable's observed function-latency reductions against Python were 23.57% and 16.13%; Rust unstable's were 16.44% and 28.30%. Paired 95% case-block bootstrap intervals include zero for every Rust function-latency comparison, so these observed median reductions are not statistically established. All four paired process-latency intervals for Rust were below zero, consistent with increased process latency on the observed cases. Both Rust implementations used higher sampled CPU and peak RSS than Python. The study has one WSL host, the same fixed case IDs are reused across optimization blocks, and no multiplicity adjustment was made; intervals are exploratory.

The four-objective frontier was independently reproduced separately for each block. Seed `20261213` yielded Python and Rust stable; seed `20261214` yielded C qsort, NumPy, Python, and Rust unstable. The persisted optimizer used only the first group and returned Python plus Rust stable with no unique selection. Its six excluded optimization experiments are the second block; holdout experiments are a separate validation phase. Candidate order was reversed in block two, but this was not a randomized crossover. Preserve the differing frontiers and all negative, mixed, failed, and inconclusive outcomes.

Compilation is recorded apart from function latency and included in charged experiment runtime. Rust function latency measures JSON parsing, allocation, sorting, and output serialization inside the native ABI call, not isolated Rust sort execution. Throughput reproduces from each case's item count and raw latency. Raw per-case metrics, compiler/build provenance, source and artifact hashes, CPU/RSS samples, aggregate checks, paired intervals, and the shared optimizer outputs are in [`docs/evidence/m13-rust-sorting-2026-12-13/`](evidence/m13-rust-sorting-2026-12-13/README.md). The owner-host fresh-server audit passed without executing candidates: two MCP server processes returned matching recommendation evidence and all 17 experiment IDs. The persisted frontier is Python plus Rust stable, selection is null, and validation remains pending. The optimizer warning's six excluded experiments are the second optimization block and are kept separate from the first compatible group. Audit evidence is retained in [`fresh-server-audit/`](evidence/m13-rust-sorting-2026-12-13/fresh-server-audit/README.md).

**Historical preflight failures (December 13):** A protocol-v1 Linux C++ adapter and separate workload `m13-int64-sorting-cpp-v1` were prepared. The owner supplied G++ 13.3.0 executable `/usr/bin/x86_64-linux-gnu-g++-13`, target `x86_64-linux-gnu`, compiler SHA-256 `ad9c7cecc1abde5f9da20189dad25b53bf0ff1c6abd7cfed5545455bbd7b1fc7`, C++ source SHA-256 `3417c9063ece11fbdd83d0349a22425a39ced3587028b605250d900b01b31a82`, and manifest SHA-256 `c72e28ffae69890dde38762793035df26c5245b570e42a2585b1c43f95f652c6`. Two actual MCP attempts failed before session creation because the manifest had no workload-level objective declaration and the runner confused absence with a conflict. The failure outputs remain preserved in [`failed-attempts/`](evidence/m13-cpp-sorting-2026-12-13/failed-attempts/README.md); they are not successful runs. The runner was corrected to accept absent workload-level objectives, reject conflicting explicit declarations, retain strict pin checks, and read back exact session objectives before candidate registration.

The approved C++ design was executed on the owner-approved Linux host: seven candidate references, Python baseline, four minimized objectives, two 30-case optimization blocks in reversed candidate order (14 attempts), and six 30-case valid-candidate holdouts. The persisted session used 20/24 trials and 193.390/1800 charged seconds. All six valid implementations passed both optimization groups and holdouts; the incorrect control failed correctness in both optimization groups. Both splits contain six signed-int64 boundary cases, but their inputs duplicate three optimization vectors; those six holdout entries are correctness regressions, leaving 24 distinct holdout inputs for generalization. Optimization seeds use the same pinned case inputs and were analyzed separately. The C++ candidate calls C library `qsort` through the shared native ABI; it demonstrates C++ adapter compatibility and says nothing about idiomatic `std::sort` performance. Function latency includes JSON parsing, native allocation, sorting, and output serialization inside the ABI call, not isolated `qsort`; compilation is outside function latency and included in charged runtime.

### M13 C++ sorting: independent raw-data audit (December 14 UTC)

Session `fad5a4d9-fa65-4250-b789-cbafe0afc97c` retained 20 experiments, 3,240 raw per-case measurements, 108 aggregate metrics, and one recommendation. Same-server and fresh-server reads matched all 20 experiment IDs and the recommendation. Independent reproduction from `raw-database.json` matched every stored median and all 1,080 derived throughput values. Correctness, exact four session objectives, case coverage, measurement scopes, and the two failed incorrect-control attempts were checked. The raw inputs, export hashes, reproducible audit script, machine-readable audit, and complete metric and paired-effect tables are retained in [`m13-cpp-sorting-2026-12-14/`](evidence/m13-cpp-sorting-2026-12-14/README.md).

Seed 20261213's independently reconstructed four-objective frontier is Python, NumPy, C, Rust stable, and Rust unstable. Seed 20261214's frontier is Python, NumPy, C, C++, and Rust stable. The optimizer's warning about seven excluded experiments reflects its compatibility key (environment, workload, split, seed); it selected seed 20261213's group. Both optimizer snapshots contain that same first cohort, so the runner's second snapshot was mislabeled by trigger seed. This runner attribution bug is fixed: evidence seed and experiment IDs are now retained independently from the optimize-call seed. The optimizer itself is behaving as designed; its second snapshot is not an independent replication. All six valid implementations have confirmed holdouts, while the top-level recommendation remains `validation_status: pending` because there is no selected unique candidate and that status is selected-candidate scoped. The five members of the chosen seed's frontier all passed holdout.

Descriptive medians and paired case-fingerprint bootstrap intervals are fully tabulated in the audit report. Each optimization group contains 30 case IDs but 27 distinct inputs; duplicate input fingerprints are collapsed before resampling. Holdout intervals use 24 inputs disjoint from optimization. The two seed groups reuse their pinned inputs and are never pooled. These exploratory, unadjusted intervals include substantial uncertainty for function latency; no C++ advantage over Python is statistically established. The C++ source is pinned to G++ 13.3.0 (`/usr/bin/x86_64-linux-gnu-g++-13`, SHA-256 `ad9c7cecc1abde5f9da20189dad25b53bf0ff1c6abd7cfed5545455bbd7b1fc7`), source SHA-256 `3417c9063ece11fbdd83d0349a22425a39ced3587028b605250d900b01b31a82`, and approved manifest SHA-256 `c72e28ffae69890dde38762793035df26c5245b570e42a2585b1c43f95f652c6`. Artifact SHA values are retained as build provenance but compiled binaries were not exported, so binary bytes could not be independently rehashed. Thirty observations per experiment do not support reliable P95/P99 claims. C++ build time is separate from function latency and included in session runtime. Rust fresh-server persistence remains independently closed without rerunning Rust.

M13 is complete at its documented approved scope. GitHub Actions CI push run [#171](https://github.com/Israelobuk/marginal-mcp/actions/runs/49217674964), workflow ID `448632003`, passed on final verified head `9cf1d0936745956470715b294840557181b162bb`: Ubuntu job `151411788250` ran 403 tests with 0 skips; Windows job `151411788543` ran 399 tests with 4 platform skips. Both jobs passed Ruff lint, formatting (257 files), strict mypy (52 source files), source/wheel builds, installed-wheel smoke, and full pytest including actual MCP integration and native adapter regression tests. Ubuntu installed the pinned Rust compiler and exercised native Linux integration paths. Windows skipped platform-gated native compiler/MCP execution and covered unsupported-platform behavior; no Windows-native C/C++/Rust study is claimed. Historical runs #169/#170 on `9e7affc` are not verification for this head. M8/M10 remain deferred; M14 has not begun.

The compatibility evidence and limits are consolidated in the [M13 compiler/platform inventory](compiler-platform-inventory.md). Protocol behavior, caller-visible errors, and test references are recorded in the [MCP boundary/error matrix](protocol-boundary-matrix.md). New actual-MCP regression coverage includes malformed and cross-scope pagination cursors, invalid session cursors, unapproved candidate references/configurations, and explicit cross-seed evidence comparisons. No C++ or Rust study was repeated. The three documentation commits are synchronized to PR #33; final CI run #171 covers head `9cf1d0936745956470715b294840557181b162bb`. PR #33 is open and unmerged for owner review; this milestone does not authorize merging or M14.
