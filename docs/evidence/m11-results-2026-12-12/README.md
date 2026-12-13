# M11 evidence bundle — December 12, 2026

The final corrected six-workload execution is in `final-mcp-run.json`. Its full persisted MCP session retrieval, including final and superseded session experiment records, is in `persisted-mcp-readback.json`. `statistical-analysis.json` contains the per-size paired 95% block-bootstrap intervals and Pareto analysis used in `docs/results.md`.

The final run contains 31 candidate benchmarks and 21 independent frontier holdout validations (52 total persisted experiments). The MCP readback was repeated after execution, and final candidate/holdout IDs and result payloads were checked against the run output. All 21 final holdout validations were confirmed.

`superseded-pre-pairing-run.json` preserves the earlier run that assigned repeated measurements distinct input blocks. It is retained for audit only and is not used for confidence intervals, Pareto analysis, or claims. The readback also retains earlier failed/incomplete concurrency attempts and pre-correction sessions; see `docs/results.md` for their causes. Those runs were not silently removed from the database.

The analysis uses a seeded 5,000-resample paired block bootstrap by independent input case. Per-size independent-case counts are small; concurrency has one independent case per size and therefore does not support an inferential crossover claim. CPU and RSS are whole-experiment sampled observations, not enforced resource caps. Database function latency combines initialization/table loading, optional index creation, and query execution; protocol v1 does not expose separate numeric phase times.

The current manifest hashes, exact approval review, measurement scopes, execution policy and constraints are documented in `docs/results.md` and `docs/m11-approval-review.md`. M8 and M10 remain deferred; M12 awaits review of these results.
