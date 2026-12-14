# Marginal — Master Development Plan

**Version:** 1.1  
**Status:** M12 was accepted on December 13, 2026. M13 is complete and merged to `main` as `08ad74e005845f671387bff169490198397ee158`. M14 Linux execution-readiness work is in progress on `milestone/m14-codex-pilot`; no M14 agent trial or model call has run. M8 and M10 remain deferred under separate evidence gates.
**Deliverable:** Backend-only, local-first, open-source MCP optimization engine packaged as an explicitly invocable AI plugin  
**Audience:** Maintainer and coding agents implementing the repository

This is the single implementation specification for Marginal. It consolidates the approved architecture and Phase 1–2 drafts. Where the earlier documents were ambiguous, this plan defines a proposed implementation contract; these refinements are not claims of completed work. Do not create empty modules simply to match the eventual tree.

## 1. Product definition

Marginal enables AI agents to evaluate competing software implementations empirically, optimize multiple objectives under explicit resource and quality constraints, and decide whether further experimentation is worth its cost. The calling agent generates candidates; Marginal executes approved candidates, measures them, checks correctness, analyzes uncertainty, constructs an efficient frontier, and returns evidence-backed recommendations. It does not generate or patch application code automatically.

**Example:** an agent produces four fraud-scoring pipelines. Marginal evaluates average precision, end-to-end tail latency, memory and cost; excludes unreliable or infeasible options; returns the non-dominated set; and, if priorities are supplied, recommends a candidate for independent validation. The same engine works for algorithms, data processing, model inference and other approved workloads. Finance is a flagship application and mathematical inspiration, not a product restriction.

### Scope and non-goals

- MVP: Python candidates; approved local scripts and workloads; process latency and worker-level latency; CPU/peak memory with supported platform instrumentation; correctness and task quality; repeated benchmarks; statistics; constraints; Pareto frontier; deterministic recommendation and simple next-experiment policy; durable history; MCP over stdio; installable plugin with an explicit invocation skill; reproducible fraud benchmark.
- V2: restricted container backend, additional language adapters, configurable search spaces, cost-aware Bayesian optimization and adaptive sampling.
- V3: cross-workload performance prediction and neural surrogate models only if data and measured benefit justify them.
- No frontend, hosted backend, mandatory external LLM, agent framework, proprietary financial data, live trading or unrestricted command execution. Do not add FastAPI, Redis, Kubernetes, LangChain, React or PyTorch to the MVP.
- Novelty and commercial demand have not been verified. Existing tools cover parts of this workflow; demonstrate value through measured integration and optimization results, not claims of being first.

## 2. Confirmed architecture and technology stack

| Decision | Selection |
|---|---|
| Architecture | Local-first modular monolith |
| Runtime | Python 3.12 initially; declare tested versions |
| Agent interface | FastMCP from the official Python `mcp` SDK; stdio |
| Invocation and distribution | Agent plugin manifest, local MCP configuration and `SKILL.md`; explicit user invocation |
| Contracts | Pydantic v2, typed protocols, explicit units |
| Package and environment | uv, committed lockfile |
| Numeric/statistical tools | NumPy, SciPy |
| Persistence | DuckDB, one owning process and serialized writes |
| Execution | `subprocess`, trusted Python adapter; restricted Docker backend V2 |
| Profiling | `perf_counter_ns`, psutil, platform-specific resource measurements |
| Optimization | Custom exact finite-set Pareto engine; Optuna V2 |
| ML | scikit-learn for benchmark and later surrogates; PyTorch optional V3 |
| Quality gates | pytest, pytest-cov, Ruff, mypy |
| Network/API | Local stdio only initially; no web server |

```mermaid
flowchart TD
    U[User explicitly invokes Marginal] --> P[Installed Marginal plugin / skill]
    P --> A[Agent / MCP client]
    A --> B[FastMCP transport]
    B --> C[Session and experiment orchestrator]
    C --> D[Approval and budget policies]
    C --> E[Benchmark engine]
    E --> F[Execution adapters and runner]
    F --> G[Approved candidate worker]
    E --> H[Profiler and evaluator]
    C --> I[Statistical engine]
    C --> J[Constraint and Pareto optimizer]
    J --> K[Recommendation / next experiment]
    C <--> L[(DuckDB repository)]
    K --> B
    L --> M[Adaptive learning V2]
    M --> C
```

Dependency rule: domain models and pure mathematical functions do not depend on MCP or storage; adapters do not import the orchestrator; storage does not invoke candidate code; the orchestrator composes these subsystems; `server.py` is the transport adapter and composition root. Worker code is separate from the host control plane. V2 learning consumes records and proposes evaluations through the same budget and execution interfaces.

## 3. Repository layout — files to implement

MVP target tree below. `uv.lock` is generated by uv, never handwritten. `__init__.py` files mark packages and expose only intentional public symbols. Start with a thin vertical slice; add files when their corresponding phase is implemented.

```text
marginal/
├── PLAN.md
├── README.md
├── LICENSE
├── CONTRIBUTING.md
├── pyproject.toml
├── uv.lock
├── .python-version
├── .gitignore
├── .github/workflows/ci.yml
├── plugin.json
├── mcp.json
├── skills/
│   └── marginal/
│       ├── SKILL.md
│       └── references/
│           └── workflow.md
├── configs/
│   └── example.toml
├── src/marginal/
│   ├── __init__.py
│   ├── __main__.py
│   ├── server.py
│   ├── config.py
│   ├── schemas.py
│   ├── errors.py
│   ├── core/
│   │   ├── __init__.py
│   │   ├── orchestrator.py
│   │   ├── session.py
│   │   ├── approval.py
│   │   ├── budget.py
│   │   └── fingerprints.py
│   ├── benchmark/
│   │   ├── __init__.py
│   │   ├── adapter.py
│   │   ├── python_adapter.py
│   │   ├── protocol.py
│   │   ├── worker.py
│   │   ├── runner.py
│   │   ├── profiler.py
│   │   ├── workload.py
│   │   ├── evaluator.py
│   │   └── engine.py
│   ├── statistics/
│   │   ├── __init__.py
│   │   ├── distributions.py
│   │   ├── confidence.py
│   │   └── comparison.py
│   ├── optimization/
│   │   ├── __init__.py
│   │   ├── constraints.py
│   │   ├── pareto.py
│   │   ├── marginal.py
│   │   ├── recommendation.py
│   │   └── search.py
│   └── storage/
│       ├── __init__.py
│       ├── database.py
│       ├── repository.py
│       └── migrations/
│           └── 001_initial.sql
├── benchmarks/
│   ├── algorithms/
│   │   ├── manifest.json
│   │   ├── generate_inputs.py
│   │   ├── reference.py
│   │   ├── native.py
│   │   ├── alternative.py
│   │   ├── numpy_candidate.py
│   │   └── incorrect.py
│   ├── inference/
│   │   ├── manifest.json
│   │   ├── generate_inputs.py
│   │   └── candidates.py
│   └── fintech/fraud_detection/
│       ├── manifest.json
│       ├── generate_data.py
│       ├── split_data.py
│       ├── features.py
│       ├── train.py
│       ├── candidates.py
│       ├── evaluate.py
│       └── README.md
├── examples/
│   ├── local_session.py
│   ├── mcp_client.py
│   └── mcp_config.json
├── tests/
│   ├── conftest.py
│   ├── fixtures/
│   │   ├── correct.py
│   │   ├── incorrect.py
│   │   ├── timeout.py
│   │   ├── crash.py
│   │   ├── malformed.py
│   │   ├── oversized.py
│   │   └── child_process.py
│   ├── unit/
│   │   ├── test_schemas.py
│   │   ├── test_approval.py
│   │   ├── test_budget.py
│   │   ├── test_fingerprints.py
│   │   ├── test_protocol.py
│   │   ├── test_evaluator.py
│   │   ├── test_profiler.py
│   │   ├── test_statistics.py
│   │   ├── test_constraints.py
│   │   ├── test_pareto.py
│   │   ├── test_marginal.py
│   │   └── test_recommendation.py
│   ├── integration/
│   │   ├── test_runner.py
│   │   ├── test_repository.py
│   │   ├── test_orchestrator.py
│   │   ├── test_mcp.py
│   │   └── test_plugin_package.py
│   └── e2e/
│       ├── test_algorithm_session.py
│       └── test_fraud_session.py
└── docs/
    ├── architecture.md
    ├── mcp-tools.md
    ├── plugin-installation.md
    ├── workload-protocol.md
    ├── security.md
    ├── benchmarking.md
    └── results.md
```

### 3.1 Root files

| File | Responsibility |
|---|---|
| `PLAN.md` | This specification; update decisions when implementation changes. |
| `README.md` | Installation, MCP configuration, working examples, scope and limits. |
| `LICENSE` | Select an approved open-source license before distribution; MIT is a proposed default. |
| `CONTRIBUTING.md` | Developer setup, tests, benchmark protocol and contribution rules. |
| `pyproject.toml` | Package metadata, dependencies, CLI entry point, Ruff/mypy/pytest settings. |
| `uv.lock`, `.python-version` | Reproducible dependencies and development interpreter. |
| `.gitignore` | Exclude DB files, virtualenvs, datasets, generated outputs, secrets and caches. |
| `.github/workflows/ci.yml` | Linux/Windows correctness CI; avoid absolute performance assertions on shared CI. |
| `plugin.json`, `mcp.json` | Portable plugin identity, skill discovery and local stdio MCP launch configuration. Use current supported schemas; keep client-specific configuration separate. |
| `skills/marginal/SKILL.md`, `references/workflow.md` | User-invoked workflow and optional detailed tool-call examples, installed with the plugin. |
| `configs/example.toml` | Illustrate host-owned workspace, approval, timeout, output and database configuration. |

### 3.2 Core and transport files

| File | Required implementation |
|---|---|
| `server.py` | Register eight MCP tools; validate and map requests; inject orchestrator; structured errors; logs to stderr. |
| `__main__.py` | Launch local stdio server using config; clean shutdown. |
| `config.py` | Validated configuration, host-owned approval paths, limits, database path, no secrets in responses. |
| `schemas.py` | Pydantic domain contracts, state enums, metrics, explicit units and finite values. |
| `errors.py` | Domain exceptions and stable error codes shared across layers. |
| `core/session.py` | Enforce lifecycle, baseline registration and references; prevent cross-session mutations. |
| `core/approval.py` | Resolve trusted manifests and candidate artifacts; verify hashes; enforce user approval. |
| `core/budget.py` | Atomic reservation, trial accounting, monotonic deadlines and cancellation checks. |
| `core/fingerprints.py` | Canonical hashes for candidate, manifest, data, config, dependencies and environment. |
| `core/orchestrator.py` | Compose approved execution, persistence, statistics and optimization; coordinate recovery and budget. |

### 3.3 Benchmarking files

| File | Required implementation |
|---|---|
| `benchmark/adapter.py` | Typed language adapter protocol: prepare, launch, invoke, close; normalized execution results. |
| `benchmark/python_adapter.py` | Resolve approved Python entry point, environment and worker command; never accept arbitrary shell commands. |
| `benchmark/protocol.py` | Versioned JSON-lines messages, request IDs, frame size limits, strict parsing. |
| `benchmark/worker.py` | Trusted child worker; import candidate, setup, invoke, measure function latency, emit structured result, teardown. |
| `benchmark/runner.py` | Process lifecycle, timeouts, bounded I/O, controlled environment, process-tree cleanup, cancellation. |
| `benchmark/profiler.py` | Host and worker timing, CPU time, sampled peak RSS and instrumentation metadata. |
| `benchmark/workload.py` | Approved manifest resolution, data input order, reference outputs, metric registry, splits and warm-up policy. |
| `benchmark/evaluator.py` | Strict JSON structural equality; numeric tolerance; workload-specific trusted quality scoring. |
| `benchmark/engine.py` | Repeated paired runs, fairness, correctness gating, raw records and aggregate handoff. |

### 3.4 Statistics, optimization and storage files

| File | Required implementation |
|---|---|
| `statistics/distributions.py` | Median, P95/P99, mean, dispersion, error rate, sample-count diagnostics. |
| `statistics/confidence.py` | Seeded bootstrap intervals, paired/block-aware resampling where appropriate, precision warnings. |
| `statistics/comparison.py` | Effect sizes and intervals of candidate minus baseline; practical improvement thresholds. |
| `optimization/constraints.py` | Feasible/infeasible/indeterminate classification using required metrics, units and uncertainty policy. |
| `optimization/pareto.py` | Exact O(n²m) finite-set dominance with mixed min/max objectives; deterministic tie handling. |
| `optimization/marginal.py` | Incremental quality/resource trade-offs, undefined zero-cost handling, explicit units. |
| `optimization/recommendation.py` | Evidence-backed frontier, explicit selection policy, trade-offs, missing evidence and validation status. |
| `optimization/search.py` | MVP deterministic untested-candidate/uncertain-candidate scheduling, budget-aware; no invented predictions. |
| `storage/database.py` | Single-owner DuckDB connection, transactions, migration tracking, serialized writes and close. |
| `storage/repository.py` | Typed persistence/query methods, referential integrity and compatibility checks. |
| `storage/migrations/001_initial.sql` | Versioned DDL for all required tables and indexes/constraints where supported. |

