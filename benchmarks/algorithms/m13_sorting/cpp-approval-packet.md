# M13 C++ sorting approval packet

Workload ID: `m13-int64-sorting-cpp-v1`
Status: **draft; must be pinned on the owner host, reviewed, and separately approved**
Draft: [`manifest-cpp-draft.json`](manifest-cpp-draft.json)
C++ ABI source: [`sort.cpp`](sort.cpp)

This workload has its own ID and approval digest. It preserves the existing approved C and Rust workload manifests, their sources, the host's DuckDB database, and all retained evidence. It covers equivalent Python, NumPy, C, C++, Rust stable, Rust unstable, and incorrect-control candidates on the two 30-case signed-int64 cohorts already used in the Rust study. Reusing source and data files in this new manifest does not reuse prior approval: the owner must inspect and separately approve this complete new manifest.

The C++ candidate is qsort-based and exports the same three protocol-v1 C ABI symbols. It compiles only as a fixed C++20 shared object through the existing native worker; the C++ adapter reuses the bounded worker lifecycle, JSON protocol, deadline, resource sampling, build accounting, persistence, statistics, optimizer, and holdout path. It uses no Cargo, package manager, build script, downloaded dependency, arbitrary linker input, or caller-provided compiler arguments. Its allowlisted build flags are exactly `-std=c++20 -O2 -Wall -Wextra`; Marginal adds `-fPIC -shared`.

The owner supplied that Ubuntu has G++ 13.3.0 installed, but this Windows Codex process cannot read the WSL compiler binary. The executable path, exact `--version` line, `-dumpmachine` target, and binary SHA-256 therefore must be taken from that actual Linux checkout; the helper below fills these values from the installed compiler and produces a reviewable pinned draft. It rejects a non-Linux/non-x86_64 host or a version other than GCC 13.3.0. It does not build or execute candidate code.

## Pin and review on Ubuntu

Run in the actual owner checkout:

```bash
cd /home/isobu/src/marginal-mcp
uv run --locked python benchmarks/algorithms/m13_sorting/prepare_cpp_manifest.py

cat benchmarks/algorithms/m13_sorting/manifest-cpp-generated.json
sha256sum benchmarks/algorithms/m13_sorting/sort.cpp
```

Inspect the printed canonical compiler path, exact version line, binary digest, and target. Review the generated file's candidate fingerprints, source paths, signed-int64 data hashes, flags, limits, split, repetitions, compiler identity and distinct workload ID. The helper only writes `manifest-cpp-generated.json` and does not change any existing approved manifest.

Prepare the pinned host manifest and inspect every digest:

```bash
uv run --locked marginal prepare \
  benchmarks/algorithms/m13_sorting/manifest-cpp-generated.json \
  --project-root benchmarks/algorithms/m13_sorting \
  --output benchmarks/algorithms/m13_sorting/m13-int64-sorting-cpp-v1.manifest.json

MANIFEST=benchmarks/algorithms/m13_sorting/m13-int64-sorting-cpp-v1.manifest.json
sha256sum "$MANIFEST"
uv run --locked marginal workloads --config /home/isobu/.config/marginal/config.toml
uv run --locked marginal doctor --config /home/isobu/.config/marginal/config.toml
```

The existing host configuration must already cover this checkout and preserve both approved Linux entries and `/home/isobu/.local/share/marginal/marginal.duckdb`. Do not replace the configuration or database. If the new C++ manifest is not listed in `workspace_roots`, stop; the owner may add the checkout root while preserving all current settings.

`marginal prepare` is inspection only. The explicit owner approval is a separate action after reviewing the exact generated manifest digest and all pins:

```bash
uv run --locked marginal approve "$MANIFEST" \
  --config /home/isobu/.config/marginal/config.toml
```

Do not execute any C++ candidate before the owner has reviewed and approved that exact generated manifest. A source, dataset, compiler, target, or flag change requires a new digest and a separate approval.

## MCP verification and execution boundary

After separate approval, actual MCP discovery must report `cpp-native` and the exact `g++` compiler fingerprint match. `tests/integration/test_cpp_mcp_execution.py` exercises the real server, compiler discovery, native ABI, successful build provenance, and a retained compile failure on Linux CI; it is reliability coverage only and is not host approval or empirical workload evidence. The approved sorting workload must then run through the configured Linux Marginal MCP server with Python as baseline, exhaustive candidate evaluation, both approved optimization seeds/orderings, exact holdout, and a fresh-server persisted-session readback. Preserve every failure and inconclusive outcome. The study runner must export raw database rows and paired case-level evidence.

C++ function latency will cover input JSON parsing, native allocation, sorting, and output serialization inside the C ABI call. It does not isolate `qsort`. Process latency includes worker protocol and IPC. Build duration is separate from function latency and included in experiment runtime. CPU and peak RSS remain sampled observations, not hard limits.

M8 and M10 remain deferred. M13 remains in progress. Do not begin M14.
