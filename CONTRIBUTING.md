# Contributing

Read [PLAN.md](PLAN.md) for the architecture, current milestone gates and verification requirements.

## Development setup

Use Python 3.12 and uv. From the repository root:

```sh
uv sync --locked --group dev
uv run marginal --version
```

Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src/marginal`, and `uv run pytest` before submitting changes.

## Contribution guidance

- Work in milestone order and keep changes within the active milestone's scope.
- Prefer small, reviewable changes and add tests alongside behavior when implementation milestones introduce it.
- Do not execute unreviewed candidate code. Future candidate execution requires explicit host approval and bounded, platform-aware controls described in [the security model](docs/security.md).
- Never publish fabricated or static benchmark results. Report measured results with units, methodology, environment, and reproducible commands; label illustrative examples clearly.
- Keep the README, security documentation, and plan accurate as capabilities change. Mark planned, implemented, and verified behavior distinctly.
- Do not add a web service, frontend, external LLM, agent framework, or infrastructure outside the plan without an explicit scope decision.

Before proposing a milestone as complete, meet its gate in `PLAN.md` and include the commands run, results, limitations, and any skipped checks in the change summary. Do not claim an entire milestone is complete based on documentation alone.
