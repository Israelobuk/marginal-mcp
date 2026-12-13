# Marginal

Marginal is a local-first MCP optimization engine for comparing approved software implementations against explicit quality and resource constraints. A shared benchmark engine supports algorithms, database queries, model inference, RAG pipelines, and other workloads whose inputs and outputs can be evaluated. It measures candidate workloads, retains evidence, and helps an agent assess trade-offs. The calling agent supplies candidates; Marginal does not generate or patch application code.

## Status

The Python package includes domain contracts, non-executing workload preparation, read-only discovery of host-approved workloads, host approval of pinned artifacts, a durable experiment budget ledger, a bounded Python worker, quality evaluators, typed measurement aggregation, confidence intervals, conservative constraint classification, Pareto analysis, deterministic recommendation policies, and local DuckDB persistence. Generic throughput can be persisted and used in comparisons and optimization objectives when a workload declares per-case work units. Benchmark measurements retain units and measurement scopes; incorrect candidates are excluded from metric evidence. CPU and peak RSS samples describe observed consumption and do not constitute enforced caps. The CLI supports setup, preparation, approval, diagnostics, approved workload inspection, and a local stdio MCP server. See the [CLI reference](docs/cli-reference.md), [workload authoring guide](docs/workload-authoring.md), [evaluator guide](docs/custom-evaluators.md), and [PLAN.md](PLAN.md) for project status.

The project is backend-only and local-first, with Python candidates and local stdio MCP transport. Optional restricted Docker execution is host-selected and currently supported on Linux; it does not make arbitrary untrusted code safe. See [Security](docs/security.md) for execution limits and the threat model.

