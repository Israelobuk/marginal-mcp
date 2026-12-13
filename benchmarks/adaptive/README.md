# M12 adaptive policy evaluation

`m12_policy_eval.py` is a deterministic, controlled **synthetic policy
simulation**. It compares the implemented cost-aware finite-arm policy with
exhaustive search, random search, greedy latency selection, uniform repetition,
and cost-unaware Optuna TPE. It runs 12 paired seeds for 8- and 16-arm spaces,
two synthetic input scales, and budgets of one and two experiments per arm.

Run from the repository root with the adaptive extra installed:

```powershell
uv run --locked --extra adaptive python benchmarks/adaptive/m12_policy_eval.py --seeds 12 --output docs/evidence/m12-adaptive-2026-12-12/controlled-comparison.json
```

Each strategy starts with one baseline observation. Exhaustive search stops
after one observation per arm. The other strategies may repeat or omit arms.
The adaptive strategy first covers every arm, then allocates repetitions using
normal expected improvement per estimated synthetic execution second and an
estimated quality-constraint feasibility probability. The modeled objectives
are latency and memory, with a synthetic quality floor. Four seeded cases make
each optimization observation; a separate seed generates holdout rows for
each estimated frontier. Across-seed paired bootstrap intervals retain the
effect direction and 95% bounds. Optimizer wall time is measured locally.

The candidate outcomes and execution costs are formulas, not program runs.
There are no actual M11 candidate executions, measured function/process
latencies, actual throughput, CPU or RSS measurements, or real resource
constraints in this comparison. Holdout rows validate the policy only within
the artificial landscape. These results do not establish that the optimizer
will improve real workloads.

The retained full output, scenario summaries, paired effects, and limitations
are described in [`../../docs/evidence/m12-adaptive-2026-12-12/README.md`](../../docs/evidence/m12-adaptive-2026-12-12/README.md).

## Actual MCP evaluation

`m12_mcp_policy_eval.py` runs deterministic clients against the host-configured
Marginal stdio MCP server and refuses a workload or candidate fingerprint
mismatch. `m12_mcp_readback_analysis.py` retrieves every session again through
MCP, checks persisted experiment IDs, issues pairwise `compare` calls and reads
raw measurements through a read-only DuckDB connection. The retained
`approved-sort-mcp-comparison.json` and `actual-policy-analysis.json` are the
actual evidence. They cover the one workload (`sort-v1`) visible as approved
to the live server, six policies, budgets 5 and 10, and three search seeds.
They do not execute the six M11 cross-domain workloads. The host pins input
seed 42; the study has eight input-case blocks and four repetitions per
benchmark. The metric contract has no throughput metric or numeric CPU/RSS
limits. See the evidence README for measured outcomes and inference limits.

## M12 policy decision

Use exhaustive evaluation as the default for small affordable finite candidate sets. Use budgeted subset only under an explicit candidate limit; candidates outside that subset remain untested and indeterminate. Adaptive repetition allocation is optional and experimental. It uses a scalar primary objective, while the measured Pareto analysis remains the authoritative multi-objective result. No adaptive-superiority claim is supported by these results.

The actual-MCP policy harness must use the current host-approved configuration supplied with `--config`; an earlier isolated one-workload file is preserved as a separate historical study. The active server verified all six unchanged M11 pins plus sort-v1. See [`../../docs/results.md`](../../docs/results.md) for the corrected raw M11 analysis and complete M12 report.

### Actual-MCP evaluation update

The current seven-pin host-approved configuration was used for a fresh actual-MCP sort-only policy comparison. Six policies, two budgets and three policy seeds produced 36 sessions, 255 benchmark records, and 36 confirmed holdouts; each persisted session was re-read through MCP. Adaptive matched exhaustive trial count at budget 5 but used +0.062 charged seconds and +0.122 seconds optimizer overhead. At budget 10 it used five extra trials and +3.155 charged seconds, with +0.354 seconds optimizer overhead. Adaptive frontier recovery was lower than exhaustive at both budgets. All 36 selections were native and holdout-confirmed. Three alternatives were slower on function latency; the exact-correctness negative control failed. CPU and RSS were sampled, and the sort workload has no throughput metric or numeric resource caps. Three policy seeds share a pinned input seed. The signed hypervolume difference is against the noisy exhaustive one-pass sample, not true frontier regret. See the fresh readback and correction in `docs/results.md`; these results do not cover the six other approved workloads.

## Six-domain actual-MCP policy study

`m12_mcp_cross_domain_eval.py` runs the three actual-MCP policies (adaptive full coverage, adaptive budgeted subset, fixed order) against all six unchanged host-approved M11 workload fingerprints at half/full candidate budgets and two policy seeds. It does not send code or manifest paths to MCP; the host config supplies approval, and candidate arms/configurations come from the live approved catalog. The script retains checkpoints and setup failures. `m12_mcp_cross_domain_readback.py` reconnects through stdio MCP, compares only arms actually measured in each session and verifies every persisted benchmark/holdout ID. `m12_mcp_cross_domain_analysis.py` produces the retained paired-effect/frontier/feasibility and policy summaries.

The December 13, 2026 run retained 72 sessions, 276 candidate executions, 72 holdouts, 72 fresh readbacks and 72 paired comparisons. Two policy seeds and one pinned input seed per workload make policy-level ranges descriptive. Within-session paired 95% bootstrap intervals are based on repeated cases. Candidate spaces have 4–10 arms; no broad large-space or independent-dataset claim is made. Full coverage did not reduce trial count compared with fixed order at matched budgets and showed no consistent cost advantage. All holdouts passed; incorrect/infeasible executions and indeterminate candidate-session states remain in the evidence. See `docs/results.md` for limitations, resource-scope distinctions and the retained sorting setup error.

## Synthetic candidate-space and landscape matrix

The deterministic synthetic matrix (`m12_scenario_matrix.py`) compares adaptive cost-aware selection with exhaustive, random and greedy at 4, 16 and 64 arms. It varies baseline-dominant, superior-alternative, Pareto-tradeoff and infeasible-trap landscapes; stable/noisy observations; heterogeneous synthetic candidate costs; six matched seeds; and N/2N budgets. Run it from the repository root:

```powershell
uv run --locked --extra adaptive python -m benchmarks.adaptive.m12_scenario_matrix --seeds 6 --output docs/evidence/m12-adaptive-2026-12-12/scenario-matrix.json
```

This is policy simulation, not execution of workload candidate artifacts. The 1,152 runs and paired 95% bootstrap effects show no interval-supported adaptive reduction in experiments or synthetic execution cost versus exhaustive across 48 matched conditions; adaptive optimizer overhead was higher in all conditions. One frontier comparison favored adaptive and 47 were inconclusive; time-to-first-feasible comparisons were inconclusive in all 48. These synthetic outcomes are not measured workload improvements. EHVI and other joint-posterior acquisition research is deferred until there are independent objective observations, calibrated uncertainty and a demonstrated use case; it is not implemented here.
