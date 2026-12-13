# Marginal

Marginal is a local-first MCP optimization engine for comparing approved software implementations against explicit quality and resource constraints. A shared benchmark engine supports algorithms, database queries, model inference, RAG pipelines, and other workloads whose inputs and outputs can be evaluated. It measures candidate workloads, retains evidence, and helps an agent assess trade-offs. The calling agent supplies candidates; Marginal does not generate or patch application code.

## Status

The Python package includes domain contracts, non-executing workload preparation, read-only discovery of host-approved workloads, host approval of pinned artifacts, a durable experiment budget ledger, a bounded Python worker, quality evaluators, typed measurement aggregation, confidence intervals, conservative constraint classification, Pareto analysis, deterministic recommendation policies, and local DuckDB persistence. Generic throughput can be persisted and used in comparisons and optimization objectives when a workload declares per-case work units. Benchmark measurements retain units and measurement scopes; incorrect candidates are excluded from metric evidence. CPU and peak RSS samples describe observed consumption and do not constitute enforced caps. The CLI supports setup, preparation, approval, diagnostics, approved workload inspection, and a local stdio MCP server. See the [CLI reference](docs/cli-reference.md), [workload authoring guide](docs/workload-authoring.md), [evaluator guide](docs/custom-evaluators.md), and [PLAN.md](PLAN.md) for project status.

The project is backend-only and local-first, with Python candidates and local stdio MCP transport. Optional restricted Docker execution is host-selected and currently supported on Linux; it does not make arbitrary untrusted code safe. See [Security](docs/security.md) for execution limits and the threat model.

M9 adds approved workload discovery, non-executing project preparation, explicit host approval, and reusable evaluation across algorithm, classification, and database workloads. M9 is complete; see [the M9 demonstrations](examples/m9/README.md) and [measured results](docs/results.md#m9-general-purpose-workloads).

M11's six explicitly approved workloads ran through the refreshed Marginal MCP server. Actual Pareto results include one selected SQLite implementation and unresolved trade-offs for the other workloads; independent holdout results and input-size analysis are recorded. A deliberate incorrect sort and trapezoid candidate failed correctness and remain in the evidence. The complete local checks and M11-specific Linux/Windows CI passed. A post-review audit withdrew five latency percentage intervals whose upper bounds exceeded the 100% reduction limit; the retained MCP bundle lacks raw paired samples needed to re-estimate them. See the [M11 review packet](docs/m11-approval-review.md), [measured results](docs/results.md#m11-cross-domain-benchmark-status), and [retained MCP evidence](docs/evidence/m11-results-2026-12-12/).

M12 is in progress. The adaptive MCP path persists explainable next-experiment proposals and rechecks experiment-count, charged-runtime, wall-clock, and repetition limits at the approved benchmark boundary. It uses a finite-arm normal expected-improvement-per-cost heuristic. A deterministic actual-MCP comparison ran six policies at two budgets and three search seeds on the sole workload exposed as approved by the live server (`sort-v1`); it retained 255 benchmark records and 36 confirmed holdouts. The baseline was selected in every session. Adaptive showed no supported runtime saving at budget 5 and used five extra experiments at budget 10. The live server did not expose the six M11 workload approvals, so this is not a cross-domain M11 run. The workload has no throughput metric or numeric CPU/RSS caps; its input seed is fixed. Full evidence and limitations are in [`docs/evidence/m12-adaptive-2026-12-12/`](docs/evidence/m12-adaptive-2026-12-12/). Linux and Windows checks passed in [GitHub Actions run #105](https://github.com/Israelobuk/marginal-mcp/actions/runs/49061253746). Minimum-confidence stopping and restart/replay checks remain open. See the [adaptive methodology and limitations](docs/adaptive-methodology.md).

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