M9 adds approved workload discovery, non-executing project preparation, explicit host approval, and reusable evaluation across algorithm, classification, and database workloads. M9 is complete; see [the M9 demonstrations](examples/m9/README.md) and [measured results](docs/results.md#m9-general-purpose-workloads).

M11's six explicitly approved workloads ran through the refreshed Marginal MCP server. Actual Pareto results include one selected SQLite implementation and unresolved trade-offs for the other workloads; independent holdout results and input-size analysis are recorded. A deliberate incorrect sort and trapezoid candidate failed correctness and remain in the evidence. The complete local checks and M11-specific Linux/Windows CI passed. A post-review audit withdrew five mathematically impossible latency intervals; raw paired samples were later recovered read-only from the original host database and reanalysed with a paired block bootstrap, with the earlier reports preserved. See the [M11 review packet](docs/m11-approval-review.md), [measured results](docs/results.md#m11-cross-domain-benchmark-status), and [retained MCP evidence](docs/evidence/m11-results-2026-12-12/).

M12 remains in progress. A deterministic actual-MCP comparison now covers all six approved M11 workloads: 72 policy sessions (adaptive full coverage, adaptive budgeted subset, fixed order; half/full candidate budgets; two policy seeds), 276 candidate executions, 72 selected-candidate holdouts, 72 fresh persisted-session readbacks and 72 paired comparisons. Every holdout passed; 14 incorrect/infeasible executions and 130 indeterminate candidate-session states remain recorded. Candidate-level 95% paired bootstrap intervals are retained. With only two optimizer seeds and one host-pinned input seed per workload, policy-level ranges are descriptive, not reliable confidence intervals. Full-coverage adaptive used the same experiment counts as fixed order and showed no consistent cost advantage; budgeted subset leaves untested candidates indeterminate. CPU/RSS are sampled, while host runtime deadlines and session budgets are enforced. SQLite function timing includes initialization/loading, optional index creation and query execution. Local checks passed (333 tests, 5 skipped, 80% branch coverage; Ruff, strict mypy, offline package builds and wheel smoke test); [GitHub Actions run #109](https://github.com/Israelobuk/marginal-mcp/actions/runs/49070997910) passed on Ubuntu and Windows. Adaptive scoring remains scalar latency; multiobjective acquisition, broader independent-data evaluation and interruption/concurrency/failure recovery remain open. A six-seed synthetic matrix covered 4/16/64 arms, four landscapes, stable/noisy observations and heterogeneous costs: across 48 matched conditions it found no interval-supported experiment or synthetic-cost savings, while optimizer overhead was higher in all 48. One frontier comparison favored adaptive and 47 were inconclusive; this is simulation evidence, not a real-workload improvement. See the [scenario matrix](docs/evidence/m12-adaptive-2026-12-12/scenario-matrix.md). M12 is incomplete; M8/M10 remain deferred and M13 has not started. See [results](docs/results.md), [adaptive methodology](docs/adaptive-methodology.md), [cross-domain analysis](docs/evidence/m12-adaptive-2026-12-12/cross-domain-policy-analysis.md), and retained evidence.
M10's controlled evaluation framework, deterministic Condition C adapter, and reproducible report renderer are implemented, but no real A/B agent trials have been run. The pilot awaits a verified isolation boundary, host selection of the Codex model and explicit execution/billing authorization; repository-visible fixtures are not secure holdouts. The renderer validates retained report fingerprints and preserves unavailable telemetry, but it does not authenticate trial provenance. See [the M10 methodology](docs/evaluation-methodology.md), [reproduction instructions](docs/reproducibility.md#render-a-retained-evaluationreport), and [results status](docs/results.md#m10-controlled-agent-evaluation-status).

## Development

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root:

```sh
uv sync --locked --group dev
uv run marginal --version
uv run marginal serve --help
```

The version command reports the installed package version. Prepare workloads without running them, review and explicitly approve them on the host, then configure the MCP server; see the [approval workflow](docs/approval-workflow.md) and [local MCP and plugin installation](docs/plugin-installation.md).

To connect with the official Python MCP client and create a session for an approved workload:

```sh
uv run --locked --project . python examples/mcp_client.py --config /absolute/path/to/config.toml --workload sort-v1
```

The example initializes stdio, discovers Marginal's tools, and creates a session. It does not execute a candidate.

Run the real approved sort workload through session creation, four correct implementations, an incorrect control, recommendation, and database reload:

```sh
uv run python examples/local_session.py
```

This writes benchmark history to the host configured database path. The example contains no published or fabricated performance results; it prints measurements from the local run.

## Security and evidence

Candidate execution uses explicitly host-approved immutable snapshots and a bounded local worker. A subprocess is not a sandbox. Do not use this project to run arbitrary unreviewed or untrusted code. [Reported measurements](docs/results.md) include their methods, units, environment details and limitations; they are local demonstrations, not general performance claims.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for development guidance and the current milestone boundary. Contributions should describe verified behavior and must not present planned features as implemented.

Marginal exposes thirteen stdio tools. Read-only discovery tools list approved workloads, describe a pinned workload, and list registered candidates before an agent creates a benchmark session. `suggest_adaptive_experiment` persists next-step decisions for registered candidates; `suggest_adaptive_configuration` optionally proposes finite, host-approved Optuna configurations, which require the `adaptive` extra. See the [MCP API reference](docs/mcp-api.md) for contracts and side effects.

### M12 correction and open work

The earlier actual-policy study used a stale isolated host configuration. The current active MCP server, when launched with the existing host-approved configuration, reports all seven valid workload pins, including the six M11 domains. No approvals or host settings changed. The prior 36-session sort-only study is preserved but is not cross-domain evidence. The M12 proposal now offers default full coverage or explicitly capped subset exploration (remaining candidates are unknown), checks estimated cost for both exploration and repetition, retains an exhausted best arm as incumbent, rejects invalid constraint uncertainty, and uses a finite-family confidence adjustment with an explicit practical improvement threshold. Confidence claims assume normal independent observations and are not anytime-valid for arbitrary data. A restart/replay/budget-immutability integration test passes. EHVI, six-domain policy evaluation, interrupted/concurrent failure recovery and final CI/build checks remain incomplete. M11 raw paired data was recovered read-only and reanalysed; report details and corrected intervals are in [`docs/results.md`](docs/results.md) and `docs/evidence/m11-results-2026-12-12/`. Keep M12 open; M8/M10 remain deferred and M13 blocked.

### Fresh actual-MCP M12 result

The sort-only policy evaluation was rerun against the current actual MCP server with the original seven-pin host-approved config. It retained 36 sessions, 255 benchmark records, 36 confirmed holdouts and fresh readback of every session. At budget 5 adaptive matched exhaustive's 5 trials but cost +0.062 s (95% paired CI +0.001 to +0.169) and +0.122 s optimizer overhead. At budget 10 it spent 5 additional trials and +3.155 s (CI +2.811 to +3.438), with +0.354 s optimizer overhead. The frontier-recovery fraction was below exhaustive at both budgets; all holdouts selected and confirmed native. All three correct alternatives were slower on function latency in each search seed; the deliberate incorrect candidate failed correctness. The sort workload has no throughput metric or numeric CPU/RSS caps. A former “hypervolume regret” field is corrected to an in-sample signed comparison against the noisy exhaustive one-pass frontier and must not be read as true regret. Full results and limitations: [`docs/results.md`](docs/results.md) and the paired MCP evidence bundle. M12 remains incomplete, especially the six-workload policy evaluation, independent dataset variation, multiobjective acquisition justification, and failure/recovery checks.
