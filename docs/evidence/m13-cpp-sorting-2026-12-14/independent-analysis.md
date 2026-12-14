# M13 C++ Sorting: Independent Raw Evidence Audit

Session `fad5a4d9-fa65-4250-b789-cbafe0afc97c`; workload `m13-int64-sorting-cpp-v1`; approved manifest SHA-256 `c72e28ffae69890dde38762793035df26c5245b570e42a2585b1c43f95f652c6`.

## Integrity and persisted coverage

The original `preflight.json`, `study.json`, and `raw-database.json` were copied byte-for-byte. SHA-256: `4d5c66abd845efefbd607f2b42993ba68355eab9a0b0de64ff6cddfd5923dadb`, `d57e83c3ce1a5e6bd306e8f0c7fa1e5d68ec6a3958459b567341292afb17f572`, and `726fc2d2bd999eb877eaa8220c76fb81e8a6a75a90b84ad216e040f2046e985e` respectively.

Raw export counts: 1 session, 7 candidates, 20 experiments, 20 results, 3240 measurements, 108 aggregate metrics, and 1 recommendation. Same-server and fresh-server readbacks match the 20 experiment IDs and recommendation.

The four persisted objectives are minimize function latency (ms), process latency (ms), sampled CPU (s), and sampled peak RSS (bytes). Each of the 14 optimization experiments has 30 paired cases in its seed cohort. Each of the six valid candidates has a 30-case holdout with confirmed correctness/validation. The two incorrect-reverse optimization attempts failed exact correctness and retain no metric rows; their 60 failed attempts remain in the experiment records.

The two seed cohorts reuse the same optimization cases and are not pooled. Each optimization block has 30 case IDs representing 27 distinct input fingerprints. Holdout overlaps optimization on 3 distinct input fingerprints, represented by six repeated case IDs (holdout-independent-int64-boundaries-n32, holdout-independent-int64-boundaries-n4096, holdout-independent-int64-boundaries-n65536, holdout-int64-boundaries-n32, holdout-int64-boundaries-n4096, holdout-int64-boundaries-n65536); paired holdout intervals therefore use only the 24 disjoint input fingerprints. All 30 holdout cases remain correctness checks.

## Descriptive per-case medians

All values below are medians reproduced from raw measurements. Throughput is items/s; RSS is MiB. Build seconds are reported separately and are included in charged experiment runtime, not function latency.

| Cohort | Candidate | Correctness | Function ms | Process ms | Function items/s | Process items/s | CPU s | Peak RSS | Build s |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 20261213 | python-sort | passed | 0.605376 | 43.005375 | 10,499,856 | 81,757 | 0.570 | 24.06 MiB | — |
| 20261213 | numpy-sort | passed | 0.580761 | 40.933528 | 8,992,619 | 89,389 | 1.700 | 38.39 MiB | — |
| 20261213 | c-qsort | passed | 0.499688 | 42.322514 | 6,490,591 | 72,524 | 0.730 | 70.32 MiB | 0.4141869949999091 |
| 20261213 | cpp-qsort | passed | 0.556858 | 52.410623 | 5,898,808 | 68,647 | 0.730 | 70.44 MiB | 0.4772129529992526 |
| 20261213 | rust-sort-stable | passed | 0.413833 | 58.634074 | 8,953,316 | 56,153 | 0.830 | 86.11 MiB | 0.9787658780005586 |
| 20261213 | rust-sort-unstable | passed | 0.357353 | 61.743074 | 9,780,134 | 62,665 | 0.940 | 86.01 MiB | 0.6335277430007409 |
| 20261214 | python-sort | passed | 0.680033 | 43.312701 | 7,227,490 | 80,604 | 0.465 | 24.77 MiB | — |
| 20261214 | numpy-sort | passed | 0.584405 | 38.296971 | 8,286,796 | 84,950 | 1.605 | 40.35 MiB | — |
| 20261214 | c-qsort | passed | 0.485646 | 49.770515 | 6,056,126 | 69,075 | 0.665 | 71.19 MiB | 0.3232635960011976 |
| 20261214 | cpp-qsort | passed | 0.485918 | 54.079543 | 6,392,458 | 63,569 | 0.685 | 71.18 MiB | 0.3432159510011843 |
| 20261214 | rust-sort-stable | passed | 0.366966 | 57.889933 | 9,236,020 | 64,205 | 0.785 | 85.12 MiB | 0.5852811920012755 |
| 20261214 | rust-sort-unstable | passed | 0.475495 | 68.132639 | 7,439,373 | 54,599 | 0.910 | 85.14 MiB | 0.7691057269985322 |
| holdout | python-sort | passed | 0.408897 | 40.500785 | 10,502,571 | 88,991 | 0.500 | 22.80 MiB | — |
| holdout | numpy-sort | passed | 0.604346 | 38.659681 | 9,416,814 | 91,155 | 1.640 | 38.57 MiB | — |
| holdout | c-qsort | passed | 0.490344 | 45.401850 | 6,913,715 | 72,392 | 0.720 | 70.62 MiB | 0.34313032300269697 |
| holdout | cpp-qsort | passed | 0.402388 | 40.213677 | 6,281,206 | 73,310 | 0.715 | 70.61 MiB | 0.3641236459989159 |
| holdout | rust-sort-stable | passed | 0.314508 | 54.733478 | 9,881,401 | 66,846 | 0.815 | 85.96 MiB | 0.5858027030008088 |
| holdout | rust-sort-unstable | passed | 0.346876 | 57.316426 | 10,877,310 | 67,723 | 0.815 | 85.98 MiB | 0.6053522920010437 |

