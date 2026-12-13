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
