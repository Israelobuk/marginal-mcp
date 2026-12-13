# Workload authoring

Marginal's workload contract is domain-neutral. A workload defines JSON inputs, expected outputs, candidate entry points, an evaluator, measurement names and units, and approved data splits. The shared engine handles pinned artifacts, repeated execution, correctness/quality measurements, statistical comparisons, resource constraints, recommendations and holdout validation. A database query, model inference path, RAG pipeline, algorithm or software service can use the same contract when its inputs and outputs can be represented as bounded JSON values.

## Authoring sequence

1. Put candidate Python modules and JSON dataset files in one workload directory. Each candidate module exposes `setup(configuration)`, `execute(state, input_value)`, and `teardown(state)` functions. `execute` returns a JSON-compatible result.
2. Create a protocol-v1 JSON specification. Candidate and dataset references are relative to the workload directory. Include optimization and independent holdout splits and declare metric units.
3. Run `marginal prepare spec.json --project-root WORKLOAD_DIR`. This validates and fingerprints referenced files without importing or executing them. It writes a prepared manifest in the project root.
4. Review every referenced file and the generated manifest, then use `marginal approve` for explicit host approval. The host pins the manifest digest in its config.
5. Discover the approved workload and its candidates, then use MCP to create a session and run the benchmark workflow.

## Minimal specification shape

This is a structural example. Replace the names and paths with files you have reviewed; it is not an approval token.

```json
{
  "protocol_version": 1,
  "workload_id": "query-plan-v1",
  "description": "Compare two query implementations on fixed JSON cases",
  "adapter": "python",
  "candidates": {
    "baseline": ["baseline.py"],
    "indexed": ["indexed.py"]
  },
  "entrypoints": {
    "baseline": "baseline.py:execute",
    "indexed": "indexed.py:execute"
  },
  "data": ["optimization.json", "holdout.json"],
  "splits": {
    "optimization": "optimization.json",
    "holdout": "holdout.json"
  },
  "configurations": {},
  "warmups": 2,
  "repetitions": 20,
  "max_repetitions": 100,
  "resource_limits": {"max_runtime_seconds": 30.0},
  "seed": 42,
  "evaluator": {"type": "exact"},
  "throughput": {"unit": "rows"},
  "metrics": {
    "function_latency_ms": "ms",
    "process_latency_ms": "ms",
    "function_throughput_per_second": "rows/s",
    "process_throughput_per_second": "rows/s",
    "peak_rss_bytes": "bytes",
    "cpu_seconds": "s"
  }
}
```

Each split is a non-empty JSON array of records with `id`, `input`, and `expected` fields. IDs must be unique within a split. If `throughput` is declared, every row also requires a positive finite numeric `work_units` count. The `unit` names what one count represents (for example, rows, events, or requests); Marginal computes each requested throughput metric as work units divided by the corresponding measured function or process interval. These measurements are persisted with the same scope and sample identity as latency, so they can be compared or named as optimization objectives. Omit the throughput declaration and row field when there is no defensible work count. Keep the holdout independent from the optimization data; validation never accepts a caller-selected split. `marginal prepare` fills missing candidate/data/dependency hashes and verifies any hashes supplied. Artifacts and datasets must be regular files, at most 64 MiB each, and stay within the project root after resolving symlinks.

`configurations` maps candidate references to parameter names and finite approved values. MCP can select only configurations represented by that manifest. `resource_limits.max_runtime_seconds`, when present, caps each benchmark or validation experiment in addition to the session-wide budget. On the Python backend, CPU seconds and peak RSS are sampled consumption; they are not enforced CPU or memory limits. A host-selected Docker backend applies the separately displayed host-owned image and container limits.

## Different domains, same engine

- **Database:** JSON query inputs and expected result sets; compare latency and memory while exact output equality protects semantics.
- **Classification or ranking:** JSON examples and expected labels; measure a supported classification quality metric alongside runtime.
- **Regression or forecasting:** finite numeric expected values; measure an approved error metric while constraining runtime or memory.
- **RAG or workflow:** represent a fixed retrieval/task case as JSON and define an evaluator that measures an available quality outcome. Include all fixed dependencies and data in the reviewed workload.

The engine does not assume a domain just because a workload has domain-specific names. The manifest must explicitly define what counts as correct or high quality, which metrics matter, their units and which constraints apply.

## Candidate contract

Candidate code runs in a separate local Python worker from an approved immutable snapshot. The worker uses the `setup` / `execute` / `teardown` lifecycle, accepts and returns strict bounded JSON frames, and measures function latency around `execute`. The default Python adapter is a subprocess, not an operating-system sandbox. Only approve code and dependencies you trust. See [security](security.md).
