# M13 Rust sorting study: independent raw-data audit

Owner-approved workload `m13-int64-sorting-rust-v1`, manifest SHA-256 `86bde8a8077968e120629c9cbd2d952f30473c9404864e77b4cefe4d4bb94f93`. MCP session `5f8d33a1-e561-4931-b02b-352fb3020fab`. The owner reports the actual Marginal MCP server executed the study in Ubuntu 24.04.5 / WSL2, x86_64, CPython 3.12.3 and GCC 13.3.0. The Rust compiler was the canonical `/home/isobu/.rustup/toolchains/stable-x86_64-unknown-linux-gnu/bin/rustc`, `rustc 1.100.1 (20ddd0171 2026-11-25)`, target `x86_64-unknown-linux-gnu`, binary SHA-256 `4b5fa0c9e8728ad557ac46724cfeee63b8e5849dd3c3e93f9f21ff32967730df`.

## Retained inputs and reproduction

`raw-database.json` contains the persisted session rows and 2,700 raw metric observations. `mcp-run.json` retains MCP requests/responses; `mcp-preflight.json` retains actual server workload/compiler discovery; `persisted-session.json` retains the session readback. `independent-analysis.json` is regenerated from raw measurements by:

```sh
uv run --locked python docs/evidence/m13-rust-sorting-2026-12-13/reproduce.py
```

It reproduces 17 experiment records and the raw median in every one of the 90 stored aggregates. All 90 sample counts and all 180 stored bootstrap interval bounds match exactly when independently recalculated with the shared engine's estimator and pinned seed. For each of the 450 function-latency and 450 process-latency observations, throughput independently matches `item_count / latency_seconds` to floating-point precision (maximum relative discrepancy below 3e-16). The raw export has 15 successful benchmark/validation experiments with 30 observations each across six metrics (2,700 values); the two incorrect-control experiments failed correctness and retained no metric rows. The results preserve each experiment's attempt counts, failures, charged runtime, compilation duration, compiler provenance, and per-case CPU/RSS/function/process samples.

The audit reproduces nine native build records (six Rust, three C). Their recorded build durations match the experiment build fields; all are included in charged runtime and separate from per-case function latency. Rust compiler path/version/hash/target match the actual MCP preflight, and the C and Rust source digests match the checked-in approved candidate bytes. Every recorded artifact digest is present and well-formed; the temporary shared libraries were deleted after worker teardown, so their saved digests cannot be recomputed from this post-run bundle.

## Coverage and correctness

Each valid candidate has 30 optimization cases in each block and 30 holdout correctness checks: ten at each of N=32, 4,096, and 65,536, with six per family across random int64, duplicates, sorted, reverse-sorted, and signed-int64-boundary families. The six signed-int64 boundary entries in each holdout overlap optimization inputs (three vectors repeated twice); only the other 24 holdout inputs per candidate are disjoint from optimization and support independent generalization evidence. All 30 holdout cases remain useful correctness regression coverage. The five valid candidates passed exact correctness in both optimization blocks and all five holdouts. The descending incorrect control failed in both optimization blocks. No holdout experiment was run for the failed control.

## Relative latency analysis

The observed percentage reductions below reproduce the ratio of the candidate's overall median to Python's overall median: `100 * (1 - candidate_median / Python_median)`. Negative means greater latency. They remain descriptive medians. The paired intervals instead resample the 30 pinned input-case blocks (one candidate/baseline pair per case), computing the median of case-wise relative reductions. We use 20,000 seeded percentile-bootstrap resamples per estimate. Since latency is nonnegative, `1 - candidate_latency / baseline_latency` is bounded above by 100%; its negative tail is unbounded. The bootstrap operates on paired ratios and preserves that upper bound. The two optimization blocks are reported separately because they reuse the same pinned case IDs; they are not 60 independent input cases. Holdout is separately paired within its 30 independent pinned cases. No multiplicity correction is applied. These are exploratory, single-machine intervals, not a claim of population-wide uncertainty.

| Optimization seed / order | Candidate | Function median reduction | Paired median reduction (95% CI) | Process median reduction | Paired median reduction (95% CI) |
|---|---|---:|---:|---:|---:|
| 20261213 / forward | Rust stable | 23.57% | -25.56% [-66.59%, 39.72%] | -29.41% | -45.08% [-390.95%, -17.68%] |
| 20261213 / forward | Rust unstable | 16.44% | -33.14% [-75.84%, 18.41%] | -61.50% | -64.21% [-432.83%, -26.52%] |
| 20261214 / reverse | Rust stable | 16.13% | 16.61% [-70.94%, 41.88%] | -73.99% | -79.66% [-310.82%, -10.10%] |
| 20261214 / reverse | Rust unstable | 28.30% | -10.25% [-65.11%, 31.35%] | -82.72% | -73.26% [-239.30%, -16.89%] |

Every Rust function-latency paired interval includes zero. Thus the observed 16–28% median reductions are not statistically established by this paired analysis. All four process-latency intervals are below zero, indicating higher process latency on these observed cases; the very wide intervals show substantial case heterogeneity. The case-wise paired estimand and ratio of all-case medians differ because input sizes and families have very different latency scales. NumPy, C, Python, and all holdout comparisons are retained in `independent-analysis.json`, including mixed, negative, and inconclusive estimates.

## Objective vectors and Pareto audit

For each optimization block, the reproduction independently calculates the four-objective non-dominated set from per-candidate raw medians: function latency, process latency, sampled CPU seconds, and sampled peak RSS. The blocks are never combined.