The C++ candidate calls C `qsort` through the shared native ABI. This verifies C++ adapter execution, not idiomatic `std::sort` performance. Function latency includes JSON parsing, native allocation, sorting, and output serialization inside the ABI call. Compiler/build time is separate from function latency but is charged to experiment runtime.

## Paired relative effects against Python

Positive percentages favor the alternative. Lower-is-better metrics use `100 × (1 − candidate / Python)`; throughput uses `100 × (candidate / Python − 1)`. Percentile 95% intervals are an independent reproduction using 10,000 paired input-fingerprint block resamples, with the same blocks for numerator and baseline. Duplicate case IDs with identical input are averaged within one independent block. Seed cohorts are separate; holdout intervals exclude the three overlapping input fingerprints. Intervals are exploratory, unadjusted for multiple comparisons, and do not establish language-level causal effects.

| Cohort | Candidate | Metric | Relative effect, 95% CI | Independent blocks | Interpretation |
|---|---|---|---:|---:|---|
| 20261213 | numpy-sort | function_latency_ms | +4.32% [-97.85, +36.81] | 27 | inconclusive |
| 20261213 | numpy-sort | process_latency_ms | +4.39% [+1.85, +6.33] | 27 | interval above zero |
| 20261213 | numpy-sort | function_throughput_per_second | -63.79% [-79.79, -22.20] | 27 | interval below zero |
| 20261213 | numpy-sort | process_throughput_per_second | +3.32% [-2.52, +9.01] | 27 | inconclusive |
| 20261213 | numpy-sort | cpu_seconds | -206.06% [-233.66, -184.52] | 27 | interval below zero |
| 20261213 | numpy-sort | peak_rss_bytes | -60.61% [-61.98, -59.53] | 27 | interval below zero |
| 20261213 | c-qsort | function_latency_ms | -39.30% [-150.44, +0.02] | 27 | inconclusive |
| 20261213 | c-qsort | process_latency_ms | -0.35% [-5.39, +2.17] | 27 | inconclusive |
| 20261213 | c-qsort | function_throughput_per_second | -73.84% [-83.91, -46.58] | 27 | interval below zero |
| 20261213 | c-qsort | process_throughput_per_second | -10.34% [-19.33, -4.25] | 27 | interval below zero |
| 20261213 | c-qsort | cpu_seconds | -28.49% [-30.40, -27.09] | 27 | interval below zero |
| 20261213 | c-qsort | peak_rss_bytes | -194.35% [-197.20, -192.23] | 27 | interval below zero |
| 20261213 | cpp-qsort | function_latency_ms | -44.56% [-170.96, +0.87] | 27 | inconclusive |
| 20261213 | cpp-qsort | process_latency_ms | -12.02% [-17.62, -7.56] | 27 | interval below zero |
| 20261213 | cpp-qsort | function_throughput_per_second | -76.96% [-85.75, -53.88] | 27 | interval below zero |
| 20261213 | cpp-qsort | process_throughput_per_second | -21.50% [-30.18, -15.51] | 27 | interval below zero |
| 20261213 | cpp-qsort | cpu_seconds | -29.96% [-31.50, -28.56] | 27 | interval below zero |
| 20261213 | cpp-qsort | peak_rss_bytes | -194.86% [-197.69, -192.75] | 27 | interval below zero |
| 20261213 | rust-sort-stable | function_latency_ms | +8.79% [-97.99, +43.08] | 27 | inconclusive |
| 20261213 | rust-sort-stable | process_latency_ms | -4.89% [-15.48, -0.09] | 27 | interval below zero |
| 20261213 | rust-sort-stable | function_throughput_per_second | -66.91% [-81.32, -29.93] | 27 | interval below zero |
| 20261213 | rust-sort-stable | process_throughput_per_second | -28.26% [-41.15, -16.97] | 27 | interval below zero |
| 20261213 | rust-sort-stable | cpu_seconds | -50.75% [-55.54, -45.52] | 27 | interval below zero |
| 20261213 | rust-sort-stable | peak_rss_bytes | -255.99% [-257.72, -253.17] | 27 | interval below zero |
| 20261213 | rust-sort-unstable | function_latency_ms | +15.02% [-71.53, +44.86] | 27 | inconclusive |
| 20261213 | rust-sort-unstable | process_latency_ms | -6.12% [-17.23, -2.05] | 27 | interval below zero |
| 20261213 | rust-sort-unstable | function_throughput_per_second | -65.40% [-78.84, -29.54] | 27 | interval below zero |
| 20261213 | rust-sort-unstable | process_throughput_per_second | -29.48% [-41.81, -19.28] | 27 | interval below zero |
| 20261213 | rust-sort-unstable | cpu_seconds | -68.80% [-73.61, -63.43] | 27 | interval below zero |
| 20261213 | rust-sort-unstable | peak_rss_bytes | -255.58% [-257.32, -252.89] | 27 | interval below zero |
| 20261214 | numpy-sort | function_latency_ms | +25.96% [-57.57, +53.68] | 27 | inconclusive |
| 20261214 | numpy-sort | process_latency_ms | +8.53% [-0.52, +18.66] | 27 | inconclusive |
| 20261214 | numpy-sort | function_throughput_per_second | -63.28% [-75.65, -32.83] | 27 | interval below zero |
| 20261214 | numpy-sort | process_throughput_per_second | +7.62% [-3.90, +18.82] | 27 | inconclusive |
| 20261214 | numpy-sort | cpu_seconds | -263.81% [-357.17, -205.57] | 27 | interval below zero |
| 20261214 | numpy-sort | peak_rss_bytes | -69.48% [-72.86, -66.70] | 27 | interval below zero |
| 20261214 | c-qsort | function_latency_ms | -20.11% [-131.47, +19.96] | 27 | inconclusive |
| 20261214 | c-qsort | process_latency_ms | +2.07% [-9.16, +13.09] | 27 | inconclusive |
| 20261214 | c-qsort | function_throughput_per_second | -73.59% [-81.78, -52.20] | 27 | interval below zero |
| 20261214 | c-qsort | process_throughput_per_second | -13.92% [-27.03, -0.82] | 27 | interval below zero |
| 20261214 | c-qsort | cpu_seconds | -41.35% [-50.17, -35.29] | 27 | interval below zero |
| 20261214 | c-qsort | peak_rss_bytes | -208.18% [-221.57, -198.07] | 27 | interval below zero |
| 20261214 | cpp-qsort | function_latency_ms | -18.76% [-129.37, +20.37] | 27 | inconclusive |
| 20261214 | cpp-qsort | process_latency_ms | +2.40% [-7.64, +13.24] | 27 | inconclusive |
| 20261214 | cpp-qsort | function_throughput_per_second | -73.86% [-81.39, -54.53] | 27 | interval below zero |
| 20261214 | cpp-qsort | process_throughput_per_second | -13.53% [-27.45, -0.60] | 27 | interval below zero |
| 20261214 | cpp-qsort | cpu_seconds | -48.81% [-59.55, -42.08] | 27 | interval below zero |
| 20261214 | cpp-qsort | peak_rss_bytes | -208.15% [-221.54, -198.28] | 27 | interval below zero |
| 20261214 | rust-sort-stable | function_latency_ms | +29.01% [-48.07, +54.78] | 27 | inconclusive |
| 20261214 | rust-sort-stable | process_latency_ms | +4.59% [-6.24, +13.07] | 27 | inconclusive |
| 20261214 | rust-sort-stable | function_throughput_per_second | -62.90% [-73.89, -34.79] | 27 | interval below zero |
| 20261214 | rust-sort-stable | process_throughput_per_second | -19.35% [-33.98, -4.77] | 27 | interval below zero |
| 20261214 | rust-sort-stable | cpu_seconds | -69.55% [-79.21, -62.86] | 27 | interval below zero |
| 20261214 | rust-sort-stable | peak_rss_bytes | -275.91% [-295.36, -260.38] | 27 | interval below zero |
| 20261214 | rust-sort-unstable | function_latency_ms | +22.04% [-72.68, +53.43] | 27 | inconclusive |
| 20261214 | rust-sort-unstable | process_latency_ms | +0.48% [-13.56, +11.01] | 27 | inconclusive |
| 20261214 | rust-sort-unstable | function_throughput_per_second | -65.35% [-75.99, -39.12] | 27 | interval below zero |
| 20261214 | rust-sort-unstable | process_throughput_per_second | -25.83% [-43.33, -8.20] | 27 | interval below zero |
| 20261214 | rust-sort-unstable | cpu_seconds | -92.45% [-108.41, -81.64] | 27 | interval below zero |
| 20261214 | rust-sort-unstable | peak_rss_bytes | -276.02% [-295.57, -260.57] | 27 | interval below zero |
| holdout | numpy-sort | function_latency_ms | +3.19% [-145.36, +41.88] | 24 | inconclusive |
| holdout | numpy-sort | process_latency_ms | -0.37% [-3.05, +2.51] | 24 | inconclusive |
| holdout | numpy-sort | function_throughput_per_second | -71.64% [-84.21, -27.93] | 24 | interval below zero |
| holdout | numpy-sort | process_throughput_per_second | -0.91% [-7.69, +5.76] | 24 | inconclusive |
| holdout | numpy-sort | cpu_seconds | -223.34% [-255.76, -199.70] | 24 | interval below zero |
| holdout | numpy-sort | peak_rss_bytes | -69.37% [-69.74, -69.19] | 24 | interval below zero |
| holdout | c-qsort | function_latency_ms | -33.89% [-162.23, +2.90] | 24 | inconclusive |
| holdout | c-qsort | process_latency_ms | -2.84% [-11.04, +0.09] | 24 | inconclusive |
| holdout | c-qsort | function_throughput_per_second | -78.24% [-86.54, -49.80] | 24 | interval below zero |
| holdout | c-qsort | process_throughput_per_second | -25.36% [-40.70, -11.18] | 24 | interval below zero |
| holdout | c-qsort | cpu_seconds | -44.04% [-47.32, -40.26] | 24 | interval below zero |
| holdout | c-qsort | peak_rss_bytes | -209.46% [-210.65, -208.46] | 24 | interval below zero |
| holdout | cpp-qsort | function_latency_ms | -37.25% [-173.91, +5.67] | 24 | inconclusive |
| holdout | cpp-qsort | process_latency_ms | -3.76% [-10.94, -0.00] | 24 | interval below zero |
| holdout | cpp-qsort | function_throughput_per_second | -77.61% [-86.96, -46.44] | 24 | interval below zero |
| holdout | cpp-qsort | process_throughput_per_second | -24.14% [-39.32, -10.62] | 24 | interval below zero |
| holdout | cpp-qsort | cpu_seconds | -43.06% [-46.42, -39.19] | 24 | interval below zero |
| holdout | cpp-qsort | peak_rss_bytes | -209.45% [-210.70, -208.45] | 24 | interval below zero |
| holdout | rust-sort-stable | function_latency_ms | +13.48% [-88.86, +41.97] | 24 | inconclusive |
| holdout | rust-sort-stable | process_latency_ms | -7.46% [-19.47, -2.83] | 24 | interval below zero |
| holdout | rust-sort-stable | function_throughput_per_second | -69.48% [-81.66, -25.87] | 24 | interval below zero |
| holdout | rust-sort-stable | process_throughput_per_second | -32.50% [-45.97, -19.61] | 24 | interval below zero |
| holdout | rust-sort-stable | cpu_seconds | -63.35% [-68.71, -56.70] | 24 | interval below zero |
| holdout | rust-sort-stable | peak_rss_bytes | -274.80% [-277.06, -270.39] | 24 | interval below zero |
| holdout | rust-sort-unstable | function_latency_ms | +18.71% [-87.27, +47.30] | 24 | inconclusive |
| holdout | rust-sort-unstable | process_latency_ms | -5.77% [-16.10, -2.34] | 24 | interval below zero |
| holdout | rust-sort-unstable | function_throughput_per_second | -68.84% [-81.63, -25.61] | 24 | interval below zero |
| holdout | rust-sort-unstable | process_throughput_per_second | -30.12% [-44.59, -16.98] | 24 | interval below zero |
| holdout | rust-sort-unstable | cpu_seconds | -62.20% [-66.47, -57.18] | 24 | interval below zero |
| holdout | rust-sort-unstable | peak_rss_bytes | -274.88% [-277.14, -270.48] | 24 | interval below zero |

