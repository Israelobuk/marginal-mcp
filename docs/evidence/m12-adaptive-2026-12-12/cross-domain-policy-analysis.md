# M12 Actual MCP Cross-Domain Policy Study

Completed sessions: **72** across **6** host-approved workloads. Fresh MCP readbacks: **72**; persisted experiment ID sets verified: **True**. Pairwise comparisons: **72**.

Two optimizer seeds were used per policy and budget, while each host-pinned workload retained its approved input seed. Policy-level ranges are descriptive only; two seeds do not support a reliable policy-level confidence interval. Within-session candidate effects use the MCP paired 95% seeded block-bootstrap interval over repeated workload cases.

CPU and peak RSS are sampled process-tree observations; only the host runtime deadline is enforced. Database timing combines initialization/loading, optional index creation, and query execution for function latency; process latency includes protocol overhead.

The failed sorting session setup (`values/s` supplied instead of the approved `items/s`) was rejected before candidate execution, retained in the evidence, corrected from the pinned manifest, and resumed.

| Workload | Policy | Trial budget | Mean experiments | Mean charged seconds incl. holdout | Selected implementations (two seeds) | Holdouts confirmed | Frontier sizes |
|---|---|---:|---:|---:|---|---:|---|
| concurrent-shard-aggregation-v1 | adaptive_budgeted_subset | 5 | 5.0 | 34.116 | serial, serial | 2/2 | 3, 2 |
| concurrent-shard-aggregation-v1 | adaptive_budgeted_subset | 10 | 10.0 | 50.759 | thread_pool, thread_pool | 2/2 | 4, 5 |
| concurrent-shard-aggregation-v1 | adaptive_full_coverage | 5 | 5.0 | 35.203 | serial, thread_pool | 2/2 | 4, 3 |
| concurrent-shard-aggregation-v1 | adaptive_full_coverage | 10 | 10.0 | 58.718 | thread_pool, serial | 2/2 | 8, 3 |
| concurrent-shard-aggregation-v1 | fixed_order | 5 | 5.0 | 31.212 | thread_pool, thread_pool | 2/2 | 3, 5 |
| concurrent-shard-aggregation-v1 | fixed_order | 10 | 10.0 | 53.118 | thread_pool, thread_pool | 2/2 | 8, 5 |
| m11-numerical-integration-v1 | adaptive_budgeted_subset | 2 | 2.0 | 2.640 | numpy_chunked_midpoint, baseline_midpoint | 2/2 | 2, 1 |
| m11-numerical-integration-v1 | adaptive_budgeted_subset | 4 | 4.0 | 3.969 | numpy_chunked_midpoint, compensated_midpoint | 2/2 | 2, 1 |
| m11-numerical-integration-v1 | adaptive_full_coverage | 2 | 2.0 | 2.423 | baseline_midpoint, baseline_midpoint | 2/2 | 2, 2 |
| m11-numerical-integration-v1 | adaptive_full_coverage | 4 | 4.0 | 3.719 | numpy_chunked_midpoint, numpy_chunked_midpoint | 2/2 | 2, 3 |
| m11-numerical-integration-v1 | fixed_order | 2 | 2.0 | 2.110 | baseline_midpoint, baseline_midpoint | 2/2 | 1, 1 |
| m11-numerical-integration-v1 | fixed_order | 4 | 4.0 | 3.555 | numpy_chunked_midpoint, numpy_chunked_midpoint | 2/2 | 3, 3 |
| m11-sorting-scalability-v1 | adaptive_budgeted_subset | 2 | 2.0 | 15.015 | builtin_sort, builtin_sort | 2/2 | 2, 1 |
| m11-sorting-scalability-v1 | adaptive_budgeted_subset | 5 | 5.0 | 28.742 | builtin_sort, builtin_sort | 2/2 | 1, 1 |
| m11-sorting-scalability-v1 | adaptive_full_coverage | 2 | 2.0 | 14.133 | builtin_sort, builtin_sort | 2/2 | 1, 2 |
| m11-sorting-scalability-v1 | adaptive_full_coverage | 5 | 5.0 | 28.124 | numpy_sort, numpy_sort | 2/2 | 3, 3 |
| m11-sorting-scalability-v1 | fixed_order | 2 | 2.0 | 14.187 | builtin_sort, builtin_sort | 2/2 | 1, 1 |
| m11-sorting-scalability-v1 | fixed_order | 5 | 5.0 | 27.844 | numpy_sort, numpy_sort | 2/2 | 3, 3 |
| m11-sqlite-region-aggregation-v1 | adaptive_budgeted_subset | 2 | 2.0 | 4.476 | python_aggregate, python_aggregate | 2/2 | 1, 1 |
| m11-sqlite-region-aggregation-v1 | adaptive_budgeted_subset | 4 | 4.0 | 6.749 | table_scan, table_scan | 2/2 | 2, 2 |
| m11-sqlite-region-aggregation-v1 | adaptive_full_coverage | 2 | 2.0 | 4.672 | python_aggregate, table_scan | 2/2 | 1, 1 |
| m11-sqlite-region-aggregation-v1 | adaptive_full_coverage | 4 | 4.0 | 6.977 | python_aggregate, python_aggregate | 2/2 | 1, 1 |
| m11-sqlite-region-aggregation-v1 | fixed_order | 2 | 2.0 | 4.594 | table_scan, python_aggregate | 2/2 | 2, 1 |
| m11-sqlite-region-aggregation-v1 | fixed_order | 4 | 4.0 | 6.242 | python_aggregate, python_aggregate | 2/2 | 1, 1 |
| m11-transaction-event-aggregation-v1 | adaptive_budgeted_subset | 2 | 2.0 | 2.250 | fused, chunked | 2/2 | 1, 1 |
| m11-transaction-event-aggregation-v1 | adaptive_budgeted_subset | 4 | 4.0 | 3.812 | fused, sorted_groups | 2/2 | 1, 2 |
| m11-transaction-event-aggregation-v1 | adaptive_full_coverage | 2 | 2.0 | 2.234 | chunked, materialized | 2/2 | 2, 2 |
| m11-transaction-event-aggregation-v1 | adaptive_full_coverage | 4 | 4.0 | 4.015 | fused, chunked | 2/2 | 3, 2 |
| m11-transaction-event-aggregation-v1 | fixed_order | 2 | 2.0 | 2.211 | sorted_groups, fused | 2/2 | 2, 1 |
| m11-transaction-event-aggregation-v1 | fixed_order | 4 | 4.0 | 3.696 | chunked, fused | 2/2 | 3, 3 |
| m11-transaction-scoring-inference-v1 | adaptive_budgeted_subset | 2 | 2.0 | 2.234 | float64_reference, float64_reference | 2/2 | 1, 2 |
| m11-transaction-scoring-inference-v1 | adaptive_budgeted_subset | 4 | 4.0 | 4.656 | float64_reference, float32_vectorized | 2/2 | 2, 2 |
| m11-transaction-scoring-inference-v1 | adaptive_full_coverage | 2 | 2.0 | 2.750 | float32_vectorized, float64_vectorized | 2/2 | 2, 2 |
| m11-transaction-scoring-inference-v1 | adaptive_full_coverage | 4 | 4.0 | 4.773 | float64_reference, float64_vectorized | 2/2 | 3, 4 |
| m11-transaction-scoring-inference-v1 | fixed_order | 2 | 2.0 | 2.452 | float64_reference, float64_reference | 2/2 | 1, 1 |
| m11-transaction-scoring-inference-v1 | fixed_order | 4 | 4.0 | 5.265 | float32_vectorized, float32_vectorized | 2/2 | 4, 4 |