### 3.5 Benchmark, test, example and documentation files

| Files | Purpose |
|---|---|
| `benchmarks/algorithms/{manifest.json,generate_inputs.py,reference.py}` | Seeded datasets, approved workload and independent correctness oracle. |
| `benchmarks/algorithms/{native.py,alternative.py,numpy_candidate.py,incorrect.py}` | Three correct competing implementations plus deliberately wrong control. |
| `benchmarks/inference/{manifest.json,generate_inputs.py,candidates.py}` | Seeded small inference workload; batch/configuration variations with output-quality reference. |
| `benchmarks/fintech/fraud_detection/{manifest.json,generate_data.py,split_data.py}` | Reproducible synthetic temporal transactions, independent chronological splits and manifest. |
| `benchmarks/fintech/fraud_detection/{features.py,train.py,candidates.py,evaluate.py,README.md}` | Leakage-safe features, candidate model training, serving adapters, held-out quality evaluation and reproduction instructions. |
| `examples/local_session.py` | Full optimization cycle using core API without MCP. |
| `examples/mcp_client.py` | Real stdio MCP client integration, not direct function calls. |
| `examples/mcp_config.json` | Local client launch configuration template, no machine-specific paths or secrets. |
| `tests/conftest.py` | Temporary database/workspace, seeded fixtures and fake clocks. |
| `tests/fixtures/*.py` | Controlled correct, incorrect, hanging, crashing, malformed, oversized and child-process programs. |
| `tests/unit/*.py` | Contract, policy, protocol, profiling, mathematical and deterministic recommendation tests named by subsystem. |
| `tests/integration/*.py` | Actual process, database, orchestration and MCP transport tests. |
| `tests/e2e/*.py` | Real candidate-to-recommendation workflows with persistence and failure cases. |
| `tests/integration/test_plugin_package.py` | Validate manifests, skill metadata, launch configuration and real MCP discovery from the packaged entry point. |
| `docs/plugin-installation.md` | Tested installation, explicit invocation by supported client, workspace approval, troubleshooting and distribution limits. |
| `docs/architecture.md` | Logical architecture, dependency boundaries, decision history. |
| `docs/mcp-tools.md`, `docs/workload-protocol.md` | Public API schemas, errors, examples and adapter specification. |
| `docs/security.md`, `docs/benchmarking.md`, `docs/results.md` | Threat model, measurement methodology and real reproducible results only. |

### 3.6 Deferred files (not MVP requirements)

```text
src/marginal/benchmark/container_runner.py
src/marginal/benchmark/typescript_adapter.py
src/marginal/benchmark/rust_adapter.py
src/marginal/learning/__init__.py
src/marginal/learning/search_space.py
src/marginal/learning/features.py
src/marginal/learning/surrogate.py
src/marginal/learning/acquisition.py
src/marginal/learning/sampler.py
src/marginal/learning/evaluation.py
infra/Dockerfile.worker
tests/integration/test_container_runner.py
tests/unit/test_learning.py
benchmarks/adaptive/compare_search.py
```

Container runner: resource-limited isolated worker; adapters: approved language commands; search space: typed parameter domains; features: candidate/workload/environment descriptors; surrogate: predictive distribution; acquisition: expected constrained improvement per estimated evaluation cost; sampler: Optuna integration and fallback; evaluation: budget-matched baseline comparisons. Dockerfile and container tests enforce isolation properties. Add further adapters only in response to concrete requirements. Neural model modules are not specified until evidence warrants V3.

## 4. Project setup and commands

From an empty repository (do not reinitialize an existing repository):

```bash
mkdir marginal
cd marginal
git init
uv init --package --python 3.12
uv add 'mcp[cli]' pydantic numpy scipy duckdb psutil
uv add --optional benchmarks scikit-learn
uv add --dev pytest pytest-cov ruff mypy
uv sync --locked --extra benchmarks
```

