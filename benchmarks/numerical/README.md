# Numerical integration workload

This protocol-v1 workload compares midpoint quadrature implementations for
`integral_a^b sin(x) dx`. Inputs vary both the interval and the number of
subintervals. The reference value is the analytic antiderivative
`cos(a) - cos(b)`, and the evaluator permits at most `5e-6` absolute error.

The baseline uses a scalar midpoint loop with ordinary summation. The
alternatives use compensated scalar summation, chunked NumPy vectorization, and
the composite trapezoid rule. Each candidate is a separately pinned artifact;
they use the same JSON input and are judged by the same numeric tolerance.
Optimization and holdout intervals and resolutions are generated from
different fixed seeds. The seed is recorded in both each case ID and the
manifest; candidate calculations themselves are deterministic.

The manifest measures function and worker-process latency in milliseconds,
intervals per second in both timing scopes, sampled peak RSS in bytes, and CPU
time in seconds. Throughput uses the declared subinterval count for each case.
The tolerance is an evaluator quality constraint, not a claim of exact
arithmetic. The Python adapter samples resources but does not enforce OS-level
CPU or memory caps. Repetitions are intended for paired candidate comparison;
they are not sufficient for reliable P99 estimates.

The vectorized candidate pins `numpy==2.5.5` in `requirements.txt`, matching
the repository lockfile; this file is included in the dependency fingerprint.

`generate_data.py` deterministically writes the two JSON splits. It does not
import candidate modules or run benchmarks. Before execution, review every
candidate and generated input, then prepare the draft manifest and request
explicit host approval through Marginal. This checked-in draft is not an
approval token and the candidates have not been benchmarked here.

## Reproduce inputs

```powershell
uv run --locked python benchmarks/numerical/generate_data.py
```

After separate human review and approval, run the workload only through
Marginal's discovery, session, benchmark, comparison, optimization, independent
holdout validation, and persisted-evidence tools. Do not treat standalone
timing as MCP integration evidence.
