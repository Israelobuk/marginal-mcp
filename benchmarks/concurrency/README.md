# Concurrent shard aggregation workload

This protocol-v1 workload compares a serial baseline with a bounded thread
pool for independent deterministic shard aggregation. The optimization and
holdout splits each contain four cases with 8, 16, 32, and 64 shards. Each
shard contains 512, 2,048, or 4,096 seeded integers, so total input grows from
4,096 to 262,144 values per case. The output is one exact integer score per
shard, `sum(x*x + x % 7 for x in shard)`.

The baseline is `serial`. The `thread_pool` candidate exposes worker counts
2, 4, and 8 and batch sizes 1, 4, and 8 through the approved configuration
grid. These are nine concrete scheduling configurations, all using a fixed
thread pool that is created once per experiment and closed during teardown.
The candidates use only the Python standard library.

Marginal measures `function_latency_ms` and `process_latency_ms` (milliseconds),
values per second in both timing scopes based on each case's total input size,
sampled `peak_rss_bytes`, and sampled `cpu_seconds`. The declared per-experiment runtime limit is 20
seconds. Exact result equality is the correctness constraint. Repetitions and
seed are fixed in the draft manifest; warmups are two and the default is 24
observations. These counts support aggregate comparisons, not reliable P99
tail claims. Throughput is a first-class persisted metric and can be selected
as an objective or compared through the shared metric interfaces. The approved
M11 manifest was run through the actual MCP server across all four sizes and
all nine thread-pool configurations. The global frontier retained the serial
baseline and eight thread-pool points; no unique configuration was selected.
At 4,096 values every thread-pool point was slower than serial. Some points
were faster at 32,768 and 131,072, but only one independent case exists per
size, so the repeated-call confidence intervals cannot establish a crossover.
At 262,144 values the best latency point was only 0.2% faster, also
inconclusive across cases. See [measured results](../../docs/results.md#m11-cross-domain-benchmark-status).

## Reproduce the inputs

From the repository root, run:

```powershell
uv run --locked python benchmarks/concurrency/generate_data.py
```

The generator uses independent deterministic seeds (11721 for optimization,
11722 for holdout). It writes compact JSON records and never imports or runs a
candidate.

## Host approval and MCP workflow

`manifest.json` is a **draft**, not an approved manifest. Generate the data,
prepare the manifest with `marginal prepare`, inspect the generated manifest
and every pinned file, then obtain explicit host approval with `marginal
approve`. Only after approval should a deterministic MCP client discover this
workload, create a session, benchmark the serial and thread-pool
configurations, compare and construct the feasible Pareto frontier, optimize,
validate the selected candidate on holdout, and retrieve persisted evidence.
Do not approve automatically generated candidate code without human review.

## Scope and limitations

The workload is a local CPU aggregation task intended to expose scheduling
overhead, worker-count effects, and input-size crossovers. CPython's GIL can
make threads slower for this CPU-bound computation; a neutral or unfavorable
thread-pool result is valid evidence. The workload does not simulate remote
I/O or claim a general concurrent-server speedup. The Python adapter's CPU and
memory observations are measurements, not enforced ceilings; only the
per-experiment wall-clock timeout is enforced by the existing contract.