These are measurement-scoped paired estimates on one pinned workload/environment; they are not isolated language/algorithm effects. Thirty observations per experiment are too few for reliable P95/P99 tail claims.

## Four-objective frontiers and optimizer group behavior

Frontiers use the actual four minimized objectives and each seed's persisted median estimates, with exact Pareto dominance and ties retained:

- Seed `20261213`: c-qsort, numpy-sort, python-sort, rust-sort-stable, rust-sort-unstable; incorrect-reverse excluded for failed correctness.
- Seed `20261214`: c-qsort, cpp-qsort, numpy-sort, python-sort, rust-sort-stable; incorrect-reverse excluded for failed correctness.

The optimizer compatibility key includes environment, workload, split, and seed. It cannot combine the two seed buckets. The seven-experiment warning is therefore expected compatibility filtering. The final recommendation uses seed `20261213`; this is one evidence group, not a replication or pooled recommendation.
The study runner's snapshot keyed by trigger seed mapped to evidence seed as follows: `{'20261213': '20261213', '20261214': '20261213'}`. The second snapshot was labelled by when `optimize` ran, but its evidence IDs still came from the first cohort. This is a runner reporting/attribution bug, not an optimizer defect; future runner output must record the actual evidence seed separately.

The persisted recommendation has `estimated_frontier`, `selected_candidate_id: null`, and `validation_status: pending`. All six correct candidates passed their holdouts, and all members of the chosen seed's five-candidate frontier passed. The recommendation validation field is currently tied to an explicitly selected candidate; because trade-offs prevented a unique selection and the runner invoked `optimize` after holdouts, the persisted top-level status remains pending. This should be read as no selected winner to validate, not as a holdout failure. The per-candidate confirmed results are retained separately.

## Provenance, budget, and limits

Session budget: 20/24 trials and 193.390/1800 charged seconds. CPU and RSS are sampled observations, not enforced ceilings; the host runtime budget is enforced.

Every C, C++, and Rust experiment has compiler, source, configuration, dependency, flags, target, build-time, and artifact SHA-256 provenance. Compiler/source pins match the owner-host preflight. Configuration and dependency hashes remain stable per candidate. The actual compiled binary files were not exported, so artifact SHA-256 values are verified as persisted provenance, not rehashed from binary bytes here. Rust artifact digests vary by build; the evidence preserves each value. C++ uses the owner-pinned G++ 13.3.0 executable SHA-256 `ad9c7cecc1abde5f9da20189dad25b53bf0ff1c6abd7cfed5545455bbd7b1fc7`, target `x86_64-linux-gnu`.

The observed tables are descriptive medians. Relative intervals resample paired input-case blocks, not individual language runtimes as a causal treatment; cases are heterogeneous and only 27 holdout cases are disjoint from optimization. No objective weights or unique winner are inferred.

The two earlier failed C++ preflight attempts remain in the prior evidence bundle and are not rewritten as executions. This new bundle is the successful owner-approved execution. The original raw files are retained unchanged under `original/`.
