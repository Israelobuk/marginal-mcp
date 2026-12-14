# M13 C++ sorting study packet

**Workload:** `m13-int64-sorting-cpp-v1`

**Prepared manifest:** `/home/isobu/src/marginal-mcp/benchmarks/algorithms/m13_sorting/m13-int64-sorting-cpp-v1.manifest.json`

**Prepared manifest SHA-256:** `c72e28ffae69890dde38762793035df26c5245b570e42a2585b1c43f95f652c6`
**Approval status:** Owner-approved and verified through actual MCP discovery before execution. The runner requires `approved` for this exact manifest digest and matching candidate fingerprints before creating a session.

This is a separate workload and approval from the existing C and Rust studies. It preserves those approvals, the owner's experimental database, and retained evidence. The owner-approved study completed through actual MCP; the audit is retained in [`docs/evidence/m13-cpp-sorting-2026-12-14/`](../../../docs/evidence/m13-cpp-sorting-2026-12-14/README.md). Earlier failed preflight attempts remain preserved in [`failed-attempts/`](../../../docs/evidence/m13-cpp-sorting-2026-12-13/failed-attempts/README.md).

## Pinned C++ toolchain and source

- Executable: `/usr/bin/x86_64-linux-gnu-g++-13`
- Version: `x86_64-linux-gnu-g++-13 (Ubuntu 13.3.0-6ubuntu2~24.04.2) 13.3.0`
- Target: `x86_64-linux-gnu`
- Compiler SHA-256: `ad9c7cecc1abde5f9da20189dad25b53bf0ff1c6abd7cfed5545455bbd7b1fc7`
- C++ source SHA-256: `3417c9063ece11fbdd83d0349a22425a39ced3587028b605250d900b01b31a82`
- Flags: `-std=c++20 -O2 -Wall -Wextra` (Marginal adds the fixed shared-library flags)

The C++ candidate is intentionally `qsort`-based, using the shared C ABI. It demonstrates compiler-pinned C++ execution compatibility. It does not measure idiomatic `std::sort` performance and must not be described as doing so. The C candidate is likewise qsort-based; Rust has stable and unstable standard-library sorts. Python and NumPy retain their existing approved implementations. The incorrect reverse candidate is an exact-correctness negative control.

## Approved study design and completed results

- Seven candidate references: `python-sort`, `numpy-sort`, `c-qsort`, `cpp-qsort`, `rust-sort-stable`, `rust-sort-unstable`, and `incorrect-reverse`.
- Python is the baseline. Every candidate has the exact manifest-approved configuration; the two Rust sort modes retain their `stable` setting.
- Four minimized objectives: function latency, process latency, sampled CPU seconds, and sampled peak RSS. Function and process throughput remain reported metrics.
- Two exhaustive optimization blocks, 30 repetitions per candidate, seeds `20261213` and `20261214`, with the candidate order reversed between blocks: 14 planned benchmark experiments total.
- Six planned independent holdout validations (30 cases each), for the six candidates that pass exact correctness in both optimization blocks. The workload contains 30 cases in each split, including six signed-int64 boundary cases.
- Trial budget 24: 20 planned trials plus four slots for bounded retries/recovery. Runtime budget 1,800 seconds: 90 seconds per planned trial on average, about 9.5 times the prior Rust study's total charged runtime of 189.2 seconds. Per-experiment limits and host-level policy remain authoritative.
- Both compatible seed groups are analyzed independently. The runner records the MCP paired comparisons for each exact group and separately reconstructs each four-objective median frontier from that group's returned evidence. It does not silently pool seeds. Pairing uses case-level pair IDs; the 30 repetitions of a case are not treated as 30 independent input cases.
- Build time and compiler provenance are retained separately from candidate latency. Compilation is outside function latency but consumes experiment runtime. C++ function latency covers JSON parsing, native allocation, sorting, and output serialization inside the ABI call; it is not isolated `qsort` time. Process latency includes worker protocol and IPC. CPU and peak RSS are sampled observations, not enforced limits.
- Checkpoints and live progress are written after each MCP call. The runner exports raw session/database evidence and starts a separate MCP process to verify persisted experiment IDs and recommendation after the original server exits.

## Ubuntu preflight

Run in the actual owner WSL checkout. These commands only inspect files, compiler identities, host configuration, and MCP discovery; preflight does not create a session or execute candidates.