Paired charged-execution and trial-count deltas versus fixed order (by matching workload, budget and policy seed; descriptive n=2, no policy-level CI):

| Workload | Policy | Budget | Charged-second deltas by seed | Experiment-count deltas by seed |
|---|---|---:|---|---|
| concurrent-shard-aggregation-v1 | adaptive_full_coverage | 5 | +6.595, +1.389 | +0, +0 |
| concurrent-shard-aggregation-v1 | adaptive_budgeted_subset | 5 | +5.453, +0.357 | +0, +0 |
| concurrent-shard-aggregation-v1 | adaptive_full_coverage | 10 | +14.920, -3.720 | +0, +0 |
| concurrent-shard-aggregation-v1 | adaptive_budgeted_subset | 10 | +1.172, -5.891 | +0, +0 |
| m11-numerical-integration-v1 | adaptive_full_coverage | 2 | +0.250, +0.375 | +0, +0 |
| m11-numerical-integration-v1 | adaptive_budgeted_subset | 2 | +0.719, +0.342 | +0, +0 |
| m11-numerical-integration-v1 | adaptive_full_coverage | 4 | +0.640, -0.312 | +0, +0 |
| m11-numerical-integration-v1 | adaptive_budgeted_subset | 4 | +1.046, -0.218 | +0, +0 |
| m11-sorting-scalability-v1 | adaptive_full_coverage | 2 | -1.218, +1.108 | +0, +0 |
| m11-sorting-scalability-v1 | adaptive_budgeted_subset | 2 | -0.921, +2.577 | +0, +0 |
| m11-sorting-scalability-v1 | adaptive_full_coverage | 5 | +0.749, -0.189 | +0, +0 |
| m11-sorting-scalability-v1 | adaptive_budgeted_subset | 5 | +1.032, +0.765 | +0, +0 |
| m11-sqlite-region-aggregation-v1 | adaptive_full_coverage | 2 | -0.110, +0.267 | +0, +0 |
| m11-sqlite-region-aggregation-v1 | adaptive_budgeted_subset | 2 | -0.218, -0.016 | +0, +0 |
| m11-sqlite-region-aggregation-v1 | adaptive_full_coverage | 4 | +1.469, +0.001 | +0, +0 |
| m11-sqlite-region-aggregation-v1 | adaptive_budgeted_subset | 4 | +0.860, +0.156 | +0, +0 |
| m11-transaction-event-aggregation-v1 | adaptive_full_coverage | 2 | -0.047, +0.093 | +0, +0 |
| m11-transaction-event-aggregation-v1 | adaptive_budgeted_subset | 2 | +0.078, +0.001 | +0, +0 |
| m11-transaction-event-aggregation-v1 | adaptive_full_coverage | 4 | +0.515, +0.124 | +0, +0 |
| m11-transaction-event-aggregation-v1 | adaptive_budgeted_subset | 4 | +0.093, +0.140 | +0, +0 |
| m11-transaction-scoring-inference-v1 | adaptive_full_coverage | 2 | +0.048, +0.548 | +0, +0 |
| m11-transaction-scoring-inference-v1 | adaptive_budgeted_subset | 2 | -0.422, -0.014 | +0, +0 |
| m11-transaction-scoring-inference-v1 | adaptive_full_coverage | 4 | -0.890, -0.095 | +0, +0 |
| m11-transaction-scoring-inference-v1 | adaptive_budgeted_subset | 4 | -1.249, +0.030 | +0, +0 |

Candidate-level paired comparison effects and 95% intervals, complete frontiers, feasibility classifications, quality metrics, and persisted IDs are in the companion JSON. Unmeasured arms remain indeterminate; one-pass budgeted subsets do not claim evidence about them. No baseline-relative policy benefit should be inferred from the two-seed study alone.
