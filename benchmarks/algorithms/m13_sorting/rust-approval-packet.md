# M13 Rust cross-language sorting approval packet

Workload ID: `m13-int64-sorting-rust-v1`
Status: **owner-prepared, explicitly approved, and executed through actual Marginal MCP**
Draft: [`manifest-rust-draft.json`](manifest-rust-draft.json)

This workload has a new ID and separate manifest. It did not modify the approved C workload, the C study session, or the host's existing database. It includes equivalent Python, NumPy, C, and Rust sorting implementations under one exact signed-int64 correctness contract. The owner prepared and explicitly approved the final manifest on Ubuntu before execution. The completed raw audit and fresh-server persistence verification are retained in `docs/evidence/m13-rust-sorting-2026-12-13/`.

## Exact Rust toolchain supplied by the owner

| Field | Pinned value |
| --- | --- |
| Rust compiler executable | `/home/isobu/.rustup/toolchains/stable-x86_64-unknown-linux-gnu/bin/rustc` |
| `rustc --version` | `rustc 1.100.1 (20ddd0171 2026-11-25)` |
| Compiler SHA-256 | `4b5fa0c9e8728ad557ac46724cfeee63b8e5849dd3c3e93f9f21ff32967730df` |
| `rustc -vV` host | `x86_64-unknown-linux-gnu` |
| LLVM | `23.1.5` |
| Cargo | `1.100.1` (informational; not invoked by the adapter) |
| Architecture / OS | `x86_64` / Linux |
| Crate type / flags | `cdylib`; `--edition=2021 -Copt-level=2 -Cpanic=abort` |

The adapter invokes the canonical approved `compiler_path` directly. It does not search `PATH` for `rustc` or invoke Cargo. This matters when `~/.cargo/bin/rustc` is a Rustup proxy whose resolved target is the `rustup` executable. Before approval, verify that the pinned path is an executable regular `rustc` binary, resolves to itself, and has the hash/version/host shown above. A proxy path or different compiler must fail closed. Discovery reports a matching fingerprint from that exact path; before every build the adapter checks the exact path, SHA-256, version line, and compiler host triple.

The corresponding C comparator uses the previously approved Linux compiler fingerprint: `cc` must resolve to `/usr/bin/x86_64-linux-gnu-gcc-13`, version `x86_64-linux-gnu-gcc-13 (Ubuntu 13.3.0-6ubuntu2~24.04.2) 13.3.0`, SHA-256 `d32b775cee11c3940d0ae8ca0cac87a0ff7d0506792b036100172134e8c0337c`, target architecture `x86_64`, Linux. This is a new manifest requiring owner review; prior C approval does not approve the changed workload.

## Candidates and workload contract

| Candidate | Implementation | Artifact |
| --- | --- | --- |
| `python-sort` | Python built-in sort; baseline | `python_sort.py` |
| `numpy-sort` | NumPy signed-int64 sort | `numpy_sort.py` |
| `c-qsort` | C standard-library `qsort` | `sort.c` |
| `rust-sort-stable` | Rust `slice::sort()` | `rust_sort.rs`, `stable=true` |
| `rust-sort-unstable` | Rust `slice::sort_unstable()` | `rust_sort.rs`, `stable=false` |
| `incorrect-reverse` | Incorrect descending output; negative control | `incorrect_reverse.py` |

Both Rust configurations use the same reviewed source and fixed ABI, differing only in the approved boolean configuration. Rust uses only the standard library. No Cargo command, dependency download, build script, linker script, user-supplied command, or arbitrary library is used. The compiler receives a fixed argument vector and emits `candidate.so` as a `cdylib`.

Optimization and holdout each contain 30 pinned input cases: the original 15 signed-int64 cases plus a second, independently seeded 15-case cohort. Both include sizes 32, 4,096, and 65,536; random int64, duplicates, already-sorted, reverse-sorted, and signed-int64 boundary families. The added optimization cohort uses data seed `20261215`; the added holdout cohort uses `20261216`. The data files are new artifacts; the existing C study's datasets remain unchanged. The approved `repetitions=30` covers each pinned case once for each optimization block and for each holdout validation. Two optimization blocks use seeds `20261213` and `20261214` and reverse candidate order in the second block to expose coarse order/drift effects. This is not a full randomized crossover, so order and machine variability remain limitations.

The shared exact evaluator checks the full sorted array. Throughput is derived by the shared engine from pinned `work_units` and raw function/process latency. Four objectives are function latency, process latency, sampled CPU seconds, and sampled peak RSS. CPU/RSS are observations, not caps. The negative control is registered and its failure retained; failed correctness excludes it from feasible optimization results.

Function latency includes input JSON decoding, allocation, sorting, and output JSON serialization inside the complete native ABI call for C and Rust. It is not isolated qsort or Rust sort execution time. Python and NumPy also include their candidate-side parsing/allocation/serialization boundary. Process latency includes protocol framing, IPC, and worker request handling. These results compare complete implementation paths, not language alone; runtime, allocator, algorithm, and serialization costs cannot be separately attributed from these measurements.

The shared worker lifecycle records compile duration separately from function latency, charges it in experiment runtime, and persists compiler/build configuration, source/dependency fingerprints, artifact digest, and build provenance. Compiler/build errors, worker crashes, panics under `panic=abort`, timeouts, nonzero ABI returns, oversized or malformed JSON output are retained as structured failure/timeout evidence. No independent Rust optimizer or statistical engine is introduced.

## Review checklist and exact owner commands

