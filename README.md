# Marginal

Marginal is planned as a local-first MCP optimization engine for comparing approved software implementations against explicit quality and resource constraints. It is intended to measure candidate workloads, retain evidence, and help an agent assess trade-offs. The calling agent supplies candidates; Marginal is not intended to generate or patch application code.

## Status

This repository is at milestone M0. The current CLI scope is limited to `marginal --version`; there is no MCP server, benchmark execution, optimizer, persistence workflow, plugin, or benchmark result to use yet. The plan describes intended work, not completed capabilities. See [PLAN.md](PLAN.md) for milestones and gates.

The intended MVP is backend-only and local-first, with Python candidates and local stdio MCP transport. Container execution, additional language adapters, adaptive search, a hosted service, and a frontend are outside the initial scope. See [Security](docs/security.md) for execution limits and the threat model.

## Development

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root:

```sh
uv sync --locked --group dev
uv run marginal --version
```

The version command reports the installed package version. It does not start a server or execute candidates. Other CLI commands are not part of M0.

## Security and evidence

Candidate code execution is a future capability and must require explicit host approval. A subprocess is not a sandbox. Do not use this project to run unreviewed or untrusted code. No performance claims or benchmark figures are published here; measured results will need methodology, units, environment details, and reproducible instructions.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for development guidance and the current milestone boundary. Contributions should describe verified behavior and must not present planned features as implemented.