```bash
cd /home/isobu/src/marginal-mcp
MANIFEST=/home/isobu/src/marginal-mcp/benchmarks/algorithms/m13_sorting/m13-int64-sorting-cpp-v1.manifest.json
OUT=/home/isobu/Downloads/m13-cpp-sorting-evidence
mkdir -p "$OUT"
printf '%s  %s\n' c72e28ffae69890dde38762793035df26c5245b570e42a2585b1c43f95f652c6 "$MANIFEST" | sha256sum --check
/usr/bin/x86_64-linux-gnu-g++-13 --version
/usr/bin/x86_64-linux-gnu-g++-13 -dumpmachine
sha256sum /usr/bin/x86_64-linux-gnu-g++-13 benchmarks/algorithms/m13_sorting/sort.cpp
uv run --locked marginal workloads --config /home/isobu/.config/marginal/config.toml
uv run --locked marginal doctor --config /home/isobu/.config/marginal/config.toml
uv run --locked python -m marginal.study.m13_cpp_sorting \
  --project /home/isobu/src/marginal-mcp \
  --config /home/isobu/.config/marginal/config.toml \
  --manifest "$MANIFEST" \
  --manifest-sha256 c72e28ffae69890dde38762793035df26c5245b570e42a2585b1c43f95f652c6 \
  --output "$OUT/preflight.json"
```

Review the exact compiler output, manifest digest, workload/candidate fingerprints, and `preflight.json`. `doctor` and workload listing must preserve both existing Linux approvals and the configured database at `/home/isobu/.local/share/marginal/marginal.duckdb`. If the prepared digest or any source/toolchain/configuration pin differs, stop; do not edit the prepared workload to make it pass.

The current checkout's pinned Rust-derived split files reveal that the six signed-int64 boundary input vectors are byte-identical between optimization and holdout (three distinct vectors are each repeated twice). The remaining holdout cases have distinct inputs. The runner records this overlap rather than modifying approved data or overstating holdout independence. Any results must identify boundary holdout checks as repeated correctness cases, not independent generalization evidence.

If actual MCP discovery reports anything other than `approved` for this exact digest, do not proceed. The owner must first review the packet and approve the exact prepared manifest through the host's configured approval workflow. The study runner never approves workloads.

## Run only after approval is verified

After the owner has separately approved the exact digest, rerun preflight and confirm the approval result. Then use the same pinned paths with `--execute`:

```bash
cd /home/isobu/src/marginal-mcp
MANIFEST=/home/isobu/src/marginal-mcp/benchmarks/algorithms/m13_sorting/m13-int64-sorting-cpp-v1.manifest.json
OUT=/home/isobu/Downloads/m13-cpp-sorting-evidence
uv run --locked python -m marginal.study.m13_cpp_sorting \
  --project /home/isobu/src/marginal-mcp \
  --config /home/isobu/.config/marginal/config.toml \
  --manifest "$MANIFEST" \
  --manifest-sha256 c72e28ffae69890dde38762793035df26c5245b570e42a2585b1c43f95f652c6 \
  --output "$OUT/study.json" \
  --execute
```

Even in execute mode, the runner repeats local manifest/compiler checks and actual MCP discovery. It creates a session only if the exact manifest digest, `approved` status, seven approved candidate configurations, all artifact fingerprints, C/C++/Rust compiler identities, adapters, and four objectives match. Evidence is checkpointed to `study.json`; `raw-database.json` is exported read-only from the configured database; a fresh MCP server process must reproduce persisted IDs and recommendation before the runner reports completion. Keep all partial, failed, incorrect, negative, or inconclusive evidence if the run stops.

## Separate Rust audit still outstanding

The prior Rust study's same-process persistence readback was recorded, but its independent fresh-server persistence audit remains outstanding. It is separate from this C++ run. The owner can perform that no-candidate-execution audit with:

```bash
cd /home/isobu/src/marginal-mcp
uv run --locked python -m marginal.study.m13_rust_session_audit \
  --project /home/isobu/src/marginal-mcp \
  --config /home/isobu/.config/marginal/config.toml \
  --session-id 5f8d33a1-e561-4931-b02b-352fb3020fab \
  --output /home/isobu/Downloads/m13-rust-sorting-evidence/session-audit.json
```

The C++ preflight and this audit do not alter the existing C/Rust approvals or evidence. M8 and M10 remain deferred. M13 remains in progress. Do not begin M14 before the owner reviews the complete M13 results.
