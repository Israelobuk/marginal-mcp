# MCP API

Start the local stdio server with `marginal serve --config <host-config.toml>`. If `--config` is omitted, Marginal uses the current user's platform configuration path described in [plugin installation](plugin-installation.md). The host config selects the database, approved workspace roots, and content-hash-pinned manifests. The server refuses to start when configuration or approved manifests are invalid.

All IDs below are UUIDs except the host-configured workload and implementation references. Inputs are strict: unknown fields are rejected. Domain errors use a stable bracketed code in the tool error text. In particular, `NOT_APPROVED`, `INVALID_ARGUMENT`, `BUDGET_EXHAUSTED`, `INCOMPATIBLE_EVIDENCE`, and `ARTIFACT_CHANGED` do not start an unapproved benchmark. The MCP interface cannot grant approval or accept caller-supplied code, shell commands, evaluator definitions, or artifact paths.

| Tool | Inputs | Result | Side effects and approval |
| --- | --- | --- | --- |
| `create_session` | Name, configured workload ID, objectives and units, positive trial/runtime budget; optional constraints and lexicographic selection policy | Session ID, approved metrics and initial budget | Persists session and workload. Workload must be in host config. |
| `register_candidate` | Session ID, implementation reference, optional JSON configuration, optional baseline flag | Candidate ID, pinned content hash, approval and baseline state | Persists a candidate only after checking its ID and configuration against the pinned manifest and verifying artifact hashes. |
| `benchmark` | Session/candidate IDs, unique request ID, optional permitted repetitions and seed | Experiment ID, execution/correctness status, metrics, warnings and budget | Executes only the approved candidate on the optimization split; reserves and settles durable budget. Cancellation and timeout terminate the worker process tree and retain the charge. |
| `compare` | Session ID, two or more candidate IDs, optional completed experiment IDs | Compatible evidence IDs, metric estimates/intervals, exclusions and warnings | Reads persisted completed evidence only; it does not execute code. |
| `optimize` | Session ID, optional lexicographic metric policy | Estimated frontier, selected candidate if justified, infeasible/indeterminate cases, evidence IDs and warnings | Persists the latest recommendation. It does not execute candidate code. |
| `suggest_experiment` | Session ID | Deterministic next candidate, rationale, remaining budget or stop reason | Reads current evidence and budget. It does not execute code. |
| `validate` | Session/candidate IDs and unique request ID | Holdout experiment ID, execution/correctness/validation status, metrics and budget | Executes a fresh host-approved validation trial on the independent holdout split; reserves and settles durable budget. No caller-supplied split, seed, repetitions or runtime. |
| `get_session` | Session ID, optional opaque cursor and page size from 1 to 100 | Session, budget, paginated candidates/experiments, latest recommendation and next cursor | Reads persisted state. Cursor tokens are bound to their session. |

Tool outputs are returned as MCP structured JSON content. The current output schemas describe a JSON object rather than constraining every response field; callers should use the documented response keys and tolerate additive fields. Input schemas are generated from typed Pydantic contracts.

The stdio integration test starts the installed package entry point, initializes a real MCP client session, discovers all eight tools, and completes an approved fixture workflow. Client-specific plugin invocation must still be tested in a fresh installed client before claiming that surface is supported; current tested and untested surfaces are listed in [plugin installation](plugin-installation.md).
