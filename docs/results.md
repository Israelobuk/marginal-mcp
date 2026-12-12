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

M11 workload drafts now cover algorithms/data structures, transaction event
processing, machine-learning inference, database aggregation, numerical
integration, and concurrent shard processing. The data-processing, inference,
database, numerical, and concurrency workloads have a baseline plus three or
more implementation alternatives or approved configurations and deterministic
optimization/holdout fixtures. These files are drafts only: no host approval
has been granted, no candidate has been executed, and no MCP session or
persisted M11 experiment exists. Consequently, there are no measured M11
latency, throughput, memory, quality, feasibility, Pareto, or independent
validation outcomes to report. Do not infer a winner or performance gain from
the implementation structure. The Python adapter does not enforce CPU or
memory limits, and the planned repetition counts do not establish reliable P99
tails. See [`benchmarks/README.md`](../benchmarks/README.md) and the individual
workload READMEs for reproducible preparation instructions and scope limits.

Prepared manifest hashes below identify the exact unapproved workload bytes;
they are not host-approval records. Objectives and hard constraints must be
selected in the approved MCP session. The shell adapter reports latency,
sampled peak RSS, and CPU time; it does not expose persistent throughput or
database index-storage metrics for these workloads.

| Category | Workload | Main alternatives | Input variation | Prepared manifest SHA-256 |
|---|---|---|---|---|
| Algorithms | `m11-sorting-scalability-v1` | Built-in, merge, heap, NumPy, incorrect control | 256, 8,192, 65,536 values; random and duplicate-heavy | `117203bc3e909898fc3ea4e570b46389b34b53326d66f22a12451ecb98b2b31f` |
| Data processing | `m11-transaction-event-aggregation-v1` | Materialized, fused, chunked, sorted groups | 512, 2,048, 8,192 events | `abfa6d27b91ecab2638c8863109adaab90835773745748bd04173063f713f1fd` |
| Inference | `m11-transaction-scoring-inference-v1` | Float64 scalar, float32 vectorized/scalar, float64 vectorized | Batch sizes 1, 16, 128, 512 | `06164b17c7e2daf195c14d86b26b1b44c74e3dc8d2e506e021d2b7caecf97a36` |
| Databases | `m11-sqlite-region-aggregation-v1` | Table scan, region index, covering index, Python aggregate | 1,000, 5,000, 20,000 events | `c5c5ca26e985f6398b59e5170a8c3d8dad298bd2b7bed4693bef39859f766d85` |
| Numerical | `m11-numerical-integration-v1` | Scalar, compensated, chunked NumPy midpoint, trapezoid | 256–65,536 intervals across independent ranges | `ce2d74cbe5face3ce1caf551c2d39096df4beb34abf411ea03aa7bb57aeb6f56` |
| Concurrency | `concurrent-shard-aggregation-v1` | Serial baseline, thread pool with 9 worker/batch combinations | 8–64 shards; 512–4,096 values per shard | `33bce207737be2166634c5f2d87750b252f50278d84b276e8b98acf6f838cfcf` |

The inference accuracy evaluator scores generated synthetic labels, not a
real transaction-risk outcome; set and report an explicit accuracy floor. The
database measurement includes in-memory table setup and index construction
because the protocol supplies the rows to each candidate call; it does not
isolate steady-state SQL latency or index storage size. Thread-based parallelism
may regress on CPU-bound Python because of the GIL. These limitations must
remain visible in any later report.
