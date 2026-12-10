# Sorting benchmark (`sort-v1`)

This deterministic workload compares Python's native sort, a second in-place
implementation, merge sort, a NumPy conversion-based candidate, and a deliberately
incorrect candidate. Inputs include empty, singleton, duplicate and signed integer
arrays. The optimization and holdout data are generated independently with seeds 42
and 947; the checked-in JSON and manifest hashes are the approved artifacts.

## Reproduction

Install the locked project environment with `uv sync --locked --group dev`. Configure
a host-owned Marginal config using `configs/example.toml` as a template. Keep its
database outside the repository and approve the exact `sort-v1` manifest hash. Then
explicitly invoke the installed Marginal plugin and request the sequence in
`skills/marginal/references/workflow.md`: create a session, register the four correct
candidates and the incorrect control, benchmark the optimization split with seed 42,
compare, optimize with the declared objective, validate the selected candidate on the
independent holdout, and retrieve the session. Do not run unreviewed candidates or
change the pinned files without regenerating hashes and reapproving them.

The pinned policy uses two in-worker warmups and eight measured repetitions. The
optimization inputs are shared across candidates and paired by input ID. Function
latency covers the worker invocation; process latency includes process startup and
teardown; CPU and peak RSS cover the worker process tree. The correctness oracle is
independent of candidate code and requires exact sorted output.

## Limits

Eight observations are enough for a compact functional demonstration, not reliable
P95/P99 tail estimates. The reported timings are local measurements for the recorded
environment and are not portable speedup claims. See [the measured results](../../docs/results.md)
for the actual acceptance run, experiment IDs, uncertainty intervals and environment.
