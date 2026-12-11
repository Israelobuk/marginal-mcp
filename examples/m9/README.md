# M9 local workload examples

These examples use the same approved Python execution adapter and benchmark
engine. The manifests pin local candidate and dataset files; preparation does
not execute them or authorize them.

| Directory | Workload | Correctness contract |
|---|---|---|
| `algorithms/` | Built-in sort versus merge sort | Exact sorted output |
| `ml/` | Logistic probability threshold versus equivalent logit threshold | Classification accuracy and exact expected labels |
| `database/` | SQLite aggregate query with versus without a region index | Exact aggregate output |

Each directory contains a draft and a prepared protocol-v1 manifest. To start a
new local project, run these commands from that directory. Skip `init` when
`.marginal/config.toml` already exists; `init` deliberately does not overwrite it.
The algorithms directory includes an empty, unapproved `.marginal/config.toml`
created by `marginal init`; the other example directories do not.

```powershell
marginal init
marginal doctor --config .marginal/config.toml
marginal workloads --config .marginal/config.toml
```

Then review the prepared manifest and all pinned files before explicitly
approving it as the host:

```powershell
marginal approve m9-sort-local-v1.manifest.json --config .marginal/config.toml
```

Use the corresponding manifest filename in the `ml/` and `database/`
directories. Approval asks for the exact `APPROVE <workload_id>` phrase and
adds the manifest hash to the local host configuration. No candidate is run by
`init`, `prepare`, or discovery. After approval, use the installed Marginal
skill or MCP client to create a session, benchmark candidates, optimize, and
independently validate the selected candidate.

No benchmark results are included yet. They must be measured after a human host
reviews and approves the relevant prepared workload; do not treat preparation
or the example data as performance evidence.