| Block | Python | NumPy | C qsort | Rust stable | Rust unstable | Reproduced frontier |
|---|---|---|---|---|---|---|
| Seed 20261213, forward order | (0.5658 ms, 45.6775 ms, 0.600 s, 23,900,160 B) | (0.7269, 47.9359, 1.620, 40,247,296) | (0.6557, 53.8920, 0.740, 73,326,592) | (0.4324, 59.1136, 0.930, 90,169,344) | (0.4728, 73.7714, 0.965, 90,198,016) | Python, Rust stable |
| Seed 20261214, reverse order | (0.6944 ms, 44.3056 ms, 0.595 s, 25,944,064 B) | (0.5846, 43.7327, 1.715, 42,434,560) | (0.5110, 59.6142, 0.645, 74,657,792) | (0.5824, 77.0852, 1.020, 89,305,088) | (0.4979, 80.9544, 0.960, 89,272,320) | C qsort, NumPy, Python, Rust unstable |

The saved optimizer recommendation identifies block-one evidence IDs `198136ee-07fc-4e4b-a978-e50bc8abae30` (Python), `11f9e77a-0200-4550-b366-4abf298ae638` (NumPy), `dc83768c-f893-41e8-82e7-2708b227f08e` (C), `95d180d8-9e1a-4fc6-9c46-85cd65ee0410` (Rust stable), `ee8ddc6a-dee8-4845-a6ad-050b4f44d166` (Rust unstable), and `b6b53070-8bfc-44d8-af1f-6b4a4ba0319f` (incorrect control). The frontier candidate IDs are Rust stable `5f9efbf0-a2b1-525e-8886-b7ddaa1184c0` and Python `a29d8d3e-cb1c-5bce-8852-fc1d9c2512a7`; `selected_candidate_id` is null. The persisted warning's six excluded experiments are exactly the six block-two optimization records (seed 20261214); optimization groups tie in size, and the optimizer selects one compatible group instead of pooling them. Holdout experiments are validation phase and are not optimizer evidence. The separately reproduced second-block frontier IDs are C `7693dd4b-15a4-54d3-905f-577707ed0915`, NumPy `8680bfe4-c48b-5f95-8136-a7372bf2031e`, Python `a29d8d3e-cb1c-5bce-8852-fc1d9c2512a7`, and Rust unstable `fb0006c5-e1e8-5425-8402-b4565cf612dd`.

## Build, latency, and resource accounting

Rust stable compilation took 1.375629 s (block one), 0.792931 s (block two), and 0.762463 s (holdout). Rust unstable took 0.692296 s, 0.763886 s, and 0.658880 s respectively. The persisted provenance for all six Rust builds records the same compiler path, version, SHA-256, target, fixed flags `--edition=2021 -Copt-level=2 -Cpanic=abort`, and Rust source SHA-256 `6c3cee8bcb2d336382e4c665a4c50d59fc9967942bdd194ddb40a06e005a9f35`; each build also has a resulting library artifact SHA-256 and a configuration fingerprint. Build time is separate from function latency and included in each experiment's charged runtime.

Rust's median sampled CPU was about 0.93–1.02 s for stable and 0.96–0.965 s for unstable across the optimization blocks, versus 0.595–0.600 s for Python. Rust's median sampled peak RSS was about 89.3–90.2 MB, versus Python's 23.9–25.9 MB. These are sampled process-tree observations, not enforced resource caps. Function latency for both native candidates includes JSON parsing, allocation, sorting, and output serialization inside the native ABI call. It is not isolated Rust `sort`/`sort_unstable` execution time. Process latency additionally includes worker protocol, IPC, and process overhead; these data cannot attribute differences to language alone.

## Final recommendation and readback limitation

The session recommendation has no unique winner. Its persisted four-objective frontier contains Python and Rust stable; `selected_candidate_id` is null. The validation status remains pending because the optimizer selected no single candidate, even though all five valid holdouts passed. The owner subsequently completed the two-process fresh-server audit without rerunning candidates. Its retained `session-audit.json` confirms that the recomputed recommendation matches across the audit and verification server processes, and that the same 17 experiment IDs are visible in the fresh process. `raw-database.json` from that audit exports 17 experiments, 2,700 measurements, 90 aggregates, 17 results, one session, and the six candidates. The outstanding Rust persistence gate is closed. The audit evidence is retained in [`fresh-server-audit/`](fresh-server-audit/README.md).

The original owner command, retained here for provenance, was:

```bash
cd /home/isobu/src/marginal-mcp
uv run --locked python -m marginal.study.m13_rust_session_audit \
  --project /home/isobu/src/marginal-mcp \
  --config /home/isobu/.config/marginal/config.toml \
  --session-id 5f8d33a1-e561-4931-b02b-352fb3020fab \
  --output /home/isobu/Downloads/m13-rust-sorting-evidence/session-audit.json
```

The utility performs no candidate execution. It recalculates the no-winner recommendation in one newly started server, then starts a second server to confirm that recommendation and all 17 experiment IDs persisted, and writes a raw DuckDB export. The supplied audit response reports both `fresh_process_experiment_ids_match: true` and `fresh_process_recommendations_match: true`.

The repeated-case blocks and one WSL host are the main uncertainty limits. Candidate order was reversed between blocks, but this is not a randomized crossover and block differences may include machine-time drift and candidate-order effects. Preserve both fronts, all negative values, correctness failures, wide intervals, and the no-winner conclusion.
