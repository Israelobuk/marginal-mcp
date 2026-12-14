# M13 C++ sorting study status

This directory records the study design and pre-execution state. No C++ sorting session or candidate invocation has been performed by Codex, because live host approval for the prepared manifest has not yet been verified. Do not treat these files or green adapter-fixture CI as empirical workload evidence.

## Owner-pinned workload

- Workload ID: `m13-int64-sorting-cpp-v1`
- Manifest: `/home/isobu/src/marginal-mcp/benchmarks/algorithms/m13_sorting/m13-int64-sorting-cpp-v1.manifest.json`
- Prepared manifest SHA-256: `c72e28ffae69890dde38762793035df26c5245b570e42a2585b1c43f95f652c6`
- C++ compiler `/usr/bin/x86_64-linux-gnu-g++-13`, version `x86_64-linux-gnu-g++-13 (Ubuntu 13.3.0-6ubuntu2~24.04.2) 13.3.0`, target `x86_64-linux-gnu`, SHA-256 `ad9c7cecc1abde5f9da20189dad25b53bf0ff1c6abd7cfed5545455bbd7b1fc7`
- C++ source `sort.cpp` SHA-256 `3417c9063ece11fbdd83d0349a22425a39ced3587028b605250d900b01b31a82`
- Actual MCP approval: **not verified**

The candidate set is Python, NumPy, C qsort, C++ qsort, Rust stable, Rust unstable, and incorrect reverse. The C++ candidate uses `qsort` through the shared ABI. This verifies C++ execution compatibility, not idiomatic `std::sort` performance. Exact Ubuntu preflight and conditional execution commands are in the [approval packet](../../../benchmarks/algorithms/m13_sorting/cpp-approval-packet.md).

Source inspection found that all six signed-int64 boundary case entries reuse input vectors byte-for-byte across optimization and holdout: three distinct boundary vectors are each repeated twice. The other 24 holdout entries use distinct inputs from optimization. The runner records the overlap. Boundary holdout outcomes therefore count as repeated correctness checks and must not be interpreted as independent generalization evidence.

## Planned evidence (not yet observed)

The runner is designed for 14 exhaustive optimization experiments (two 30-case seed blocks with candidate order reversed) and six 30-case holdouts for valid candidates. Both splits include signed-int64 boundary cases. It records paired MCP comparisons and reconstructs a separate four-objective frontier per seed group, checkpoints each call, exports the configured raw database, retains compiler/build/runtime details, and verifies IDs/recommendation from a new MCP server process. The 24-trial cap reserves four retry slots; the 1,800-second runtime ceiling gives 90 seconds per 20 planned trials on average.

No empirical result, performance ranking, Pareto winner, build provenance record, or holdout result is claimed yet. Preserve future failed, incorrect, negative, mixed, and inconclusive results.

The separate Rust fresh-server persistence audit also remains outstanding; see the Rust evidence's owner-run audit instructions. M13 remains in progress; M8 and M10 remain deferred; do not begin M14.
