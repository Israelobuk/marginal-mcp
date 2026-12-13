# M11 sorting scalability workload

This protocol-v1 workload compares Python's built-in stable sort (baseline),
recursive merge sort, heap sort, and NumPy sort on seeded integer arrays of
256, 8,192, and 65,536 values. A deliberately incorrect reverse-order control
is included to confirm that the exact evaluator rejects invalid output. Each
split includes random and duplicate-heavy input families. Optimization and
holdout data use separate seeds.

Function and process latency are measured in milliseconds; the workload also
persists items per second for each timing scope from the declared input length.
Peak RSS and CPU seconds are sampled resource measurements. Exact output
equality is the correctness constraint. The host should set an explicit session
objective and any feasible resource limits using those units. The Python
adapter samples CPU and memory but does not enforce OS-level caps. At the
planned repetition count, P99 is not reliable.

The NumPy candidate pins `numpy==2.5.5` in `requirements.txt`; this matches the
repository lockfile and is included in the prepared dependency fingerprint.

The generator uses only the standard library and does not import or execute
the candidate modules:

```powershell
uv run --locked python benchmarks/algorithms/m11_sorting/generate_data.py
```

Prepare the draft with Marginal, inspect every pinned file and digest, then
obtain explicit host approval. Candidate execution and all result claims must
go through Marginal's MCP discovery, session, benchmark, comparison, Pareto
optimization, independent holdout validation, and evidence retrieval workflow.
