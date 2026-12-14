# Marginal

Marginal is a local-first MCP optimization engine for comparing host-approved software implementations against explicit correctness, quality, and resource constraints. It measures candidates, retains evidence, and reports trade-offs. The calling agent supplies candidate code; Marginal does not generate or patch application code.

## Status

The Python package provides pinned host approval, a bounded worker, durable experiment budgets, typed measurements, statistical comparisons, feasibility checks, measured multi-objective Pareto analysis, deterministic recommendations, and local DuckDB persistence. CPU and peak RSS are sampled observations, not enforced caps. Optional Docker execution is host-selected and supported on Linux; a subprocess or container must not be treated as a complete security boundary. See [security](docs/security.md), the [CLI reference](docs/cli-reference.md), and [PLAN.md](PLAN.md).

### M12 experimentation policy

Marginal offers three distinct approaches:

- **Exhaustive evaluation** is the recommended default for a small finite candidate set when the full set is affordable. It measures every candidate and leaves a direct, inspectable comparison.
- **Budgeted subset evaluation** is appropriate when the owner explicitly limits the number of candidates to evaluate. Candidates outside the measured subset remain untested and indeterminate; they are not treated as inferior.
- **Adaptive repetition allocation** is an optional experiment for uncertain or expensive measurements after candidate exploration. It uses a declared scalar primary objective and proposes a next approved candidate or a persisted stop decision under fixed budgets. It does not establish that the proposed candidate is globally best.

Adaptive acquisition uses confidence-adjusted normal expected improvement per estimated execution cost, with estimated feasibility. The nominal finite-family adjustment assumes independent, approximately normal observations and is not anytime-valid for arbitrary dependent or non-normal data. Missing objective uncertainty requests another observation; missing constraint evidence is not assigned a fabricated probability. The measured Pareto analysis over all declared objectives remains the authoritative multi-objective result. Acquisition is scalar; EHVI and other joint-posterior methods are deferred until there are enough independent objective observations, calibrated uncertainty, and a demonstrated use case. M12 did not add BoTorch or Gaussian-process infrastructure.

The six-workload MCP study and 1,152-run synthetic matrix show no consistent experiment-count, execution-cost, or Pareto-quality advantage over simpler policies. In the synthetic matrix, adaptive had no interval-supported experiment or modeled-cost savings over exhaustive across 48 matched conditions; optimizer overhead was higher in all 48. In the actual MCP comparison, full-coverage adaptive used the same trial counts as fixed order and showed no consistent charged-cost savings. These outcomes do not establish synthetic improvements on real workloads. Policy-level uncertainty is limited by two policy seeds and one host-pinned data seed per workload. Adaptive remains optional, and no adaptive-superiority claim is made. See [measured results and limitations](docs/results.md), the [adaptive method](docs/adaptive-methodology.md), the [MCP API](docs/mcp-api.md), and the retained [M12 evidence](docs/evidence/m12-adaptive-2026-12-12/).

M12 was accepted on December 13, 2026. M13 remains in progress. The accepted C study and subsequent Rust study are recorded in [the C evidence](docs/evidence/m13-sorting-2026-12-13/README.md) and [the Rust raw-data audit](docs/evidence/m13-rust-sorting-2026-12-13/README.md). The Rust study retained 2,700 raw measurements across 17 experiments; all valid candidates passed correctness and holdout while both incorrect controls failed. Six signed-int64 holdout entries reuse optimization inputs, so only 24 holdout inputs per candidate are disjoint generalization evidence; all 30 remain correctness checks. Paired 95% intervals include zero for all Rust function-latency comparisons; process latency and sampled memory were higher than Python. Seed-specific four-objective frontiers differ, and the fresh-server audit verified a persisted Python/Rust-stable frontier with no selected candidate. The audit closed without rerunning benchmarks. A C++20 `qsort` adapter reuses the native ABI. The separate workload is prepared with G++ 13.3.0 pinned at `/usr/bin/x86_64-linux-gnu-g++-13`, compiler SHA-256 `ad9c7cecc1abde5f9da20189dad25b53bf0ff1c6abd7cfed5545455bbd7b1fc7`, and manifest SHA-256 `c72e28ffae69890dde38762793035df26c5245b570e42a2585b1c43f95f652c6`; **the exact C++ manifest is host-approved, but no C++ sorting candidate has run**; both owner attempts stopped before session creation on a runner objective-policy mismatch. The failed attempts are retained as regression evidence. The owner-run preflight and execution gate are in the [C++ packet](benchmarks/algorithms/m13_sorting/cpp-approval-packet.md). The study runner covers all seven approved references, two reversed-order seed groups, 30 cases per split, independent frontiers, raw export, and fresh-server readback. Its C++ implementation uses `qsort`, so it tests C++ adapter compatibility and does not establish `std::sort` performance. Draft [PR #33](https://github.com/Israelobuk/marginal-mcp/pull/33) carries this work. Native execution is not an operating-system sandbox. M8 and M10 remain deferred; do not begin M14 before owner review of complete M13 results.

M9's approved workload discovery and demonstrations are documented in [the M9 guide](examples/m9/README.md). M11's six approved workloads, corrected raw-data analysis, Pareto results, and limitations are in [measured results](docs/results.md) and the [M11 evidence](docs/evidence/m11-results-2026-12-12/).

## Development

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root:

```sh
uv sync --locked --group dev
uv run marginal --version
uv run marginal serve --help
```

Prepare workloads without running them, review and explicitly approve them on the host, then configure the MCP server. See the [approval workflow](docs/approval-workflow.md) and [plugin installation](docs/plugin-installation.md).

Run the MCP setup example:

```sh
uv run --locked --project . python examples/mcp_client.py --config /absolute/path/to/config.toml --workload sort-v1
```

The example discovers tools and creates a session; it does not execute a candidate. For a local approved-workload demonstration:

```sh
uv run python examples/local_session.py
```

This writes benchmark history to the configured host database. Results are generated by that local run.

## Security and evidence

Candidate execution uses host-approved immutable snapshots and a bounded worker. A subprocess is not a sandbox. Reported measurements include their methods, units, environment, and limitations; local or synthetic results are not general performance claims. See [results](docs/results.md), [contributing](CONTRIBUTING.md), and the [MCP API reference](docs/mcp-api.md).

Marginal exposes thirteen stdio tools. `suggest_adaptive_experiment` persists an inspectable next-step or stop decision; `suggest_adaptive_configuration` optionally proposes finite, host-approved Optuna configurations and requires the `adaptive` extra. All candidate execution goes through the benchmark approval and budget gates.

For the current native execution contract and its limits, see [execution adapters](docs/execution-adapters.md) and [native C protocol](docs/native-c-protocol.md). Python workloads remain backward compatible. The first C vertical slice reuses protocol v1 and the shared correctness, budget, persistence, and Pareto pipeline; it adds no Python compiler package or optimization dependency.
