# M12 controlled policy comparison (December 12, 2026)

`controlled-comparison.json` retains the complete run-level output from the
M12 synthetic policy simulation. It contains 576 policy runs (12 seeds × 2
candidate counts × 2 input scales × 2 budgets × 6 policies), 48 scenario
summaries, 280 paired effect estimates, and the independent synthetic holdout
measurements generated for each estimated frontier. `schema_version` is 1.

Policies: adaptive cost-aware, exhaustive, random, greedy, uniform repetition,
and cost-unaware Optuna TPE. Candidate spaces have 8 or 16 arms; modeled input
scales are 1× and 4×; budgets are N or 2N observations, where N is the arm
count. Each run starts with one baseline observation. The adaptive policy
covers all registered arms before allocating additional repetitions.

## Findings

- At N, adaptive coverage requires N observations, equal to exhaustive search;
  no experiment-count saving is possible under this policy.
- At 2N, adaptive continues to the full 2N budget after covering all N arms,
  whereas exhaustive stops at N. This run therefore shows no savings in
  experiment count or synthetic execution cost over exhaustive.
- Seeded adaptive exploration sometimes discovers feasible and high-quality
  candidates earlier in observation order. That effect depends on this fixed
  synthetic landscape and does not demonstrate real-workload gains.
- For the 16-arm, 4× scale, 32-experiment scenario, paired adaptive-minus-
  exhaustive time-to-first-feasible was −5.25 experiments (95% CI −5.75 to
  −4.67) and time-to-high-quality was −5.00 (CI −6.67 to −3.08). Adaptive also
  used 16 more experiments (CI 16 to 16), 1.141 more synthetic execution
  seconds (CI 1.013 to 1.242), and had 7.16 ms more median optimizer overhead
  (CI 6.15 to 8.27). Frontier regret/recovery matched exhaustive in this
  scenario. This is an artificial-landscape result, not a general efficiency
  gain.
- The file includes paired 95% bootstrap intervals by seed, hypervolume regret,
  true-frontier recovery, optimizer overhead, synthetic cost, feasible/high
  quality discovery time, feasibility/quality violations, and holdout rows.
  Inconclusive pairs remain explicit. The comparison is exploratory, and no
  superiority claim is made.
- Only optimizer overhead is timed on the Windows host. Candidate costs and
  outcomes are deterministic synthetic values; CPU, RSS, actual workload
  latency/throughput, and real execution time were not measured.

Reproduce from the repository root using the command in
[`benchmarks/adaptive/README.md`](../../../benchmarks/adaptive/README.md). The
run is deterministic in modeled outcomes and seed schedule, but the measured
optimizer overhead varies by host and load. The retained evidence file is the
authoritative output for this run.

## Actual MCP workload comparison

`approved-sort-mcp-comparison.json` records the corrected deterministic
comparison against the actual host-configured Marginal MCP server.
`actual-policy-analysis.json` adds fresh MCP session readbacks, pairwise MCP
comparisons, read-only raw-measurement analysis and paired uncertainty. The
MCP-verified approval is `sort-v1`, manifest SHA-256
`1efc7212afef0d70aa54e8d6885864de1df5dfd731d45cf5f2b53f5848ad9df6`, with
five approved candidates. The active server did not expose the six M11
cross-domain approvals, and the host configuration was not changed.

The actual comparison has 36 sessions (six policies × two trial budgets ×
three search seeds), 255 benchmark records, and 36 independently split holdout
validations. Four repetitions were requested per benchmark; each workload
input is pinned to seed 42 and the analysis pairs observations by eight
input-case blocks. Fresh MCP readback confirmed all 36 persisted session
experiment ID sets; adaptive decision records were included in readbacks. The
analysis opened DuckDB read-only. The benchmark metric outcomes were 225
correct and 30 incorrect-control failures. Native was selected and independently
confirmed in all 36 sessions. The incorrect control was retained as infeasible.