Define `[project.scripts] marginal = "marginal.__main__:main"` in `pyproject.toml`. Ensure SQL migrations are included in built package data and test installation of the wheel. Pin reproducible benchmark dependencies through the lockfile; do not install unrelated packages.

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src/marginal
uv run pytest -q
uv run pytest --cov=marginal --cov-report=term-missing
uv run --extra benchmarks pytest tests/e2e -q
uv build
uv run marginal --config configs/example.toml
```

These are target commands, not commands already executed. CI should use `uv sync --locked`, then run lint, formatting, typing and tests. Optional benchmark dependencies must be installed for benchmark tests. `marginal` communicates on stdout using MCP; diagnostics go to stderr. Host-owned config, not candidate input, defines the approval policy.

## 5. Domain model and validation

Preserve the existing twelve draft Pydantic contracts where practical, but revise missing fields before treating the schema as stable. Models forbid unknown fields; metric values and thresholds must be finite; durations and sample counts positive; IDs UUID; timestamps timezone-aware UTC; directions and units explicit. Configuration values must be JSON-serializable and finite. All references are scoped to the correct session.

| Contract | Required fields / invariants |
|---|---|
| Objective | metric, direction (`minimize`/`maximize`), unit; unique metric per session. |
| Constraint | metric, unit, operator (`<=`/`>=`), bound; compatible units, consistent bounds. |
| ExperimentBudget | max_trials, max_runtime_seconds; optional explicitly defined monetary cap later. |
| Workload | id, manifest_ref, content_hash, warmups, repetitions, dataset/split/evaluation and measurement specs through manifest. |
| OptimizationSession | id, name, workload_id, objectives, constraints, budget, status, optional baseline ID and selection policy. |
| Candidate | id, session_id, implementation_ref, language, configuration, content_hash; immutable after registration. |
| EnvironmentFingerprint | os, hardware, runtime, dependency_hash plus relevant thread limits, measurement scope and instrumentation version. |
| Experiment | id, candidate_id, workload_id, environment, seed, phase/split, status, timestamps, attempt metadata. |
| Measurement | experiment_id, metric, finite value, unit, sample_index; add input/pair identity and measurement scope. |
| AggregateMetric | metric, unit, estimate, sample_count, optional interval and confidence level, method and warnings. |
| BenchmarkResult | experiment_id, correctness (`passed`/`failed`/`unknown`), metrics, warnings, execution status through Experiment. |
| Recommendation | session_id, frontier, optional selected_candidate_id in frontier, evidence_experiment_ids, rationale, warnings, validation status. |

Additional typed records should be introduced as needed: `WorkloadManifest`, `MetricDefinition`, `ExecutionResult`, `BudgetState`, `ComparisonResult`, `ConstraintResult`, `SelectionPolicy`, and transport request/response objects. Never leak raw stack traces, local secrets or unbounded candidate output. Domain objects represent evidence; approval, path safety and cross-record validation belong to policy/storage services, not Pydantic alone.

### State transitions and budgets

Session: `created -> running -> completed | failed | cancelled`; `created -> cancelled` allowed. Completed sessions can be read; a new independent validation must occur before sealing, or use an explicitly linked new session. Experiment: `pending -> running -> completed | failed | timeout | cancelled`; rejected correctness is a completed execution with failed correctness. Terminal records are immutable except controlled metadata reconciliation. On restart, reconcile interrupted runs as failed/cancelled, never silently mark passed.

A trial is one accepted benchmark/validation experiment, not one sample. Warm-ups, setup, repetitions and teardown consume its wall-clock allowance. Reserve the trial and allowable time before execution in a transaction. Count failed attempts, avoid double-counting retries, and release only unused reservations. MVP `max_runtime_seconds` means cumulative charged experiment wall time (including setup/teardown, not idle chat time). Keep execution serial in MVP so budget and timing interference are tractable. Use monotonic deadlines within a process, persist elapsed charge for recovery, and conservatively account for interrupted runs. No new trial if remaining budget cannot support it. Explicitly report budget exhaustion.

## 6. Execution and workload contracts

A host-approved manifest identifies candidate artifacts, permitted configurations, input source and checksum, reference/evaluator, dataset split, warm-ups/repetitions, metrics and measurement boundaries. The agent may submit approved IDs and allowed parameters, not a shell command, arbitrary path, evaluator code or approval mutation. The host controls approval. In MVP, an agent-created file must be explicitly approved outside MCP before it can be executed; this is a deliberate usability/security trade-off.

Illustrative manifest shape (validate via Pydantic before use):

```json
{
  "protocol_version": 1,
  "workload_id": "sort-v1",
  "dataset_ref": "seeded-inputs-v1",
  "dataset_hash": "<sha256>",
  "evaluator_ref": "exact-json-v1",
  "approved_candidates": ["native", "alternative", "numpy"],
  "metrics": ["function_latency_ms", "process_latency_ms", "peak_rss_bytes"],
  "warmups": 5,
  "repetitions": 30,
  "seed": 42
}
```

### Adapter protocol

Python implementation candidates expose a trusted adapter entry point, e.g. `setup(config) -> state`, `execute(state, input) -> output`, and `teardown(state) -> None`. The evaluator is independent and trusted. The adapter launches a worker without `shell=True`; the worker may load a registered Python implementation only. A versioned JSON-lines request/response protocol should use request IDs and strict message size limits, with startup handshake and explicit `setup`, `run`, `teardown` commands. Logs must not corrupt stdout frames. Example measured invocation:

```json
{"version":1,"id":"r1","op":"run","input":[8,3,1,9,2,5]}
```

```json
{"version":1,"id":"r1","status":"ok","output":[1,2,3,5,8,9],"function_latency_ns":8400}
```

Numbers are illustrative. Host verifies request ID, structure, output size and metric validity; worker-level timing is not independently trustworthy for malicious candidates. Keep trusted code scope explicit.

### Measurement boundaries and fairness

1. Recheck approval and hashes; reserve budget; fingerprint environment.
2. Start candidate worker; capture startup and setup independently.
3. Execute warm-ups in the same worker for warm latency. Check correctness even on warm-ups; exclude their timings from measured distributions.
4. Execute seeded repeated inputs; balance/interleave candidate order at block level where feasible. Use identical input IDs/order per comparison and comparable host conditions. Record every failure. Cold-start experiments use a separate declared scope and new processes.
5. Measure worker function duration and host end-to-end duration separately; measure CPU and peak RSS with instrumentation scope and support flags. Record throughput only for a defined workload/batch and wall-clock interval. Never sum per-feature latency estimates to invent pipeline latency.
6. Evaluate output using approved independent oracle/quality evaluator. Invalid results are ineligible regardless of speed. Teardown and terminate descendants on every exit path; persist raw records, aggregates and warnings.

Worker timings exclude transport unless the metric says otherwise; end-to-end timing includes the agreed transport/preprocessing/postprocessing scope. A fraud request includes feature extraction and inference. RSS is bytes; sampled peak is a lower-bound approximation, not exact peak. Record whether children and shared memory are counted; CPU time is seconds, CPU utilization optional and normalized explicitly. Unavailable metrics are unavailable, not zero. Cost requires user-provided rates or actual metered charges and a documented scope; otherwise return resources only.

### Execution security gate

The existing trusted runner is not a sandbox. Do not run unknown or unreviewed programs. Use explicit host approval and immutable reviewed snapshots; validate path containment, symlinks and resolved content hashes; reject changed dependencies/artifacts or require reapproval. Avoid inherited secrets and sensitive working directories; use allowlisted environment variables and temporary directories. Bound stdout/stderr, input frames, output frames, deadlines and resource usage; terminate process groups on POSIX and use appropriate process-tree management on Windows, with explicit unsupported-platform errors if enforcement cannot be guaranteed. Never claim network or filesystem isolation from subprocess alone. Do not expose unsafe tool paths even in demo mode. V2 container backend requires least privilege, no network by default, minimal read-only mounts, CPU/memory/pid limits, no Docker socket or sensitive secrets; containers are not a complete sandbox.

## 7. Statistical engine requirements

- Aggregate raw successful samples by candidate, metric, workload/split, measurement scope and compatible environment. Include total attempts and failures separately; do not hide missing or failed runs.
- Record sample counts, quantile definition, median, dispersion, empirical tail percentiles and confidence intervals when defensible. Thirty repetitions is a smoke/default setting, not sufficient for a reliable P99. Require a declared minimum sample/precision policy (e.g., 1,000 independent latency observations as an initial floor, not a guarantee) and mark unreliable tails indeterminate. Use block-aware analysis for correlated observations. Report precision limitations even at high sample counts.
- Use seeded paired bootstrap on matched input/block IDs for differences when pairing is valid; otherwise use an appropriate unpaired or block procedure. State effect direction, units, confidence level and practical significance. For small/degenerate samples, give explicit insufficient-evidence warnings. Do not confuse overlap of separate confidence intervals with a valid difference test.
- Track noise, repeated selection and multiplicity. MVP reports exploratory intervals and uses fresh independent validation before declaring the selected candidate confirmed. V2 adaptive sampling requires sequentially valid methods or appropriately separated final evaluation.
- Deterministic fixtures test quantile semantics, intervals, constant data, missing values and paired differences. Real hardware timings are demonstrations, not brittle CI assertions.

## 8. Optimization and recommendation algorithms

### Constraints

Check correctness and benchmark compatibility first. For an upper bound `x <= b`, a conservative uncertainty policy marks feasible if the upper interval bound is <= b; infeasible if the lower bound is > b; otherwise indeterminate. Reverse for lower bounds. If the metric lacks required uncertainty or sample precision, mark indeterminate rather than pass. Exact deterministic metrics may use exact values when declared. The policy must be explicit and applied consistently. Only candidates passing all hard constraints and correctness enter the feasible frontier. Return infeasible and indeterminate separately.

### Pareto frontier

Normalize directions by sign only (not by silently combining units). A dominates B iff A is no worse on every objective and strictly better on at least one. Compare point estimates for the MVP frontier; label it as an estimated frontier, carry uncertainty, and do not claim statistically proven dominance. If objective evidence is missing or incomparable, exclude with reasons. Preserve equal non-dominated candidates; deterministic ID ordering for output. Exact O(n²m) comparison for n candidates and m objectives is sufficient for MVP.

### Selection and marginal analysis

Default is no unique selection when trade-offs remain. Select using explicitly provided lexicographic priorities, or select a sole feasible candidate. Do not silently weight latency against quality or cost. For meaningful pairs report delta quality, delta cost/resource, and delta quality / delta cost when denominator nonzero; report undefined for zero denominator. Include units and direction. Never claim global optimality beyond the evaluated candidate set. A candidate may cost more and still be optimal for the user.

### Next experiment

MVP simple policy: evaluate the baseline, then approved untested candidates, then repeat uncertain candidates near important boundaries using remaining budget; deterministic tie-breaks. Do not treat this as ML. Reserve independent validation budget if requested. V2 adds cost-aware expected constrained improvement and uncertainty-aware sampling; compare with random and exhaustive search under matched budgets.

## 9. DuckDB persistence and reproducibility

| Table | Key records |
|---|---|
| `schema_migrations` | version, checksum, applied_at |
| `workloads` | workload_id, manifest_ref/hash, dataset/split metadata |
| `sessions` | session_id, workload_id, config/objectives/constraints JSON, baseline, state, budget usage |
| `candidates` | candidate_id, session_id, artifact reference/hash, language, configuration |
| `environments` | environment_id, fingerprint, runtime and instrumentation metadata |
| `experiments` | experiment_id, candidate/workload/environment IDs, seed, split, state, timing, correctness, charged budget, warnings |
| `measurements` | experiment_id, sample_index, input/pair ID, metric, value, unit, scope |
| `aggregates` | experiment_id, metric, estimate, count, interval, confidence/method, warnings |
| `recommendations` | recommendation_id, session_id, policy, frontier and evidence references, validation state |

Use UUID primary keys and composite uniqueness for samples/aggregates. Enforce cross-record integrity in repository transactions in addition to DDL constraints. Avoid fragile concurrent DuckDB writes: one owning process, serialized transactions, explicit database-lock errors if another process owns the file. Parameterize SQL. Store data outside Git; raw artifacts are bounded and redacted. Keep immutable experiment evidence. Failed attempts remain visible. Migrations are versioned and transactional where supported; test on a fresh and existing database.

Compatibility fingerprint includes candidate snapshot and config, workload/manifest/data/split hashes, environment/runtime/dependency fingerprint, seed/input order, measurement scope, adapter/protocol version and evaluator version. Cache only exact compatible evidence and return provenance plus age; validation requires fresh runs. No cache reuse if any required field differs. Do not treat hardware fingerprint as a guarantee of identical load conditions.

## 10. MCP public interface

Keep eight tools in the initial public API. Typed inputs and structured responses are validated with Pydantic. These are proposed v1 signatures; implement against one contract and publish generated schemas. IDs below refer to approved records rather than arbitrary filesystem paths.

| Tool | Input | Output / behavior |
|---|---|---|
| `create_session` | name, approved workload ID, objectives, constraints, budget, optional selection policy | Session ID, accepted metrics and initial budget; rejects unknown metrics/units. |
| `register_candidate` | session ID, approved implementation reference, allowed config, optional baseline flag | Candidate ID, verified hash and approval status; idempotent registration of identical snapshot/config within session. |
| `benchmark` | session ID, candidate ID, optional bounded repetitions/seed allowed by manifest, request ID | Experiment ID, execution/correctness status, summaries, warnings, remaining budget. Counts as a trial. |
| `compare` | session ID, two or more candidate IDs, optional compatible experiment IDs | Comparable empirical metrics, paired/unpaired effect intervals, uncertainty and exclusions; no execution. |
| `optimize` | session ID, optional selection policy | Estimated feasible frontier, infeasible/indeterminate candidates with reasons, optional selection, evidence references; no execution. |
| `suggest_experiment` | session ID | Next approved candidate/action and rationale, budget requirements or explicit stop reason; no execution. |
| `validate` | session ID, candidate ID, request ID | Fresh independent holdout experiment and confirmation/failure/insufficient-evidence result; charges a trial. |
| `get_session` | session ID, optional cursor and limit | Session state, budget ledger, candidates, paginated experiments and latest recommendation. |

`benchmark` and `validate` must honor explicit bounded duration and return a terminal status or a documented cancellation/failure. Do not implement hidden background jobs in v1. Use request IDs for idempotent retries and durable records. An MCP cancellation should propagate to cleanup and be persisted. Keep responses bounded; do not dump every sample into agent context by default. All mutating tools validate session state and cross-session ownership. Unknown/invalid input never launches code.

Use consistent error codes: `INVALID_ARGUMENT`, `NOT_FOUND`, `NOT_APPROVED`, `ARTIFACT_CHANGED`, `BUDGET_EXHAUSTED`, `INCOMPATIBLE_EVIDENCE`, `EXECUTION_FAILED`, `TIMEOUT`, `CANCELLED`, `UNSUPPORTED_PLATFORM`, `STORAGE_ERROR`. No feasible solution is a legitimate optimization result, not a transport crash.

### Example workflow (illustrative JSON)

`create_session` input:

```json
{
  "name": "fraud-scoring",
  "workload_id": "<approved-fraud-workload-id>",
  "objectives": [
    {"metric":"average_precision","direction":"maximize","unit":"ratio"},
    {"metric":"p99_latency_ms","direction":"minimize","unit":"ms"},
    {"metric":"peak_rss_bytes","direction":"minimize","unit":"bytes"}
  ],
  "constraints": [
    {"metric":"p99_latency_ms","unit":"ms","operator":"<=","bound":50},
    {"metric":"average_precision","unit":"ratio","operator":">=","bound":0.85}
  ],
  "budget":{"max_trials":30,"max_runtime_seconds":300},
  "selection_policy":{"type":"lexicographic","metrics":["average_precision","p99_latency_ms","peak_rss_bytes"]}
}
```

The thresholds and budget are demonstration values, not actual business SLAs or guaranteed achievable results. The manifest must define those metrics and support adequate tail sampling; if the budget cannot support that, report uncertainty.

Call order: create session -> register approved baseline and candidates -> benchmark baseline -> benchmark alternatives (or use `suggest_experiment`) -> compare -> optimize -> validate selected candidate on independent workload split -> retrieve final session. If no candidate satisfies all constraints, return no feasible solution and identify blockers. If constraints cannot be verified with adequate evidence, return indeterminate. Never silently relax them.

Example `optimize` response shape (illustrative IDs and values):

```json
{
  "session_id":"<session-id>",
  "status":"estimated_frontier",
  "frontier":["<candidate-a>","<candidate-b>"],
  "selected_candidate_id":"<candidate-b>",
  "validation_status":"pending",
  "evidence_experiment_ids":["<experiment-a>","<experiment-b>"],
  "infeasible":[],
  "indeterminate":[{"candidate_id":"<candidate-c>","reason":"insufficient tail-latency evidence"}],
  "rationale":"Selected using the explicit lexicographic policy among feasible evaluated candidates.",
  "warnings":["Independent validation required before confirmation."]
}
```

The local client configuration uses the installed CLI or an explicit uv project directory and config path; client-specific syntax belongs in `examples/mcp_config.json` and docs. A real stdio MCP integration test must initialize the client, discover tools and invoke the complete sequence. Do not send arbitrary code or shell commands through MCP tools.

### 10.1 Explicit invocation and installable AI plugin (required MVP)

The product experience is an installed Marginal capability, not a Markdown file the user has to attach repeatedly. A user should be able to select Marginal in a supported AI client and request a benchmark or optimization. ChatGPT desktop target: `@marginal Compare these approved implementations under a 50 ms latency limit.` Codex target: select the installed Marginal skill or use its supported `$` invocation; Claude Code target: `/marginal` after installing the skill and registering the MCP server. These are client-specific targets, not promises that one mention syntax works everywhere. Confirm actual discoverability and invocation in each tested client.

**Three distinct layers:** the plugin manifest gives the capability identity and installation; the skill describes the workflow and routing; the MCP server provides actual executable tools. The statistical and optimization engine remains Python and is independent of any client. A bare MCP server remains usable for clients without a plugin system. No frontend, UI widgets, hosted API, or external LLM is required for this initial local distribution.

#### Packaging files

Use the portable root `plugin.json` and `mcp.json` format documented by OpenAI (validate against the current Agent Plugins schemas). Where a host requires a compatibility package, generate `.codex-plugin/plugin.json` and `.mcp.json` in a separate distribution layout, rather than maintaining conflicting manifests. The portable MCP file explicitly declares `stdio` transport. Ensure the plugin launcher calls the installed, versioned Python package (`marginal serve`, or the tested equivalent entry point), not an arbitrary downloaded script. Document setup of the executable, host-owned config and approved workspace; no absolute developer-specific paths or embedded credentials in the distributed manifest. Do not assume a plugin installation automatically installs Python or grants file access. Use the verified CLI serve command from Section 4 and synchronize packaging examples if it differs.

`skills/marginal/SKILL.md` required content (starter contract, refine after testing):

```markdown
---
name: marginal
description: Empirically compare approved software implementations, measure performance and quality, and optimize under explicit resource constraints. Use when the user selects Marginal or requests this type of evidence-backed optimization.
---

# Marginal

Use Marginal's MCP tools for empirical results; do not invent measurements.

1. Establish the workload, candidate references, baseline, metrics, constraints, and experiment budget from user intent and available approved artifacts.
2. Use approved workload and candidate IDs. If approval or registration outside the MCP is needed, direct the user to the documented host-side procedure; never bypass approval or treat the mention as permission to run arbitrary code.
3. Create a session with `create_session`, then register candidates via `register_candidate`.
4. Benchmark the baseline and alternatives with `benchmark`, using `suggest_experiment` when more evidence is needed and budget permits.
5. Call `compare` and `optimize`; distinguish infeasible, indeterminate, and Pareto-optimal candidates. Do not choose one winner without a justified selection policy.
6. If a recommendation is selected and budget permits, call `validate` on independent evidence. Retrieve final state using `get_session`.
7. Return metrics, units, uncertainty, correctness, constraint status, trade-offs, experiment IDs, remaining budget, and validation status. Explicitly distinguish measurements from predictions.

