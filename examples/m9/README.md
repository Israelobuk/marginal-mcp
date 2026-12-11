# M9 local workload examples

These examples use the same approved Python execution adapter and benchmark
engine. The manifests pin local candidate and dataset files; preparation does
not execute them or authorize them.

| Directory | Workload | Correctness contract |
|---|---|---|
| `algorithms/` | Built-in sort versus merge sort | Exact sorted output |
| `ml/` | Logistic probability threshold versus equivalent logit threshold | Classification accuracy and exact expected labels |
| `database/` | SQLite aggregate query with versus without a region index | Exact aggregate output |

The classification workload declares 32 repetitions so one run covers each
case in its 32-case optimization split. Its approved maximum is 64; the recorded
optimization comparison used 64 repetitions to obtain two complete quality
blocks. Holdout validation uses the manifest default and its separate 16-case
split. Quality scores describe these fixed fixtures and do not estimate
generalization to future data.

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

## Measured local demonstrations

All three workloads completed through the installed Marginal MCP in Codex,
starting from fresh project initialization and non-executing preparation. A
human reviewed and approved each exact manifest before execution. Results below
were measured on Windows 11, CPython 3.12.13. They are local fixture results,
not portable performance claims. Python execution has a 30-second experiment
timeout, but no OS-level CPU or memory cap; sampled resource values are
measurements, not enforcement. At these repetition counts, P95/P99 tails are
unreliable.

| Workload | Optimization result | Independent holdout | Correctness and uncertainty |
|---|---|---|---|
| Sort | Built-in sort: 0.02175 ms function latency; merge sort: 0.36015 ms. Both peak RSS estimates were about 30.6 MB. | Selected built-in sort: 0.02025 ms; 30,601,216 bytes peak RSS. | Both candidates passed exact output checks. Eight repetitions; P95/P99 tails are unreliable. |
| Classification | `probability_threshold`: 0.0017 ms; `logit_threshold`: 0.0011 ms. Both accuracy estimates were 1.0 with reported 95% intervals [1.0, 1.0]; peak RSS about 30.6 MB. | `logit_threshold`: 0.0011 ms; accuracy 1.0; 30,633,984 bytes peak RSS. | Both passed correctness and the explicit accuracy >= 1.0 fixture constraint. The paired 95% interval for `logit_threshold` minus baseline latency was [−0.000623, −0.000363] ms. Accuracy intervals use two repeated quality blocks on the fixed fixture and do not estimate out-of-sample generalization. |
| SQLite aggregate | Table scan: 0.36055 ms; region index: 0.33745 ms. Peak RSS: 31,801,344 and 32,632,832 bytes, respectively. | Selected region index: 0.37905 ms; 32,481,280 bytes peak RSS. | All trials passed exact result equivalence. Eight repetitions; P95/P99 tails are unreliable. |

The classification session used the approved maximum of 64 repetitions for
optimization (two full passes over the fixed 32-case split) and the default 32
for validation (two full passes over the 16-case holdout). The exact confidence
interval reflects the repeated fixed fixture blocks; it is not evidence about
future unseen examples. Full experiment IDs, session IDs, and budgets are
recorded in [the results log](../../docs/results.md#m9-general-purpose-workloads).
