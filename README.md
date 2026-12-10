# Marginal

Marginal is a local-first MCP optimization engine for comparing approved software implementations against explicit quality and resource constraints. It measures candidate workloads, retains evidence, and helps an agent assess trade-offs. The calling agent supplies candidates; Marginal does not generate or patch application code.

## Status

The Python package includes domain contracts, session lifecycle checks, host approval of pinned artifacts, compatibility fingerprints, a durable experiment budget ledger, a controlled repeated Python worker, typed measurement aggregation, seeded confidence intervals, conservative constraint classification, exact finite-set Pareto analysis, deterministic recommendation policies, and local DuckDB persistence with restart recovery. Benchmark measurements retain units and measurement scopes; incorrect candidates are excluded from metric evidence. The CLI supports `marginal --version` and a local stdio MCP server with eight optimization tools. See [PLAN.md](PLAN.md) for milestone status and [measured results](docs/results.md).

The intended MVP is backend-only and local-first, with Python candidates and local stdio MCP transport. Container execution, additional language adapters, adaptive search, a hosted service, and a frontend are outside the initial scope. See [Security](docs/security.md) for execution limits and the threat model.

## Development

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root:

```sh
uv sync --locked --group dev
uv run marginal --version
uv run marginal serve --help
```

The version command reports the installed package version. Configure host-owned approvals before starting the server; see [local MCP and plugin installation](docs/plugin-installation.md).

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

Marginal exposes nine stdio tools, including `suggest_adaptive_configuration` for finite, host-approved Optuna proposals. Install the optional adaptive dependency with `pip install 'marginal-mcp[adaptive]'`. See the [MCP API reference](docs/mcp-api.md) for contracts and side effects.