If the MCP is unavailable, say so. A qualitative explanation can be offered, but it is not a Marginal benchmark. Do not simulate successful tool calls, silently relax constraints, or modify source code without separate user authorization.
```

Keep detailed examples in `skills/marginal/references/workflow.md`; the core skill should stay concise. Tool metadata must state inputs, outputs, side effects and approval requirements. Use correct MCP tool annotations: session creation and registration mutate state; benchmarking and validation execute approved workloads and consume budget; comparison, frontier calculation, experiment suggestion and retrieval should be read-only only when their actual implementations do not mutate state. Do not claim a tool is read-only merely because it does not modify the user's application source.

#### Local versus hosted operation

- Initial target: local stdio on a machine where Python, candidate files and approved workload data are accessible. Test ChatGPT desktop where local MCP apps are supported, and Codex with its local plugin/MCP configuration. Claude Code may consume the same MCP through its own registration and skill placement.
- A local MCP plugin does not automatically function in ChatGPT web/mobile or a cloud coding agent. Those environments need a supported remote MCP deployment or separately authorized execution environment. Any future remote offering must add authentication, per-user workspace isolation, sandboxed execution, resource limits, privacy controls and an explicit deployment threat model before exposure. Do not expose the trusted-local subprocess runner over HTTP.
- Register and install the plugin in an authorized local/personal or team marketplace first, using the documented host setup. Public directory publication is a later distribution action contingent on platform review and eligibility, not an automatic effect of creating a manifest. No publication or account action is assumed.

#### Invocation acceptance tests (M5/M6)

1. Validate the manifest and required skill metadata; verify that the installed entry point launches and MCP discovers all eight tools.
2. In a fresh supported client session, select or explicitly invoke Marginal and request a comparison of approved fixtures. Inspect the actual tool-call trace: real session creation, registration, benchmark, comparison, optimization and independent validation or a documented budget blocker. The final answer must cite real experiment IDs and correct units.
3. Test missing server, missing approval, incompatible metrics, exhausted budget, and an unrelated prompt. Missing server produces an explicit unavailable state; unapproved execution never starts; invalid inputs do not consume an experiment; unrelated tasks do not invoke Marginal unnecessarily.
4. Repeat on a clean installation. Record platform, client version, actual invocation syntax, tool-call evidence and any unsupported surfaces in `docs/plugin-installation.md` and `docs/results.md`. If a client is unavailable, mark that client untested; do not claim universal compatibility.

Official references (verify at implementation time): [OpenAI plugin packaging](https://developers.openai.com/plugins/build/plugins), [skills](https://developers.openai.com/plugins/build/skills), [ChatGPT plugins and local app support](https://help.openai.com/en/articles/20001256-plugins-in-chatgpt), [Claude Code overview](https://code.claude.com/docs/en/overview).

## 11. Benchmark suite and research methodology

### A. General software benchmark — first vertical slice

Use a deterministic workload such as sorting or array aggregation, with seeded diverse input sizes and edge cases. Compare three correct implementations plus a deliberately incorrect fast implementation. The baseline and candidate implementations must implement the same semantic task, including edge cases and output types. Evaluate function latency, end-to-end latency, peak RSS and exact/tolerance-aware correctness. Report how NumPy conversion/setup is accounted for. The acceptance condition is valid evidence and correct frontier construction, not an arbitrary speedup.

### B. AI inference benchmark

Use a small reproducible CPU inference workload, fixed artifacts and evaluation data. Compare batch sizes, numerical configurations and execution strategies; quantify output deviation/quality, throughput, latency and memory. Separate single-request tail latency from batch throughput. Keep training/setup outside serving latency only when the documented objective is serving latency; report setup/training cost separately if relevant. Do not claim quantization benefits without measurement.

### C. Fintech fraud-scoring benchmark — flagship

Generate seeded synthetic transactions with plausible time-dependent features, imbalanced binary fraud labels and explicit data-generating assumptions. Synthetic results are a methodology demonstration, not a production fraud claim.

1. Generate data with timestamps and stable entity identifiers; prevent label leakage and future-information leakage.
2. Use chronological train, optimization/validation and final test splits. Compute features only from information available at prediction time. Fit preprocessing and models on training data only; keep final split untouched during candidate search.
3. Train comparable candidate pipelines (logistic regression, gradient boosting, reduced-feature variants; add other models only as justified). Use the same split, task and inference boundary. Record model parameters, seeds, preprocessing and artifact hashes.
4. Evaluate average precision as the primary discrimination metric, recall at a declared operational threshold/precision, and optional ROC-AUC. Use fixed threshold-selection rules learned from optimization data, not final test data.
5. Measure end-to-end feature extraction plus inference P50/P95/P99, throughput, memory and explicit cost if available. Use a declared measurement sample plan separate from ML quality sample size. Tail evidence must meet precision policy.
6. Apply illustrative 50 ms P99 and quality constraints; report the estimated feasible frontier, uncertainty, resource trade-offs and independent holdout results. If the synthetic workload does not meet constraints, report it rather than changing numbers retroactively.
7. Publish generation seed, exact commands, lockfile/environment, candidate configs, raw/aggregated results, evaluation method and limitations in the benchmark README and `docs/results.md`.

### What to measure about Marginal itself

- MCP invocation and control-plane overhead; separate from candidate latency.
- Time and resources to reach a validated feasible recommendation.
- Correctness rejection rate on deliberately invalid candidates (expected all invalid fixtures rejected, no claim about all real-world bugs).
- Reproducibility across repeats and independent validation.
- Cache compatibility correctness and avoided redundant evaluations.
- V2: feasible hypervolume or explicitly defined utility/regret, trial count and total evaluation cost versus random and exhaustive/appropriate simple search under equal budgets and seeds. Report uncertainty and failure cases. Do not invent improvements or resume metrics.

## 12. Implementation sequence and gates

This sequence consolidates the prior phase documents; phase numbers here are execution milestones, not a claim of earlier completion. Each milestone should land as reviewable code with tests before the next one. Build a vertical slice early and expand it gradually.

### M0 — Initialize repository and audit drafts

- [x] Initialize package, lock dependencies, CLI skeleton, CI and development tooling.
- Draft audit: the initial repository contained only README.md and neither draft accompanied the supplied plan. Implement the specified contracts and worker in M1 and M2.
- [x] Document approved threat model and v1 scope.
- **Gate:** `uv sync --locked`, package import, lint, type checks, and test collection succeed.

### M1 — Domain contracts and policies

- [x] Complete `schemas.py`, `errors.py`, config and core session/approval/fingerprint/budget modules.
- [x] Validate finite numbers, consistent metric units, explicit states, IDs, content hashes and cross-record invariants.
- [x] Implement host-owned approved manifest registry and budget reservation semantics.
- **Gate:** schema, approval, fingerprint and budget unit tests pass, including denial cases; no arbitrary candidate invocation yet.

### M2 — Trusted execution and profiling

  - [x] Implement adapter, Python adapter, protocol, worker, runner, workload, evaluator and profiler.
- [x] Implement the controlled worker architecture in place of the absent initial runner; keep process and function timing distinct.
  - [x] Implement repeated runs, bounded I/O, timeout, cleanup, safe error handling and correctness checks.
  - [x] Run one approved baseline and alternatives on deterministic data.
- **Gate:** correct/incorrect/malformed/crash/timeout/oversized/child-process fixtures behave as specified; timing and resource metrics have explicit scopes; no unsupported safety claims.

### M3 — Statistics and optimization

- [x] Build distribution aggregation, confidence estimation and comparison modules.
- [x] Implement constraints, Pareto engine, marginal analysis, selection and deterministic next-experiment policy.
- [x] Integrate benchmark engine with the domain results.
- **Gate:** mathematical fixtures pass; missing/uncertain evidence does not pass hard constraints; exact small candidate sets return known frontiers; no arbitrary weighted ranking.

### M4 — Durable storage and orchestration

- [x] Implement migrations, database and repository; integrate orchestrator and session state.
- [x] Persist raw measurements, results, provenance and budget charges; handle failed writes and interrupted sessions.
- [x] Complete end-to-end local example with baseline, three alternatives, invalid control, recommendation and reload.
- **Gate:** results and budgets survive restart; cross-session references and incompatible cache evidence rejected; failed attempts visible; no partial transaction corrupts state.

### M5 — MCP integration

- [x] Expose eight tools with typed contracts, clear errors, approval and cancellation enforcement.
- [x] Implement local stdio client example and client config, README and API docs.
- [x] Build the portable plugin and skill, validate its manifest and stdio launch configuration, and document installation.
- [x] Run real MCP client integration over stdio; verify typed tool discovery, approved workflow, invalid request rejection, stdout protocol, cancellation and timeout accounting/worker termination.
- [x] Complete explicit invocation through an installed capability in an available supported agent; document additional client compatibility as tested or untested.
- **Gate:** agent can perform full cycle via installed Marginal capability; invocation produces actual MCP tool calls; invalid requests cannot execute, stdout is valid protocol, cancellation/timeout preserves budget and terminates worker.

### M6 — Benchmarks, validation and MVP release

- [x] Complete algorithm, inference and fraud workloads; document data and measurement boundaries.
- [x] Run real experiments, validate selected candidates independently, write reproducible results.
- [x] Package wheel and plugin distribution, confirm migrations included, run clean install, explicit invocation and release tests, choose license.
- **Gate:** all required tests, build and documented demos pass; benchmark reports contain real measured results, explicit uncertainties, environment and limitations; no unsupported security claims.

### M7 — V2 adaptive experimentation and stronger isolation

- [x] Add restricted container backend and isolation tests before widening trust boundary; add language adapters as justified (no additional language adapter was justified for this milestone).
- [x] Add typed search space and candidate metadata; implement cost-aware surrogate prediction and acquisition with Optuna where suitable.
- [x] Separate training, search and held-out workload evaluation; mark predictions explicitly.
- [x] Compare adaptive policy with random and exhaustive/simple baselines under matched budgets.
- **Gate:** measured improvement on defined evaluation metrics or transparently report no improvement; final recommendations still empirically verified. Review threat model before untrusted execution support.

### M8 — V3 optional learned performance models

Only proceed if enough high-quality diverse experiments exist. Assess learning across tasks and hardware, calibration, out-of-distribution uncertainty and model overhead. Try simple tree or Gaussian-process baselines first; PyTorch only if it materially improves measured outcomes. No neural model is mandatory to ship Marginal.

### M9 — General-purpose agent workload integration

Preserve the local-first, agent-agnostic architecture and use the existing benchmark, approval, execution, statistics and optimization paths for new computational domains. M8 remains deferred until its evidence entry condition is met.

- [x] Add bounded, path-safe MCP workload discovery for pinned workloads, approved candidates, and compatible historical evidence; tool and unit tests cover path omission and paging.
- [x] Validate generic protocol-v1 workload specifications while retaining existing manifest compatibility.
- [x] Add non-executing workload preparation and explicit host-side approval bound to reviewed artifact hashes.
- [x] Add `init`, `prepare`, `approve`, `doctor` and `workloads` CLI workflows without an MCP path to grant approval.
- [x] Support exact/numeric-tolerance, classification, regression, structured-output and host-registered custom metrics through one engine, with implementation hashes pinned in approved manifests. The host injects a reviewed `MetricRegistry` at server startup; custom implementations and pins never come from MCP arguments.
- [x] Benchmark and independently validate algorithm, prediction-pipeline and database-query workloads using local reproducible data and approved adapters. Measured results and uncertainty limits are recorded in `docs/results.md`.
- [x] Complete at least one new-project lifecycle from initialization through preparation, explicit approval, benchmark, optimization and independent validation. All three demonstrations began in fresh project directories.
- [x] Preserve existing MCP contracts and prove discovery, preparation, approval, and artifact-change rejection with unit and integration tests.
- [x] Pass Ruff, strict mypy, package build and full local tests; Windows coverage run reports 211 passed, 4 skipped and 80% combined line/branch coverage.
- [x] Pass Linux and Windows CI for push and pull-request events; installed-client invocation is verified with three real M9 workflows.
- [x] Update README, API, plugin installation, skill and authoring/approval/CLI docs to match shipped behavior.
- **Gate:** every checklist item is demonstrated with measured local results and no fabricated metrics; approval remains host-owned, candidate paths stay private in discovery responses, and all documented limitations are explicit. Do not mark M9 complete while any gate is open.

### M10 — Controlled agent optimization evaluation framework

- [x] Add standalone versioned evaluation contracts without importing the Marginal runtime or adding an LLM dependency.
- [x] Define three conditions: conventional Codex, Codex with the Marginal MCP server and pinned skill, and a deterministic baseline. A/B scheduling uses matched seeds and randomized order.
- [x] Add six small reproducible task fixtures across algorithms, ML inference, databases, numerical computation, concurrency, and data processing. Their repository-visible holdouts are fixtures, not secure secrets.
- [x] Add evaluator-owned hash-checked data loading and direction-aware scoring helpers that do not execute candidate code; preserve unavailable token/cost telemetry as unavailable.
- [x] Add paired task-level statistics, seeded bootstrap intervals, exact paired binary tests, trial planning, workspace staging, Codex JSONL adapter, and append-only evidence journal.
- [x] Implement the Condition C deterministic search/evaluation adapter over a fixed, fingerprinted approved strategy set; measure declared objectives on hash-checked optimization data and enforce hard constraints. No pilot trials have been run.
- [ ] Verify a supported OS boundary prevents the experimental agent from reading holdouts/scoring logic and prevent unsafe candidate execution while retaining host approval.
- [ ] For the exploratory client-level pilot, request `gpt-6-luna` at medium effort in both arms; pin the exact verified Codex executable, version and binary SHA-256; record available catalog metadata, effective client configuration, timestamps, MCP/skill hashes, repository commit and environment. Record provider-served model identity as unavailable and never infer it from the requested alias. Exact provider-served identity remains mandatory for future confirmatory model-specific evaluation.
- [x] Implement durable pilot budget enforcement: at most 36 sequential real agent trials, 600 seconds per trial, 21,600 seconds cumulative reserved trial runtime, 28,800 seconds wall clock, and $0 additional monetary spend using existing subscription allowances only. The host journal serializes reservations, blocks incomplete/orphaned trials and terminal subscription-quota stops, and rejects API-key authentication for subscription-only runs. Unit tests cover the reservation and stop gates. This does not verify the Windows isolation boundary or make trials runnable in the current environment.
- [ ] Run 6 tasks × 3 independent repetitions × Conditions A and B (36 real agent trials), and retain failures as well as successes. Run Condition C separately where applicable.
- [ ] Produce the predeclared paired report, overhead and uncertainty analysis; update documentation with measured results only.
- [x] Pass all existing/new tests, Ruff, strict mypy, package build, and Linux/Windows CI while preserving MCP/CLI behavior.
- **Gate:** do not mark M10 complete until all gates pass. If the pilot cannot safely execute or budget telemetry cannot be enforced, record the genuine blocker and leave M10 incomplete. M8 remains deferred.

## 13. Test matrix and quality standards

| Area | Required test behavior |
|---|---|
| Schemas | Reject nonfinite metrics, invalid bounds/durations, duplicate objectives, mismatched units, unknown fields, invalid selection. |
| Approval | Reject traversal, symlink escape, changed hash, unapproved IDs, unapproved configs and mismatched session/workload. |
| Budget | Reject exhausted limits, account for failures/cancellations, idempotent retries, recover charged usage after restart. |
| Protocol/runner | Reject malformed/oversized frames, wrong IDs; timeout and cleanup children; handle crash and unexpected stdout. |
| Evaluator | Exact structures, numeric tolerance, booleans vs integers, missing/extra output fields, nonfinite outputs and invalid control. |
| Profiler | Units and scope, supported/unavailable metrics, nonnegative samples; no unstable absolute timing assertions. |
| Statistics | Known quantiles, seeded resampling, paired IDs, small/constant samples, dependence warnings, insufficient P99 evidence. |
| Constraints | Mixed bounds, exact equality, missing metric, ambiguous interval, incompatible units, failed correctness. |
| Pareto | Min/max mixtures, dominated/tied/single/empty cases; compare to brute-force fixture oracle. |
| Recommendations | Frontier only, explicit priorities, no-feasible/indeterminate results, zero-cost denominator, evidence references. |
| Database | Fresh/migrated DB, transaction rollback, uniqueness, cross-session integrity, reopen/recovery and cache incompatibility. |
| MCP | Real transport discovery, tool calls, error shape, bounded outputs, cancellation, invalid approval and session lifecycle. |
| Plugin | Manifest and skill validation; clean installation; explicit invocation with actual MCP calls; unavailable server, approval refusal and unrelated prompt. |
| End to end | Three correct alternatives plus invalid control, independent validation, persistent session and reproducible benchmark. |

Use deterministic fake clocks for policy tests and seeded synthetic data for numerical tests. Keep unit tests fast; mark long benchmark and platform-specific integration tests appropriately, document how to run them and do not omit them from release verification. Aim for at least 85% line coverage as a proposed project quality target for core modules; prioritize branch coverage of security, budget and optimizer paths over a misleading aggregate. Do not change tests simply to make incorrect implementations pass.

## 14. MVP definition of done

- [x] Installable package using Python 3.12 and locked dependencies.
- [x] Working local MCP server accessible through a real client.
- [x] Installable plugin and skill with explicit invocation demonstrated in at least one supported AI client, with actual tool traces; other clients marked tested or untested.
- [x] Approved workload and candidate registration, immutable fingerprints and explicit host approval.
- [x] Baseline plus at least three correct competing implementations and an invalid control in a reproducible demo.
- [x] Controlled repeated execution, resource metrics, correctness and bounded failure handling.
- [x] Session budgets, deadlines, cancellation, recovery and persistent raw evidence.
- [x] Configurable objectives and hard constraints; estimated Pareto frontier and conservative feasibility.
- [x] Recommendation backed by empirical evidence, optional selection, clear uncertainty and independent validation.
- [x] Reproducible financial ML inference benchmark and measured results.
- [x] Tests, CI, installation docs, API contracts, threat model, benchmark instructions and explicit limitations.

MVP is not complete until these are demonstrated. Learned performance models and extra language adapters remain deferred; neither is required for the trusted-local MVP. The restricted Docker backend does not by itself approve arbitrary untrusted workloads. Supporting untrusted code remains a distinct release decision, never implied by MVP completion.

## 15. Instructions for the implementation agent

Use this file as the authoritative project plan. Start at M0; if a repository already exists, inspect it and report what is actually implemented before making changes. Do not assume previous drafts are production-ready.

- Build actual functioning modules, not placeholders, mock-only demos or an MCP wrapper around fabricated metrics.
- Work in milestone order. Keep domain logic independent of transport and persistence. Add only necessary dependencies.
- Maintain type annotations, clear interfaces, deterministic mathematical functions, and meaningful tests for failure paths.
- Never allow arbitrary shell commands, unsafe filesystem paths or unapproved candidate execution. Do not weaken security checks to make a demo work.
- Do not use static made-up benchmark results. All reported performance metrics must be measured, with provenance and units; clearly label illustrative values in examples.
- Run quality checks and real integration tests after each milestone. Report commands executed and results; record skipped tests with reasons. Do not mark a milestone complete until its gate passes.
- Implement the explicit invocation layer in M5; do not mistake a skill alone or an unregistered MCP server for a usable installed plugin.
- Keep public MCP tool definitions compact; do not introduce an external LLM, frontend, web service or extra infrastructure without explicit scope change.
- Keep the plan and docs synchronized with meaningful architecture changes; document deviations and migration implications. Avoid silently changing the user's constraints or choosing a weighted utility without authorization.
- Produce reviewable commits and leave the repository runnable after each milestone. Do not commit sensitive data, large generated artifacts, secrets or local DBs.
- For a new milestone, return a concise summary of files changed, tests run, measured results (if any), known blockers and next gate.

### Ready-to-use implementation prompt

> Implement Marginal according to `PLAN.md`. Inspect the repository first, identify the earliest incomplete milestone, and implement that milestone with working code, typed contracts, error handling and comprehensive tests. Use Python 3.12, uv, the official MCP Python SDK, Pydantic and DuckDB as specified. Follow the file layout and dependency boundaries; avoid placeholders, invented benchmark results, unrestricted execution and unnecessary dependencies. Reuse compatible existing code, but correct documented limitations before treating it as complete. Run the relevant lint, typing, unit and integration checks and report actual results and blockers. Advance to the next milestone only once the current gate is satisfied. Keep the project backend-only and local-first.

## 16. Implementation status and remaining gates

The initial repository audit found only `README.md`; the phase drafts described in earlier planning material were not present in that checkout. The runner and domain contracts were implemented from this specification rather than treated as production-ready drafts.

M0 through M7 are implemented in dependency order. Their acceptance checklists above are complete. M7 was squash-merged as PR #10 (`e9864a5`); Linux and Windows CI passed, including the Linux restricted-container probe. The M6 and M7 benchmark evidence, reproduction commands, uncertainty and limitations are recorded in `docs/results.md`.

M8 is not started. Its entry condition is not met: the repository has a small set of measured software and inference workloads, limited recorded hardware diversity, and a synthetic M7 search simulation. This evidence cannot support a meaningful cross-task and cross-hardware assessment of calibration, out-of-distribution uncertainty or learned-model overhead. Reassess M8 only after substantially broader high-quality experiments are collected; begin with simple tree or Gaussian-process baselines and retain the plan's measured-benefit gate.

M9 implementation and approval-backed demonstrations are complete. The branch contains bounded read-only discovery, non-executing protocol-v1 preparation, explicit host approval, CLI diagnostics and workload listing, exact/classification/regression evaluators, and a host-injected custom metric registry. Custom implementations are pinned by defining module source and callable SHA-256 and fail closed on missing or changed pins; imported dependencies and package versions require separate host review. Three fresh-project workflows completed in the installed Codex client: algorithm sorting, classification inference, and SQLite aggregation. Each reached benchmark, comparison, optimization and independent holdout validation with correctness passing. See `docs/results.md` for IDs, measured results, and limits. Windows verification reports 211 tests passed, 4 skipped, and 80% combined line/branch coverage; Ruff, strict mypy, and package build pass. The MCP server subprocess is covered, while the isolated candidate worker is not coverage-instrumented because it runs with a sanitized environment. Linux and Windows CI passed for both push and pull-request events. All M9 acceptance gates are complete.

The restricted Docker backend provides additional controls, but it does not establish support for arbitrary untrusted code. That remains a separate release decision requiring renewed threat-model review and appropriate validation.

M10's reusable framework, six task fixtures, independent scoring helpers, paired statistics, trace journal, and deterministic Condition C adapter are implemented. PRs #13–#16 are squash-merged to `main`; the report renderer and Windows-stable fixture hashes were added in PR #16 (`3350c5e`). The report validates retained report fingerprints and marks unavailable telemetry explicitly, but it cannot establish that recorded trials were genuine or isolated. The full local suite passed with 270 passed and 5 skipped; task fixtures, Ruff, strict mypy, and package build passed. All four PR #16 Ubuntu/Windows push and pull-request checks passed.

M10 remains incomplete under the pilot gate. No Condition C pilot or real Condition A/B trial ran, and there are no comparative outcomes or measured agent-overhead results. The owner selected `gpt-6-luna` at medium effort and approved at most 36 sequential trials, 600 seconds per trial, 21,600 seconds cumulative charged trial runtime, 28,800 seconds wall clock, and $0 additional spend through the existing subscription only. No paid API, purchased credits, or automatic billing is authorized. PR #19 (`666b865`) added durable serial trial/runtime/wall-clock reservations, subscription-only authentication checks, zero-additional-spend enforcement, quota stop records, and A/B-only planning; 299 tests passed with 5 skipped, the two task-fixture tests passed, and all four Ubuntu/Windows push and pull-request CI jobs passed. The budget controls are implemented and tested, but they do not substitute for verifying the host boundary or executing the pilot. The exact resolved model version and remaining provenance must be captured from genuine approved client trials. Current `codex doctor` reports the configured default model as `gpt-5.6-luna`, while the approved pilot model is `gpt-6-luna`; do not silently use the configured default or substitute a model. The installed Windows Codex CLI is 0.157.1 and still exposes no verified denied-read rules; elevated sandbox setup fails with `orchestrator_elevation_required`, and no holdout/scorer isolation canary has passed. `codex doctor` reports DNS failure reaching the ChatGPT inference endpoint, and direct GitHub API connectivity is also currently unavailable from the shell. Repository fixtures remain readable and are not secure holdouts. Do not launch trials until the approved model is explicitly resolved, isolation is verified, endpoint connectivity is restored, and all approved ceilings remain enforced. See `docs/evaluation-methodology.md`, `docs/reproducibility.md`, and `docs/agent-comparison-results.md`. M8 remains deferred.

### M10 isolation follow-up (December 12, 2026)

The harness now creates a unique temporary MXC permission profile per trial, denies repository-root and shared temporary-folder reads, disables network access, and grants write access only to the trial workspace. Before durable reservation or model launch, a no-model canary proves that evaluator holdouts, final-evaluation files, the task manifest, and scorer are unreadable. On this Windows host, Codex CLI 0.177.3 passed that canary for 14 protected files. It was revalidated on December 12 with app-bundled CLI 0.177.0-alpha.2.1 using a temporary no-secret profile (SHA-256 `2a27c21d8d2c5bb599902d349ad9e055b5f4fc4fa5d41c5a13184248534bda9c`; protected-path fingerprint `96f89abb2a84d15e856a9d90a23390f9635eac42a74ef8ce2c4d317b9585b343`). ChatGPT login, WebSocket HTTP 101, and provider HTTP endpoint checks passed with that executable. The globally installed `codex` command remains 0.157.1, so a future eligible pilot must explicitly pin the reviewed app-bundled CLI. The current `gpt-6-luna` catalog entry at medium effort exposes `multi_agent_version=v2` and `comp_hash=3000`, neither of which is provider-served model identity. No model or candidate workload ran. The pilot remains blocked because the available Codex model catalog, JSONL completion events, and generated app-server schema do not provide an immutable provider-resolved version or a supported pre-tool identity gate for the approved `gpt-6-luna`. Codex's opt-in WebSocket trace includes full payloads, can be persisted by the local SQLite log sink, and is not a safe provenance workaround. M8 remains deferred.

### M10 prospective exploratory-client protocol amendment (December 12, 2026)

The project owner authorized a prospective methodology change before any M10 pilot data collection. The immutable provider-served model version requirement is removed only from the exploratory pilot launch gate. This is justified by the documented upstream Codex limitation: the app-bundled 0.177.0-alpha.2.1 catalog reports `multi_agent_version=v2` and `comp_hash=3000`, while its available JSONL completion events and generated app-server turn schema expose no verified served-model identity. These values must not be represented as provider-served model versions. The upstream limitation and open served-model reporting issue remain explicitly documented in `docs/reproducibility.md`.

The pilot remains exploratory at the client-configuration level. Both arms request `gpt-6-luna` at medium effort. Pin the exact verified Codex executable path, client version, and binary SHA-256; record catalog metadata, effective client configuration, timestamps, repository commit, and provider-served model identity as unavailable. Never copy the requested alias into the served-model identity field. Randomize matched pair order and counterbalance the 18 pairs nine A-first and nine B-first. Preserve and stop on an explicit structured substitution/rerouting signal. Undetected provider-side routing remains a possible confounder and must be stated in the report.

All other launch gates remain mandatory: the reviewed Windows MXC deny-read canary for every protected manifest, holdout, final-evaluation and scorer file must pass before reservation; each trial uses a fresh isolated workspace; holdouts remain protected; scoring is independent; candidate artifacts require host approval before execution; client authentication must use the existing ChatGPT subscription without API-key authentication; serial durable enforcement must cap 36 trials, 600 seconds per trial, 21,600 seconds cumulative trial runtime, 28,800 seconds total wall clock, and $0 additional spend. No paid API, purchased credits, or automatic billing. Stop and persist a terminal reason on subscription exhaustion. Preserve every failed, timed-out and negative trial. No model-specific superiority, served-model equivalence, or universal-improvement claim is allowed. Strict model provenance and safe pre-tool identity verification remain mandatory for future confirmatory model-specific evaluation. The 120-trial study remains unauthorized. M8 remains deferred.

**Amended M10 acceptance gate:** commit and merge this protocol, methodology, reproducibility requirements, A/B configuration, and implementation/test changes before collecting data; then revalidate every non-model-provenance launch gate. If any remaining gate fails, do not launch and record the actual blocker. M10 cannot be marked complete until execution evidence, statistical analysis, limitations, and results are retained and reviewed.

### M10 control-plane and sandbox separation preflight (December 12, 2026)

Codex distinguishes its trusted inference client from sandboxed shell-command execution: the permission profile's `network.enabled = false` restricts sandboxed commands, while the pinned Codex client can use the existing ChatGPT session outside that command sandbox. Both M10 arms use the same MXC profile template and `--ignore-user-config`; Condition A receives no MCP server, and Condition B receives only the explicit Marginal server. This is a configuration/code-path review, not an end-to-end runtime confirmation. The pinned CLI is `0.177.0-alpha.2.1`, binary SHA-256 `583d607f3edbd96a29623ee14758594b3108965332513b951be53d03cd7d1f22`. `codex login status` reported a ChatGPT session on stderr, with no API-key environment variables present. The subscription check was corrected to recognize the exact status line on either output stream while continuing to reject API-key status; its focused unit suite passed 10 tests locally.

The previously recorded no-model MXC canary denied reads to all 14 protected paths with this executable. A fresh attempt in the managed shell failed before a sandboxed child process started: `CreateProcessSecurityEnvironment failed (HRESULT 0x800706D9)`. The attempted temporary deny-network profile (SHA-256 `4c61b1d6428ebbe3b84793a312e4b04076c92bd0dcaeda584dddaaea920e5a7df`) was removed. No inference smoke request, agent-generated network probe, candidate process, or evaluation trial ran; no additional spend occurred. Therefore trusted-client provider connectivity and sandboxed-command/candidate egress denial were not revalidated in this environment. The current host execution boundary cannot establish those gates, so the 36-trial exploratory evaluation is deferred without weakening isolation. The M10 evaluation framework remains available for subsequent development milestones; M8 remains deferred.

## 17. M11 real-world cross-domain optimization benchmarks

M11 adds primary MCP-compatible workloads for algorithms/data structures, data processing, machine-learning inference, databases, numerical/scientific computing, and concurrent workloads. The existing optimizer, protocol-v1 manifests, evaluators, host approval, persistence, comparison, Pareto selection, and holdout validation remain the shared engine. Financial examples may be represented as transaction event processing or inference workloads; no financial-specific assumptions belong in the optimizer.

The six host-approved M11 workloads are present in `benchmarks/algorithms/m11_sorting`, `benchmarks/data_processing`, `benchmarks/inference/m11_transaction_scoring`, `benchmarks/databases`, `benchmarks/numerical`, and `benchmarks/concurrency`. Each has reproducible optimization and holdout splits, a baseline plus at least three alternatives/configurations, declared metric units, and a correctness or quality evaluator. A prepared manifest remains unapproved until a human reviews the exact pinned code, data, dependencies, and digest. Never execute candidate code before host approval. Standalone candidate tests or timing scripts are not evidence of MCP integration.

- [x] Review each workload's inputs, implementation alternatives, evaluator, budgets, dependencies and prepared artifact fingerprints; obtain explicit host approval.
- [x] Exercise every workload through the real Marginal MCP lifecycle: discover, create session, register baseline/candidates, run repeated controlled benchmarks, compare, construct feasible Pareto frontier, optimize, independently validate against holdout, and retrieve persisted evidence.
- [x] Capture actual environment and dependency fingerprints, latency distributions, first-class persisted throughput, sampled resource consumption, quality/correctness, feasibility, experiment IDs and limitations. Do not claim P99 from insufficient samples or treat Python resource samples as enforced caps.
- [x] Add input-size and workload-specific analysis, including growth/crossover or saturation behavior where the measurement supports it. Retain negative, infeasible, and neutral outcomes.
- [x] Confirm all benchmark workloads leave core domain-agnostic and backward-compatible; run applicable unit/integration tests, Ruff, strict mypy, package builds, and Linux/Windows CI.
- [x] Publish only measured MCP results in `docs/results.md`; update benchmark authoring/reproduction docs and this status.

**Current status:** The six unchanged approved manifest fingerprints were verified by the actual MCP server; all candidates/configurations were benchmarked with deterministic clients. Six final sessions persisted and re-retrieved 52 benchmark/holdout experiments. Global frontiers contain 3 sorting, 3 event-processing, 2 inference, 1 database, 3 numerical, and 9 concurrent candidates. Python aggregation was the only uniquely selected implementation; all 21 frontier holdout validations were confirmed. Incorrect sorting and trapezoid candidates remain correctness failures. The owner reviewed and accepted M11. Its subsequent statistical audit withdrew five impossible latency percentage intervals; aggregate-only retained evidence prevents reanalysis from raw paired samples. See `docs/results.md` and the retained evidence bundle. PR #27 has been merged to GitHub `main` as merge commit `a916072`; its four Ubuntu/Windows push and pull-request checks passed. The shell could not refresh its `origin/main` ref because DNS resolution for GitHub failed, so local refs remain stale. The merge preserves prior local commits, including the separate authentication correction. M8 and M10 remain deferred.

## 18. M12 cost-aware adaptive experimentation
## 18. M12 cost-aware adaptive experimentation

M12 delivers optional, reproducible experimentation policies while retaining measured multi-objective Pareto analysis as the authoritative optimization result. Exhaustive evaluation is the recommended default for small affordable finite candidate sets. Budgeted subset evaluation is for an explicitly limited experimentation budget; untested candidates remain indeterminate. Adaptive repetition allocation is experimental and optional for uncertain or expensive observations. No adaptive-superiority claim is made.

The adaptive MCP proposal starts with the declared baseline, supports full candidate coverage by default or an explicit subset cap, and proposes an approved candidate/repetition or a persisted stop decision. It uses a declared scalar primary objective and confidence-adjusted normal expected improvement per estimated execution cost with estimated feasibility. It persists seed, rationale, uncertainty, expected improvement, cost, budget, selected candidate, and stop decision. The immutable budget is enforced at proposal and benchmark boundaries. Candidate approval is rechecked for every execution. Request IDs prevent duplicate execution; retries with identical inputs read back the prior result. A recovered active reservation is conservatively marked failed and charged its full allowance.

The confidence adjustment applies Bonferroni correction over the finite candidate-by-repetition family and uses a normal-model upper-improvement gate with an explicit practical-improvement threshold. Its statistical interpretation assumes independent, approximately normal observations with meaningful uncertainty. It is not anytime-valid for arbitrary dependent or non-normal data. Missing objective uncertainty requests another observation; missing constraint evidence remains unknown. Statistical confidence, practical significance, feasibility, expected improvement, and experimental cost are distinct quantities. Count, charged runtime, wall-clock, and repetition limits are enforced; cost estimates are admission estimates, while CPU/RSS are sampled observations rather than hard caps.

EHVI and other joint-posterior multi-objective acquisition methods are deferred until there are enough independent observations per objective, calibrated uncertainty, and a demonstrated use case. This is a scope decision and research deferral; no EHVI, BoTorch, Gaussian-process infrastructure, or equivalent capability is implemented. The regular measured Pareto analysis remains authoritative.

The final controlled evidence is retained in `docs/evidence/m12-adaptive-2026-12-12/`. The actual-MCP study covers six approved workloads, 72 sessions, 276 candidate executions, 72 independent holdouts and 72 persisted-session readbacks. All holdouts passed. Fourteen incorrect/infeasible executions and 130 indeterminate candidate-session classifications remain recorded. Full-coverage adaptive used matched trial counts and showed no consistent charged-cost advantage over fixed order. Only two policy seeds and one host-pinned dataset seed per workload were used; policy-level ranges are descriptive. The 1,152-run synthetic matrix covered 4/16/64 arms, four landscape classes, stable/noisy observations, heterogeneous costs and six matched seeds. Across 48 conditions it found no interval-supported adaptive experiment-count or simulated-cost savings over exhaustive; optimizer overhead was higher in all 48. One frontier comparison favored adaptive; 47 were inconclusive. Synthetic outcomes are not measured workload improvements. These results establish no consistent experiment-count, execution-cost or Pareto-quality advantage for adaptive under tested conditions.

- [x] Preserve exhaustive, explicitly budgeted subset, and experimental adaptive repetition as distinct policies; recommend exhaustive for small affordable spaces.
- [x] Keep untested subset candidates indeterminate and measured Pareto analysis authoritative.
- [x] Review finite-family confidence adjustment, practical-improvement stopping, boundary handling, and missing-uncertainty behavior; document assumptions and limitations.
- [x] Retain corrected M11 raw-data reanalysis and all negative or inconclusive M12 evidence.
- [x] Complete adaptive integration coverage for restart/replay, budget immutability, duplicate requests, complete exhaustion, persisted stopping, timeout/failure, approval recheck, and indeterminate candidates. Reservation recovery and atomic accounting are covered by the budget and orchestration integration tests.
- [x] Evaluate actual MCP behavior across six approved workloads and preserve deterministic readbacks and holdouts.
- [x] Record the explicit deferral of EHVI and joint-posterior acquisition; add no heavy optimization dependency.
- [x] Run final Windows quality gates, source/wheel builds, and installed-wheel smoke; local Windows Docker probe is unavailable because the Docker daemon is stopped. Final CI must run the Linux Docker probe.
- [x] Synchronize this branch with current `main` through a normal merge and push, without rewriting remote history; final Linux/Windows CI run #117 passed, including the Linux digest-pinned Docker probe.

Final local Windows verification: 335 passed, 5 skipped, 80% branch coverage; Ruff check/format and strict mypy (43 package source files) passed; source/wheel build and installed-wheel CLI smoke passed. GitHub Actions run [#117](https://github.com/Israelobuk/marginal-mcp/actions/runs/49142232633) passed on Ubuntu and Windows; Linux ran the digest-pinned Docker probe and both platforms completed tests, builds, and installed-wheel smoke.

M8 learned performance models and M10 controlled agent evaluation remain deferred.

## 19. M13 multi-language execution

**Objective:** Extend Marginal's Python-owned orchestration and evidence pipeline to compare host-approved implementations written in multiple programming languages under common workload, measurement, correctness, budget, and statistical contracts. Native support is optional and local-first; it is not a claim that arbitrary code is safe. The trusted local runner is not an operating-system sandbox. No language-specific optimizer or statistical engine is in scope.

**Starting point:** PR #29 completed M12; PR #30 completed the first native C adapter slice and merged as `7bacb99`. PR #33 completed M13 and squash-merged as `08ad74e005845f671387bff169490198397ee158`; M13 is complete at its approved scope. Preserve historical evidence and unrelated local workspace edits.

**Scope and priority:** Keep existing Python manifests and execution behavior compatible. Owner-approved C, Rust, and C++ sorting studies are empirical native slices; each retains its mixed/negative/inconclusive results and documented evidence limits. C++ execution and fresh-server persistence are complete. The compiler/platform inventory and protocol boundary/error matrix are recorded. The final local and Ubuntu/Windows CI gates passed on branch head `9cf1d0936745956470715b294840557181b162bb`; M13 is complete at the approved evidence scope. Include a language only when its toolchain, artifact approval, protocol, correctness, timing boundaries, reliability, and actual MCP integration can be validated. Report unavailable compilers and platform constraints instead of silently downloading toolchains or executing unapproved artifacts.

**Execution architecture:** Extend the typed adapter and normalized invocation result. Keep registration and approval in host-owned manifest/snapshot flows; separate source/dependency verification, build preparation, compilation, worker startup, serialization, invocation, deserialization, independent correctness evaluation, profiling, process-tree termination, and cleanup. Implement a common adapter registry/factory that selects a language-specific runner while reusing `WorkerProcess`, bounded JSONL protocol, benchmark engine, evaluator, durable budget, persistence, optimization, and MCP. Compilation is a distinct phase and cannot enter function-latency samples. Process latency includes lifecycle/protocol boundaries only as explicitly documented. Build provenance records source/dependency/configuration/target/OS fingerprints, compiler identity and version, flags, build duration, and executable hash. A content-addressed cache is optional and cannot precede correct invalidation and integrity verification.

**Protocol and data contract:** Preserve protocol v1 when a language can implement its exact handshake/setup/run/teardown semantics. Candidate output is JSON only; candidate logs go to bounded stderr and cannot enter protocol stdout. Enforce UTF-8, strict JSON, request IDs, finite numeric values, integer-range rules, input/output frame limits, and malformed/partial response failure consistently. Do not add protocol v2 without a recorded compatibility requirement. Define and validate cross-language numeric integer/precision limits in the shared workload contract; use independent host evaluators and deterministic optimization/holdout inputs, including overflow-sensitive and floating-point cases.

**Trust boundary:** Native compilation and execution are executable host actions. The host approval workflow must approve exact source and dependency fingerprints plus the build configuration before compilation or execution. Reverify approved inputs before use; integrity-check built artifacts; resolve and contain workspace and temporary paths; reject traversal and unsafe symlink escapes; use argument-vector subprocess calls with `shell=False`, a controlled environment, bounded output, deadlines, and process-tree termination. Never install dependencies or run manifest-supplied build scripts implicitly. Missing approval or toolchains returns a structured error. Docker restrictions remain unchanged and do not turn the native local runner into a general sandbox. Prepare reviewable approval packets for new executable artifacts and stop before the human approval boundary.

**Measurement and evidence:** Reuse repeated runs, raw paired observations, independent sampling units, confidence intervals, baseline-relative comparisons, feasibility, deterministic recommendations, Pareto construction, holdout validation, and optional adaptive experimentation. Document warm/cold boundaries, JVM warmup if Java is later supported, JIT and GC effects, native optimization, initialization, serialization, allocation, and cache state. CPU/RSS are sampled observations, not enforced caps. Report compile time separately. Cross-language performance is workload- and environment-specific; no compiled-language advantage is assumed.

**Initial workload program:** Prepare equivalent, reviewable candidates for sorting, event/transaction aggregation, numerical integration, and matrix/vector operations; add concurrency only where semantics can be matched. Reuse approved M11 workload contracts only where language-specific artifacts are separately fingerprinted and approved. Use multiple input sizes, independent cases, negative correctness controls, overflow checks, exact/numeric-tolerance/structured evaluators, and function/process measurements. Do not benchmark an implementation before exact artifact approval. Retain failed correctness and protocol outcomes.

**Current status:** The approved C workload (manifest SHA-256 `f7272a3f34d0c12fba59815e314bcf7c650da7a9ebc39c43d7a44bcdab0eb39d`) and Rust workload (manifest SHA-256 `86bde8a8077968e120629c9cbd2d952f30473c9404864e77b4cefe4d4bb94f93`) completed through the owner-configured Linux MCP server. C retained 414 raw measurements and its eight-case holdout lacked signed-int64 boundaries; its mixed, negative and inconclusive results remain accepted at that scope. Rust session `5f8d33a1-e561-4931-b02b-352fb3020fab` retained 17 experiments and 2,700 raw measurements. Its 30 holdout entries include six signed-int64 case IDs overlapping optimization inputs, leaving 24 disjoint inputs for generalization; all 30 remain correctness checks. Paired 95% case-block intervals include zero for Rust function-latency comparisons. Rust had higher process latency and sampled memory than Python, and no unique winner was selected. The Rust fresh-server persistence audit matched the recommendation and all 17 experiment IDs without rerunning benchmarks. The persisted Rust recommendation's `validation_status: pending` reflects a null unique selection; per-candidate holdouts were confirmed. Rust compiler identity and results are in `docs/evidence/m13-rust-sorting-2026-12-13/`.

The separate owner-approved C++ workload `m13-int64-sorting-cpp-v1` was successfully executed through actual MCP on the owner's Ubuntu host. Session `fad5a4d9-fa65-4250-b789-cbafe0afc97c` retained 20 experiments and 3,240 raw measurements. All six valid implementations passed exact correctness and holdout; the two incorrect-reverse experiments failed correctness. Six of 30 holdout entries repeat three signed-int64 boundary inputs from optimization; the remaining 24 holdout inputs are disjoint from optimization. Optimization seeds use the same pinned input cases and were audited separately. The exact G++ 13.3.0 executable is `/usr/bin/x86_64-linux-gnu-g++-13`, SHA-256 `ad9c7cecc1abde5f9da20189dad25b53bf0ff1c6abd7cfed5545455bbd7b1fc7`; source SHA-256 `3417c9063ece11fbdd83d0349a22425a39ced3587028b605250d900b01b31a82`; manifest SHA-256 `c72e28ffae69890dde38762793035df26c5245b570e42a2585b1c43f95f652c6`. Fresh-server and same-server readbacks matched all 20 persisted experiments and the recommendation. Independent raw reconstruction matched all medians and 1,080 throughput values. Four-objective frontiers are seed-specific: seed 20261213 has C, NumPy, Python, Rust stable and Rust unstable; seed 20261214 has C, C++, NumPy, Python and Rust stable. The optimizer excluded seven incompatible experiments by design and chose seed 20261213, not a pooled or replicated cohort. The runner's second snapshot was mislabeled by trigger seed even though its evidence IDs belonged to seed 20261213; this attribution defect is fixed and covered by regression. All valid candidates have confirmed holdouts while top-level `validation_status` remains pending because no unique selected candidate exists. C++ calls C `qsort` through the shared ABI; this verifies adapter compatibility, not idiomatic `std::sort` performance. Function latency includes ABI parsing, allocation, sorting and serialization; build time remains separate from invocation latency and charged runtime. Paired intervals collapse duplicate input fingerprints, use 27 distinct input blocks per optimization seed and 24 disjoint holdout blocks, and remain exploratory/unadjusted. There is no statistically supported C++ function-latency advantage. Compiled artifact hashes are retained from provenance, but binaries were not exported for independent byte rehashing. The original two failed C++ preflight outputs remain preserved as historical failures. Complete raw evidence and reproducer are in `docs/evidence/m13-cpp-sorting-2026-12-14/`; Rust and C evidence remain unchanged. The compiler/platform compatibility matrix is in `docs/compiler-platform-inventory.md`; the protocol behavior, public errors, and test coverage are in `docs/protocol-boundary-matrix.md`. M13 is complete at its approved evidence scope following final local and CI verification; owner review remains in PR #33. M8/M10 remain deferred; do not begin M14.

**MCP integration:** Extend existing MCP surfaces for adapter and toolchain discovery, compatible approved workload discovery, candidate registration by approved reference, build-provenance inspection, benchmark execution, cross-language comparison, persisted evidence, Pareto results, and independent holdout validation. Prefer existing tools and return structured unavailability/approval/build errors. MCP arguments cannot provide source, compiler commands, arbitrary paths, shell text, or host approval.

**Research boundary:** Adaptive experiment selection remains optional and scalar for acquisition. Measured multi-objective Pareto analysis remains authoritative. EHVI, Gaussian-process infrastructure, and other joint-posterior acquisition methods remain deferred; M8 and M10 remain deferred. No frontend, hosted runner, paid API, unrestricted command execution, or unnecessary dependency is in scope.

**Acceptance gates:**

- [x] Confirm PR #29 merged final M12 head into `main`, verify Ubuntu/Windows CI and Linux Docker result, and fast-forward the M13 branch to merged `main` without rewriting history. The local branch is synchronized at merge commit `fbe0933`; M12 CI run #119 passed.
- [x] Verify the C happy-path vertical slice through actual MCP on Linux CI and graceful unsupported-platform behavior on Windows. Runs #131 and #132 passed both platform suites, source/wheel builds, installed-wheel smoke, and the Linux Docker probe; this does not constitute approved workload performance evidence.
- [x] Inventory compilers/runtimes, supported OS/architecture, approval prerequisites, Docker availability, and reproducible build conditions; do not fetch toolchains automatically. Recorded actual study environments separately from CI integration and simulated unsupported-platform tests in `docs/compiler-platform-inventory.md`.
- [x] Add a language-neutral adapter/build-provenance contract while preserving protocol v1 and Python compatibility. `Adapter`/`InvocationResult`, shared worker lifecycle and native ABI are documented in `docs/execution-adapters.md` and `docs/native-c-protocol.md`.
- [x] Implement and verify the C vertical slice through actual MCP, owner host approval, compile/setup/run/teardown, correctness, budget, persistence, and independent holdouts. The retained study confirms seven persisted experiments, including the incorrect control and three valid holdouts.
- [x] Verify the C source/dependency/build-configuration fingerprints and built-library integrity; the two C experiments retain matching compiler/source/configuration/library provenance.
- [x] Test protocol compatibility and boundary/error cases: UTF-8, precision/ranges, NaN/infinity, frame limits, duplicate IDs/keys, malformed JSON, process crash, timeout, bounded output, termination, and cleanup. The complete case/error/test matrix is in `docs/protocol-boundary-matrix.md`; new real-MCP regression cases cover malformed/session/cross-scope cursors, unapproved candidate/configuration, and incompatible seed groups.
- [x] Demonstrate shared statistical/optimization integration and final measured Pareto output; preserve raw paired evidence and independent holdout outcomes. A separate audit reproduces 36 aggregate medians, 138 throughput values, the persisted frontier, and every session experiment ID from the raw database.
- [x] Evaluate equivalent sorting workloads through actual MCP using Python, NumPy, C, Rust, and separately approved C++ artifacts; preserve measured findings, failures, uncertainty, and per-language limitations.
- [x] For the completed C actual-MCP evaluation, retain languages/tool versions, candidate and experiment counts, build provenance/time, function and process latency, throughput, sampled CPU/RSS, correctness, exploratory uncertainty, feasibility, Pareto frontier, and independent holdout results. Do not treat the limited holdout or intervals as broad generalization evidence.
- [x] Update user docs, API, threat model, protocol/adapter/toolchain docs, and evidence; run full tests, Ruff/format, strict mypy, branch coverage, source/wheel builds, installed-wheel smoke, Linux/Windows CI, and Docker probe where available. Push CI run [#171](https://github.com/Israelobuk/marginal-mcp/actions/runs/49217674964) passed on final code head `9cf1d0936745956470715b294840557181b162bb`: Ubuntu job `151411788250` (403 passed, 0 skipped) and Windows job `151411788543` (399 passed, 4 platform skips). Both passed Ruff lint, format (257 files), strict mypy (52 source files), source/wheel build, and installed-wheel smoke. The full suite included actual MCP integration and native adapter regressions. Ubuntu installed the pinned Rust toolchain and exercised Linux native paths; Windows skipped platform-gated native compiler/MCP tests and validated unsupported-platform behavior. Historical runs #169/#170 were not used as verification for this head.
- [x] Execute the separately owner-approved Rust study through actual MCP, preserve 17 experiments / 2,700 observations, verify exact compiler/build provenance and all 30-case signed-int64 holdouts, and independently analyze each optimization block from raw data. Function-latency intervals remain inconclusive; no unique recommendation is claimed.
- [x] Run the retained owner-side two-process audit to refresh/read back the post-holdout session from the Linux database without rerunning candidates; fresh-server experiment IDs and recommendation matched, and the raw export is retained.
- [x] Implement and run the approved C++ adapter workload after the Rust gates; reuse the shared native worker and optimization infrastructure. The actual host-approved MCP study and separate fresh-server persistence readback are retained. Earlier CI runs #155/#156 covered the C++ adapter fixture, not the later full approved workload execution.
- [x] Rerun the C++ runner after the objective-policy correction; verify the exact approved manifest and persisted four-objective session before candidate registration/execution. The actual MCP study and fresh-server readback passed; both earlier no-session failures remain preserved.
- [x] Publish and verify the completed M13 work in open PR #33 on `milestone/m13-rust-evidence`. Its remote head `9cf1d0936745956470715b294840557181b162bb` matches the verified local head. CI run #171 passed on Ubuntu and Windows for this exact head. The PR description records the completed acceptance scope and limitations; it is open and unmerged for owner review. PR #32 remains merged at `2500d973`; PR #30 remains merged at `7bacb99` and was not reopened or changed. The canonical Obsidian note and project idea are synchronized. Preserve unrelated edits and Git history. Do not begin M14 before owner review.

### 20. M14 Codex pilot — Linux execution-readiness gate

**Scope:** Prepare the existing M10 evaluation harness for the one owner-authorized randomized matched pair: Condition A (Codex without Marginal MCP) and Condition B (Codex with the approved live Marginal MCP server). Two real agent trials maximum, 600 seconds each. No adaptive arm, additional pair, benchmark study, new workload, or paid model access is authorized. The task prompt must be identical and neutral across arms; expose MCP only in B so tool discovery is observed rather than prescribed. Exact correctness and independent evaluation are mandatory; report the feasible nondominated set without forcing one winner. Objectives remain function latency, process latency, CPU seconds, and peak RSS minimized; throughput is secondary.

**Mandatory cost policy:** Maximum additional expenditure is **$0.00 CAD**. Use only the existing ChatGPT subscription's included allowance. Never use paid API authentication, `OPENAI_API_KEY`, `CODEX_API_KEY`, credit purchases, automatic top-ups, resets, upgrades, external paid providers, or paid fallback. Stop immediately at subscription exhaustion. `max_cost_usd = 0`, a ChatGPT login, and zero purchased credits do not prove a provider-enforced spending ceiling. The execution code rejects either API-key variable when present, including an empty value, and removes both from the child process environment; this does not prove subscription quota behavior or prevent provider-side paid fallback. No trial may launch until the exact launch environment and $0.00 CAD boundary are independently verified. Never claim a programmatically enforced billing ceiling where none exists.

**Environment status:** Owner reports Ubuntu 24.04.5 under WSL2, Codex CLI 0.177.4 using ChatGPT subscription authentication, no API keys in the reviewed launch environment, zero purchased credits, disabled automatic credit reload, Bubblewrap 0.9.0, available Linux user namespaces, and a passed Codex sandbox smoke test. The owner also reports that default Codex sandbox external-file read isolation failed, while a standalone Bubblewrap denied-read canary passed. These are owner-reported environment checks, not reproduced in the managed Windows session. The M11 transaction-event aggregation workload is reported approved; thirteen live Marginal tools, identical workspaces, neutral task, and dedicated database are reported prepared. Existing Linux checkout synchronization and actual integrated canary remain to be verified. Managed-shell `Wsl/E_ACCESSDENIED` is an access restriction and is not evidence of an owner WSL failure.

**Implementation:** Reuse the Codex permission-profile and `codex sandbox` integration. Windows keeps its existing MXC profile and canary. POSIX trials use a generated profile with host-root reads denied, only the current trial workspace writable, network disabled for agent-run commands, and legacy Landlock disabled so Codex uses its Linux Bubblewrap/seccomp sandbox. The trusted Codex client remains outside the command sandbox to use its existing subscription login and spawn the treatment MCP server; the treatment server's host-authorized workload access is not mounted into the agent workspace. Both A/B task prompts are identical and no Marginal skill is injected for this discovery pilot. The no-model canary must prove current-workspace write access and denial of every declared protected path under the same profile used by `codex exec` before a trial can be reserved.

**Current status and blockers:** The platform-aware Linux command/profile/canary path and focused regression tests are implemented in a separate worktree from the M13 checkout. Windows behavior is retained and unit tested. Linux behavior has only been exercised through simulated command construction and mocked canary tests in this Windows environment; it has not been verified on Ubuntu. No agent call, benchmark, MCP candidate execution, or model trial has run. Exact Linux integrated isolation, treatment server non-leakage, both key-variable absence in the launch process, included-allowance exhaustion behavior, and assurance against paid fallback remain execution blockers. No result from standalone Bubblewrap is a substitute for the actual Codex-profile canary.

**Owner verification:** On the Ubuntu checkout, synchronize the reviewed M14 patch/commit first. Run `uv run --locked pytest tests/unit/test_evaluation_isolation.py tests/unit/test_evaluation_conditions_workspace_codex.py tests/unit/test_evaluation_codex_provenance.py tests/unit/test_evaluation_harness_persistence.py -q`, `uv run --locked ruff check .`, `uv run --locked ruff format --check .`, and `uv run --locked mypy --strict src`. Run the no-model canary from the actual harness preflight with the dedicated profile, authorized M11 host config, and both A/B workspaces; verify denied reads to all evaluator, sealed holdout, Codex auth, retained evidence, and opposite-arm workspace targets plus successful current-workspace writes. Inspect only whether `OPENAI_API_KEY` and `CODEX_API_KEY` are present, never print values; require both absent. Confirm subscription-only auth, zero purchased-credit balance, reload disabled, and the stop-at-limit procedure in the exact launch environment. If the provider's zero-additional-spend behavior cannot be verified, stop; no trial is allowed. Do not run a workload benchmark during this gate.

**Acceptance gate:** Do not launch either approved trial until the owner verifies the exact approved workload and manifest, actual MCP tool schemas, both isolation arms, evaluator/holdout/auth/other-workspace denials, identical neutral task and budgets, randomized order recorded before execution, fresh database, exact client and model configuration, both API-key variables absent, and a credible $0.00 CAD subscription-only boundary with stop-on-exhaustion. After the authorized pair, stop for owner review; do not start the remaining five pairs, an adaptive arm, M8/M10, or M15. M14 remains in progress until the pilot is independently audited.

**Explicit limitations:** A green unit suite is not actual cross-language MCP evidence. A successful local compile is not evidence that the artifact is authorized. Compiler and platform coverage is conditional on real availability and explicit approval. If required independent artifacts are not approved, retain that blocker; do not bypass host authorization.

**Latest Ubuntu preflight and spending-gate audit (December 14, 2026):** On authoritative commit `83d178dc00813c8721fbd10aa136e38926a5860b`, the owner reports a clean tree, Codex CLI 0.177.4, successful Linux Bubblewrap/seccomp isolation canaries for both arms (18 protected paths denied each), discovery of all 13 MCP tools and four approved M11 transaction candidates, verified workload fingerprint, no compatible history, treatment `validate` disabled, and passing source/wheel builds. The preflight made zero model calls, candidate benchmarks, or optimization sessions. This supersedes the earlier failed integrated-canary report. These results do not include any actual A/B trials.

Official OpenAI usage documentation distinguishes ChatGPT-account Codex plan usage from separately billed API-key usage. Included allowance is consumed first; any available credits may then be used automatically, while turning off automatic reload only prevents automatic credit purchases. Codex may continue an active turn after an allowance threshold is reached. See [ChatGPT Work and Codex](https://help.openai.com/en/articles/20001275-chatgpt-work-and-codex), [Using Credits for Flexible Usage](https://help.openai.com/en/articles/12642688-using-credits-for-flexible-usage-in-chatgpt-personal-plans), and [Using Codex with your ChatGPT plan](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan). A conditional $0 additional-purchase boundary can be supported without deliberate exhaustion if the exact launch is ChatGPT-login-only, both API-key variables are absent, total spendable credits are zero, automatic reload is off, the account is not token-billed, and paid purchases/resets/upgrades/fallback are prohibited. These settings are not a programmatic monetary ceiling and do not promise immediate in-turn cancellation at the usage threshold. Keep the gate closed until the owner verifies the exact account/workspace billing mode and total applicable credit balance and approves an operator stop procedure; do not test by exhausting the allowance.

The owner's reported source/wheel builds and Linux preflight at this full commit are recorded. Managed-Windows checks are 418 passed, 8 skipped, 7 optional Optuna warnings; Ruff and strict mypy passed, but final-head Linux/Windows CI has not yet run. Prepare PR review and trigger both CI jobs after pushing this head. M14 remains in progress; M8/M10 remain deferred.

**M14 orchestration follow-up (December 14, 2026):** The owner-supplied complete Git bundle verified and imported to an isolated checkout at full Ubuntu HEAD `c9e00656799ca72195e02d7e9d5e2f9953b3eea2`. The Ubuntu cross-platform corrections and owner-reported Linux isolation evidence were preserved; the M13 worktree was not modified. Added `marginal-m14-pilot`, a no-model read-only MCP preflight, strict exact-policy loader, randomized single-pair scheduler through the existing harness, treatment-side `validate` withholding, trusted post-trial holdout validation, and hash-checked independent holdout separation. Regressions include a real stdio MCP server discovery test; it verifies the thirteen tool schemas and approved M11 workload without creating a session or executing candidates. Local managed-Windows verification on the changes: 44 focused tests passed; full suite 418 passed, 8 skipped, 7 optional Optuna warnings; Ruff check/format passed; strict mypy passed for 66 source files. These results do not establish Linux execution. The source/wheel build and installed-wheel smoke are unverified because the available environment lacked `build` and `pip`; fresh locked dependency setup was blocked by package-host DNS. Owner-reported Ubuntu tests/canary apply only to bundle HEAD, not these changes. No model call, trial, candidate benchmark, or database session was created. The hard $0.00 CAD gate is still closed: provider quota exhaustion and no-paid-fallback behavior cannot be established by editing a local flag, which the policy loader rejects as evidence. No trial is permitted until the exact-launch spend and isolation gates pass. Remote publication/CI are outstanding; M14 remains in progress, M8/M10 deferred, and no later pair or adaptive arm is authorized.

### M14 PR #34 review and post-merge CI — December 14, 2026

PR #34 was squash-merged to `main` as `71ad90e196b871826903576f5bf7b0e3a51d80e3` (parent `08ad74e005845f671387bff169490198397ee158`). Pre-merge push run #176 and PR run #177 attempt 2 passed on `513f726c38afe44f2c5e41a4531ff3ac5adb31e8`, with Ubuntu and Windows jobs green and no blocking review comments or unresolved threads.

Post-merge workflow run #178 (`49335151749`) is not green: Windows passed; Ubuntu failed in `test_local_session_persists_baseline_alternatives_control_and_recommendation` because 28 of 32 expected measurement rows persisted. Ubuntu Ruff lint, formatting, and mypy passed; pytest reported 425 passed, 1 failed, 7 warnings; package build and wheel smoke were skipped after pytest failed. The same test failure appeared in an earlier PR attempt. Five consecutive local Ubuntu reproductions passed and PR rerun #177 attempt 2 passed. Preserve all failures.

Source review identified a concrete first-poll race: `WorkerProcess.start()` launched the process-tree sampler asynchronously, while the first completed worker request immediately read its current sample. If that request beat the sampler's first poll, CPU/RSS were `None`; `to_domain_result` correctly omitted those rows and persistence stored exactly the remaining rows. A deterministic delayed-poll regression now verifies that sampler startup waits for its first poll, and the integration assertion reports the missing metric/input pairs rather than only a count. New aggregate evidence carries observed and expected sample counts, and Pareto excludes an objective with incomplete counts; a regression covers that rule. The historical CI logs did not retain a raw database or the full list of 28 rows; their truncated assertion output does not identify the exact four missing metric/input pairs, so none are inferred. The sampler still records sampled process-tree observations, not exact per-case operating-system accounting: CPU values are observed process CPU totals, and peak RSS is a polling high-water lower bound.

PR #35 (`https://github.com/Israelobuk/marginal-mcp/pull/35`) contains the focused correction at `bfacd4a2211bab499674297a6c47d6336d51566d`, based on merged main `71ad90e`. Push workflow run #179 (`49342487345`) and pull-request run #180 (`49343251002`) passed on Ubuntu and Windows. Run #180 records 427 passed tests on Ubuntu and 423 passed, 4 skipped on Windows; both jobs passed Ruff lint/format, strict mypy, package build, and installed-wheel smoke. No historical benchmark evidence changed. The CI failure remains preserved as evidence; M14 trials remain blocked by the unverified $0.00 CAD boundary. No agent trial or candidate benchmark ran. M8 and M10 remain deferred.