Run these commands in the actual Linux checkout, preserving the existing host config and experimental database. They only inspect the installed toolchains and prepare the new manifest until the explicit `approve` step.

```bash
cd /home/isobu/src/marginal-mcp

RUSTC=/home/isobu/.rustup/toolchains/stable-x86_64-unknown-linux-gnu/bin/rustc
test -x "$RUSTC"
test -f "$RUSTC"
test "$(readlink -f "$RUSTC")" = "$RUSTC"
test "$(basename "$RUSTC")" = rustc
printf 'PATH rustc entry: %s\n' "$(command -v rustc)"
printf 'PATH rustc target: %s\n' "$(readlink -f "$(command -v rustc)")"
printf 'Pinned compiler: %s\n' "$RUSTC"
"$RUSTC" --version
"$RUSTC" -vV
sha256sum "$RUSTC"
uname -m
cat /etc/os-release

CC_REAL="$(readlink -f "$(command -v cc)")"
printf 'C compiler: %s\n' "$CC_REAL"
"$CC_REAL" --version | head -n 1
sha256sum "$CC_REAL"
"$RUSTC" --version | grep -Fx 'rustc 1.100.1 (20ddd0171 2026-11-25)'
"$RUSTC" -vV | grep -Fx 'host: x86_64-unknown-linux-gnu'
sha256sum "$RUSTC" | grep -F '4b5fa0c9e8728ad557ac46724cfeee63b8e5849dd3c3e93f9f21ff32967730df'
test "$CC_REAL" = /usr/bin/x86_64-linux-gnu-gcc-13
sha256sum "$CC_REAL" | grep -F 'd32b775cee11c3940d0ae8ca0cac87a0ff7d0506792b036100172134e8c0337c'
```

Inspect the workload sources, both new datasets, candidate/configuration mapping, Rust compiler fields, C compiler fields, flags, and resource budget. Then prepare the new manifest and review the digest and every generated hash:

```bash
uv run --locked marginal prepare \
  benchmarks/algorithms/m13_sorting/manifest-rust-draft.json \
  --project-root benchmarks/algorithms/m13_sorting \
  --output benchmarks/algorithms/m13_sorting/m13-int64-sorting-rust-v1.manifest.json

MANIFEST=benchmarks/algorithms/m13_sorting/m13-int64-sorting-rust-v1.manifest.json
sha256sum "$MANIFEST"
uv run --locked marginal prepare --help
```

The workload directory must already be covered by the existing Linux config's `workspace_roots`. Do not replace that config or database. If the current roots do not cover this directory, stop and have the owner explicitly add the repository workload root while preserving the existing approved manifest entries and database path. Review the exact manifest digest and artifacts before approval:

```bash
uv run --locked marginal approve "$MANIFEST" \
  --config /home/isobu/.config/marginal/config.toml
uv run --locked marginal doctor \
  --config /home/isobu/.config/marginal/config.toml
```

`approve` is the owner's explicit action. Review the printed digest, each source and data hash, both compiler pins, flags, target, permissions, repetitions, and experiment budget before entering the workload-specific confirmation token. The pre-existing C workload entry and database must remain intact. A changed compiler, source, dataset, or manifest requires a new digest and separate approval.

## Actual MCP preflight and execution

After approval, pass the exact manifest hash from `sha256sum` to the standalone runner. Preflight starts the configured actual stdio MCP server and checks the approved fingerprint, all six implementation references, C and Rust adapters, and the pinned compiler toolchains. Preflight does not register candidates or execute them:

```bash
MANIFEST_SHA256="$(sha256sum "$MANIFEST" | awk '{print $1}')"
EVIDENCE=/home/isobu/Downloads/m13-rust-sorting-evidence
mkdir -p "$EVIDENCE"

uv run --locked python -m marginal.study.m13_rust_sorting \
  --project /home/isobu/src/marginal-mcp \
  --config /home/isobu/.config/marginal/config.toml \
  --manifest-sha256 "$MANIFEST_SHA256" \
  --output "$EVIDENCE/mcp-preflight.json"
```

Only after the owner has explicitly approved that exact digest and the preflight reports the exact Rust compiler fingerprint, run the comparative study through MCP:

```bash
uv run --locked python -m marginal.study.m13_rust_sorting \
  --project /home/isobu/src/marginal-mcp \
  --config /home/isobu/.config/marginal/config.toml \
  --manifest-sha256 "$MANIFEST_SHA256" \
  --output "$EVIDENCE/mcp-run.json" \
  --execute
```

The runner benchmarks all six candidates in two reversed-order blocks, asks the shared optimizer for the four-objective frontier, validates every correct valid candidate on all 30 holdout cases, and performs a fresh persisted-session readback. It retains MCP calls, responses, experiment/session/candidate IDs, failures, build provenance and holdout outcomes. Preserve the host DuckDB; the new session appends evidence and does not overwrite the approved C session. Add raw database export and a raw-driven reproduction to the evidence bundle before reporting results.

## Codex access limit and stop condition

The owner reports the WSL environment and compiler pin above, but this Windows Codex session may still receive `Wsl/E_ACCESSDENIED`. If so, do not invoke Windows config, the existing C workload ID, a CI fixture, or the Rust runner in execute mode. The commands above are the complete owner-run preparation, approval, MCP preflight, and execution sequence for the Linux checkout. The owner-approved Rust study completed through actual MCP and its independent fresh-server persistence gate passed without rerunning candidates. Preserve its separate approval and retained database. C++ was later separately approved and studied under a different workload ID. M8/M10 remain deferred; M13 remains in progress; do not begin M14 before owner review.