At budget 5, adaptive and exhaustive both used five experiments; the adaptive
minus exhaustive charged-time effect was +0.177 s (95% paired bootstrap CI
−0.080 to +0.687; three search seeds). Adaptive added +0.115 s optimizer
overhead (CI +0.112 to +0.118). At budget 10, adaptive used five more
experiments than exhaustive (+5; CI +5 to +5), +2.490 charged seconds (CI
+2.248 to +2.844), and +0.302 s optimizer overhead (CI +0.277 to +0.339).
Thus the actual workload study shows no experiment or execution-cost savings.
No alternative showed a supported function-latency improvement in the
exhaustive five-trial comparisons. The MCP frontier varied by run; native was
the chosen point each time. No crossover is established from one pinned input
seed, eight cases and very short function timings.

The server-declared metrics are function latency, process latency, CPU seconds
and peak RSS. Throughput is unavailable; exact correctness is the only quality
metric. The manifest has no numeric CPU/RSS resource limits. CPU and RSS are
sampled observations, while execution deadlines and adaptive budgets are
enforced. Three search seeds vary policy scheduling, not the workload data.
Intervals are exploratory and do not establish cross-dataset benefit. All
negative, failed and inconclusive results remain in the evidence files.

This earlier 36-session study used a stale isolated one-workload config. It remains preserved unchanged but is not evidence that the six M11 approvals were absent. The active-config correction and fresh sort-only run are recorded below.

## Active host-config correction and fresh actual-MCP rerun

The original host-approved config was restored without modification. A doctor check and deterministic MCP listing verified all seven valid workload pins, including all six M11 fingerprints. The earlier 36-session report above remains a separate sort-only run with the stale isolated config.

A new deterministic actual-MCP run used the original seven-pin config for sort-v1: six policies, two budgets, three policy seeds, 36 sessions, 255 benchmark records (225 correct, 30 incorrect-control failures), and 36 independent holdouts. All 36 session experiment sets were verified by fresh `get_session`; 30 candidate comparisons were available, and raw measurement analysis used DuckDB read-only. The new run and corrected readback are `actual-policy-study-active-config.json` and `actual-policy-readback-active-config-corrected.json`.

At budget 5, adaptive and exhaustive both used five trials. Adaptive charged +0.062 seconds (paired 95% CI +0.001 to +0.169) and optimizer overhead +0.122 seconds (CI +0.110 to +0.133). At budget 10, adaptive used five extra trials and +3.155 charged seconds (CI +2.811 to +3.438); optimizer overhead was +0.354 seconds (CI +0.341 to +0.366). Frontier recovery was lower for adaptive at both budgets. Native was selected and holdout-confirmed in all sessions. The greedy policy repeated native and did not measure alternatives. Three correct alternatives were slower on function latency across all three seeds; the wrong control failed correctness. There is no throughput metric or numeric CPU/RSS cap, and the fixed input seed means the three search seeds are not independent datasets.

The corrected readback names its hypervolume value as the signed exhaustive-one-pass-minus-policy difference on noisy in-sample points. It is not true regret and can be negative. The six other approved workloads are now visible through the actual MCP server, but this earlier run remains a sort-only M12 study and does not complete cross-domain policy evaluation. M12 was incomplete at this checkpoint; see the final status below.

## Actual six-workload MCP policy evaluation (December 13, 2026)

The deterministic actual-MCP study verified all six unchanged M11 workload fingerprints using the original host-approved config. It completed 72 sessions: three policies (adaptive full coverage, adaptive budgeted subset, fixed order), two budgets per workload, two policy seeds and six workloads. Candidate spaces contained 4–10 approved arms. It retained 276 benchmark executions, 72 selected-candidate holdouts, 72 fresh MCP readbacks and 72 paired comparisons. All holdouts passed. Fourteen incorrect/infeasible executions and 130 indeterminate candidate-session classifications were preserved.

The first sorting session setup had a throughput-unit mismatch (`values/s` instead of the approved `items/s`); MCP rejected session creation before candidate execution. The failure remains in the run artifact, the exact pinned unit was corrected and the study resumed. The output files are `cross-domain-policy-study.json`, `cross-domain-policy-readback.json`, `cross-domain-policy-analysis.json` and `cross-domain-policy-analysis.md`.

Within-session candidate effects use paired seeded 95% block-bootstrap intervals over repeated cases. Two policy seeds and one pinned dataset seed per workload do not support a reliable policy-level confidence interval. Full coverage used the same experiment count as fixed order at matched budgets and showed no consistent cost savings. CPU/RSS are sampled, while the host runtime deadline and session budgets are enforced. SQLite function time combines initialization/loading, optional index creation and query execution; process time includes protocol overhead.