### M14 post-merge state and spend gate — December 14, 2026

PR #35 was squash-merged to `main` as `3eae5df6c2973f1b4e9daa1371cd19f1836e0616`, with prior main at `71ad90e196b871826903576f5bf7b0e3a51d80e3`. Post-merge workflow #183 (`49352182692`) passed: Ubuntu job `151876163947` reported 427 passed; Windows job `151876163321` reported 423 passed and 4 skipped. Ruff lint/format, strict mypy, builds, installed-wheel smoke, and Ubuntu MCP integration passed. This verifies the merged resource-sampling correction; sampled CPU and RSS remain observations, not exact OS accounting. Historical failure run #178 and its unrecoverable missing-row identities remain part of the record.

The M14 trial gate remains closed. Current OpenAI usage documentation says available credits may be used after included Codex allowance, automatic reload only disables automatic purchases, and an active turn may continue after the usage limit; it does not provide a provider-enforced monetary ceiling or immediate quota stop. See [Codex with ChatGPT plans](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan), [credits for flexible usage](https://help.openai.com/en/articles/12642688-using-credits-for-flexible-usage-in-chatgpt-personal-plans), and [usage limits](https://help.openai.com/en/articles/20001625-understanding-chatgpt-and-codex-usage-limits). Account settings are not proof that the exact Ubuntu launch has no spendable credits or that an active run will stop immediately. Do not redeem resets, exhaust allowance, buy credits, or launch trials.

The merged `marginal-m14-pilot` command is preflight-only. The current runner has no runnable actual-pair CLI; its policy loader rejects a claimed local zero-spend verification, and quota detection is evaluated only after Codex returns. Do not invent or use a trial command. Resolve the execution gate and review runner stop behavior before any separately authorized trial.

Managed Windows could not access WSL (`Wsl/E_ACCESSDENIED`); this is not evidence of an Ubuntu failure. On Ubuntu, preserve any dirty work and stop before synchronization if the checkout is not clean:

```sh
cd /home/isobu/src/marginal-m14
test "$(git branch --show-current)" = milestone/m14-codex-pilot || exit 1
git status --short --branch
test -z "$(git status --porcelain)" || { echo 'Working tree is not clean; preserve and review changes before continuing.'; exit 1; }
git fetch origin main
git merge --no-edit origin/main
git merge-base --is-ancestor 3eae5df6c2973f1b4e9daa1371cd19f1836e0616 HEAD
git rev-parse HEAD
git status --short --branch
```

After synchronization, the existing no-model preflight (not an experiment) is:

```sh
cd /home/isobu/src/marginal-m14
uv run --locked marginal-m14-pilot --policy evaluation/configs/m14-codex-pilot.toml --repository /home/isobu/src/marginal-m14 --host-config /home/isobu/.config/marginal/config-m14.toml --codex-executable "$(command -v codex)"
```

It does not resolve billing enforcement and does not authorize an agent run. No actual M14 trial, model call, or new benchmark was launched. M14 remains in progress; M8 and M10 remain deferred.

### M14 execution decision — December 14, 2026

**Decision B: defer M14 agent execution.** Subscription-only authentication and account controls are useful, but they are not a provider-enforced spend ceiling. OpenAI documents that eligible credits may be used after included limits and that an active turn may continue after a usage limit. Account configuration must also ensure that no reset, credit, paid fallback, or API-billed route can be used. The current evidence does not establish both a zero-additional-spend boundary for the exact launch and immediate termination at a live exhaustion signal. `run_codex` drains output on reader threads but returns the buffered trace only after process exit; the harness recognizes quota errors afterward. Do not weaken the fail-closed policy or run a trial. No new execution plumbing is warranted while the boundary cannot be demonstrated. M14 stays deferred; M8 and M10 remain deferred.
