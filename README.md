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

M12 was accepted on December 13, 2026. M13 is complete and merged to `main` as `08ad74e005845f671387bff169490198397ee158`; its C, Rust, and C++ studies and limitations remain retained under [`docs/evidence/`](docs/evidence/). The owner-approved C++ session `fad5a4d9-fa65-4250-b789-cbafe0afc97c` retained 20 experiments and 3,240 raw measurements; the two incorrect-control experiments failed exact correctness, and all six valid implementations passed their holdouts. Six holdout case IDs repeat three signed-int64 boundary inputs from optimization, leaving 24 distinct holdout inputs for generalization while all 30 remain correctness checks. The two optimization seeds use the same pinned cases and are analyzed separately. Their independently reconstructed four-objective frontiers are Python, NumPy, C, Rust stable, Rust unstable for seed 20261213; and Python, NumPy, C, C++, Rust stable for seed 20261214. The persisted optimizer chose the 20261213 compatibility group, has no selected winner, and reports `validation_status: pending` because that field is selected-candidate scoped even though every valid candidate has confirmed holdout results. The second optimizer snapshot also reused first-cohort experiment IDs; the runner now records the trigger seed separately from the evidence seed. C++ calls C `qsort` via the shared ABI, so this establishes C++ adapter compatibility, not idiomatic `std::sort` performance. Paired case-block intervals are exploratory, and no statistically supported C++ function-latency advantage over Python was found. Function latency includes ABI parsing, allocation, sorting, and serialization. See the [independent raw audit](docs/evidence/m13-cpp-sorting-2026-12-14/independent-analysis.md), the [compiler/platform inventory](docs/compiler-platform-inventory.md), and the [protocol boundary/error matrix](docs/protocol-boundary-matrix.md). C, C++, and Rust native adapters are Linux-only; WSL studies ran as Linux inside Ubuntu, and Windows-native execution of these approved workloads has not been demonstrated. Native execution is not an operating-system sandbox. M8 and M10 remain deferred.

M14 is at the execution-readiness gate on branch `milestone/m14-codex-pilot`. The owner reports Ubuntu WSL2, Codex CLI 0.177.4, existing ChatGPT subscription authentication, an approved M11 transaction workload, and a successful integrated `codex-linux-bubblewrap-seccomp` deny-read canary covering 18 protected paths. The imported, complete Ubuntu head is `c9e00656799ca72195e02d7e9d5e2f9953b3eea2`; its cross-platform isolation and strict-typing corrections are preserved. Local managed-Windows checks on the imported head plus orchestration changes passed 418 tests (8 skipped), Ruff lint/format, and strict mypy (66 source files); package build and installed-wheel smoke remain unverified because network access and build tools were unavailable. This does not reverify Ubuntu isolation. The new `marginal-m14-pilot` no-model preflight checks the exact reviewed TOML, host-pinned M11 manifest and candidates, live stdio MCP tool schemas, clean evidence state, subscription login, protected-path denial in both arms, and A/B tool isolation. `validate` is withheld from the treatment agent so it cannot query holdout results; a trusted post-trial step uses the host-approved MCP validation path after the agent exits. No agent trial, model call, or workload benchmark has run. Additional expenditure remains capped at $0.00 CAD. The policy's `provider_enforced_zero_spend_verified` remains false; the runner fails closed because included-allowance exhaustion and absence of paid fallback are not established. The current Windows run could not reach Ubuntu or GitHub. See [M14 execution readiness](docs/m14-execution-readiness.md). M8 and M10 remain deferred.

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