At that checkpoint, the actual-MCP study did not test independent dataset seeds, broader large candidate spaces or the requested variety of artificial landscapes. Scalar acquisition still prioritizes function latency; no EHVI or constraint-aware multiobjective acquisition is implemented. Interruption/recovery, active reservation restart, concurrent duplicate prevention, and the complete failure-path matrix remained unverified then. See the analysis for candidate-level paired effects, estimated frontiers, selected arms and holdout measurements.
## Synthetic landscape and scale matrix

`m12_scenario_matrix.py` complements the smaller twelve-seed synthetic policy study. It uses six matched seeds per condition, 4/16/64 arms, baseline-dominant/superior-alternative/Pareto-tradeoff/infeasible-trap landscapes, stable/noisy observations, heterogeneous candidate costs and N/2N budgets. It compares adaptive cost-aware, exhaustive, random and greedy policies. It is a deterministic simulation only; no candidate code is run. Reproduce with:

```powershell
uv run --locked --extra adaptive python -m benchmarks.adaptive.m12_scenario_matrix --seeds 6 --output docs/evidence/m12-adaptive-2026-12-12/scenario-matrix.json
```

The retained output has 1,152 policy runs and 288 paired 95% bootstrap effects. Across 48 matched conditions, adaptive achieved no statistically supported experiment-count or synthetic-cost reduction versus exhaustive (22 conditions favored exhaustive; 26 were tied or inconclusive). Optimizer overhead was higher for adaptive in all 48. Frontier regret/recovery differed with an interval favoring adaptive in one condition; 47 remained inconclusive. Time to first feasible was inconclusive in all 48. See `scenario-matrix.md`; do not generalize these artificial results to the six host-approved workloads.

## Final M12 scope and verification

The actual six-workload comparison and the 1,152-run simulation together show
no consistent experiment-count, execution-cost, or Pareto-quality advantage
for adaptive under tested conditions. Full-coverage adaptive matched fixed
order trial counts and showed no consistent measured charged-cost savings.
Synthetic outcomes do not represent measured workload improvements. Adaptive
remains optional; exhaustive is recommended for small affordable finite sets.
Budgeted subset results keep untested candidates indeterminate.

The adaptive acquisition uses one scalar primary objective. The measured
Pareto analysis over the complete declared objective vector remains the
authoritative multi-objective result. EHVI and other joint-posterior methods
are explicitly deferred until independent objective observations, calibrated
uncertainty, and a demonstrated use case are available. This deferral is not an
implemented capability.

The confidence adjustment is finite-family Bonferroni under an approximately
normal, independent-observation assumption. It is not anytime-valid for
arbitrary dependence or non-normal data. Missing objective uncertainty
requests another observation; missing constraint evidence remains unknown.
Statistical confidence, practical significance, feasibility probability,
expected improvement, and experimental cost are reported as separate
quantities. Estimated cost is used for proposal admission; charged runtime is
the persisted resource account.

Reliability regression coverage now exercises MCP restart/replay and immutable
budgets; identical concurrent request IDs and complete-budget retries;
persisted exhaustion decisions and indeterminate untested candidates; live
host artifact approval rechecks; and actual MCP failed/timed-out experiments,
including worker termination and adaptive budget exhaustion after the timeout.
Orchestration and ledger integration tests cover interrupted
active-reservation recovery, conservative charging, incomplete observations,
failed/timed-out reservations, and atomic single-flight reservation accounting.
The MCP duplicate-request regression found and fixed a bug where adaptive
exhaustion was checked before idempotency; a valid retry now returns its
persisted result without a second execution.

Final local Windows checks passed: 335 tests, 5 skipped, 80% branch coverage;
Ruff check/format; strict mypy for 43 package sources; sdist and wheel builds;
and an installed-wheel CLI smoke test. The local Docker Desktop daemon was not
running, but GitHub Actions run [#115](https://github.com/Israelobuk/marginal-mcp/actions/runs/49141305162)
passed on Ubuntu and Windows. Linux completed the digest-pinned Docker probe;
both platforms completed tests, builds, and installed-wheel smoke. No new
datasets or host approvals were used. Earlier paragraphs saying M12 remains
incomplete record the state at those earlier checkpoints and are superseded by
this section and the current [results report](../../results.md).
