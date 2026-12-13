# Execution adapters

Marginal keeps one host-owned benchmark, correctness, budget, storage, statistics, optimization, MCP, and holdout path. An execution adapter only prepares and invokes the approved implementation. Python remains the compatible default when a manifest does not declare an execution language.

## Current status

M13 begins with an optional C adapter for Linux. It compiles an approved C source file into a shared library and loads it only in a Marginal-managed child process. The child speaks the existing bounded protocol v1 and calls a fixed C ABI. Other languages are not implemented by this first slice. Rust, C++, and Java are sequenced after the C gate; toolchain availability and platform constraints determine whether they are included.

The C adapter supports only system C compilers named `cc`, `gcc`, or `clang`. The host-approved execution specification must pin the exact first `--version` line from the resolved compiler executable and the SHA-256 of that same executable, along with the target architecture, operating system, source artifact, and permitted flags. This distinction matters when a compiler alias such as `cc` reports a different first line than the compiler binary to which it resolves. Only `-std=c11`, `-O0`/`-O1`/`-O2`/`-O3`, `-Wall`, and `-Wextra` are currently accepted from the manifest. Marginal adds `-fPIC` and `-shared` itself. It does not accept arbitrary commands, link arbitrary libraries, run build scripts, or download dependencies. Approved dependency files are staged as include inputs and fingerprinted.

The shared library must export:

```c
int marginal_setup(const char *configuration_json, size_t configuration_length);
int marginal_run(const char *input_json, size_t input_length,
                 char *output_json, size_t output_capacity,
                 size_t *output_length);
int marginal_teardown(void);
```

Return zero on success. `marginal_run` must write exactly one strict JSON value into the bounded output buffer and set its UTF-8 byte length. Marginal validates the returned JSON independently; correctness is decided by the host-pinned workload evaluator. The ABI treats inputs and outputs as JSON bytes, so candidates must account for JSON's integer and floating-point representation explicitly. In particular, a candidate must reject values outside its native integer range rather than overflow or silently round them.

## Measurement boundaries

Compilation occurs once per benchmark invocation and is reported separately as `build_seconds` and `attempt_metadata.build_provenance`; it is excluded from function latency. Function latency measures the C ABI call inside the worker. Process latency measures the JSONL request/response round trip and therefore includes serialization, IPC, and worker processing. Worker initialization and setup remain in the existing startup/setup fields. The library is rebuilt for each experiment in this first slice; no build cache is implemented.

Build provenance records source and dependency hashes, the approved compiler name/version and executable hash, flags, target architecture, OS, build-configuration hash, build time, and resulting library hash. The temporary build directory is removed after each benchmark. CPU and peak RSS are sampled worker-process observations, not hard resource caps.

## Approval and trust

The C source, every dependency, the exact compiler fingerprint/version, target, OS, and build flags must appear in a host-reviewed pinned manifest before Marginal can build or run the candidate. Candidate registration and MCP arguments cannot supply build commands, code, arbitrary paths, or approval. A changed manifest or artifact requires renewed host approval. A compiler mismatch, missing compiler, unsupported platform, changed artifact, build failure, and build timeout have structured domain errors.

The local runner is a trusted-host facility, not an operating-system sandbox. Native code can crash, corrupt memory, read host files, access the network, and consume resources. The bounded worker detects process exit and enforces deadlines and process-tree cleanup, but those controls do not make arbitrary native code safe. Only explicitly reviewed artifacts may be executed. The optional restricted Docker backend continues to support its existing Python worker contract; it does not currently provide a native C container boundary.

## Deferred work

M13 acceptance still requires actual cross-language evaluation through MCP with separately approved workload artifacts, independent correctness and holdout evidence, shared Pareto analysis, and Linux/Windows CI. The Windows host has Java 21 but no C, Rust, or C++ compiler. WSL status/list commands return `Wsl/E_ACCESSDENIED`, and Docker's Linux engine is stopped. No Linux distribution or Linux-local checkout can be inspected from this host. Do not download or substitute toolchains without owner review. The new sorting workload is prepared as a draft only; no M13 candidate has been measured through the actual MCP server.

The sorting workload uses three sizes, five case families, exact signed-int64 boundaries, an exact evaluator, a pinned NumPy dependency, and independently seeded optimization and holdout files. Its packet records source and data hashes, but compiler path/hash/version, target architecture, and final manifest digest remain unresolved until a supported Linux host is available. See the workload's [`approval-packet.md`](../benchmarks/algorithms/m13_sorting/approval-packet.md).

Content-addressed caching, Rust, C++, Java, general structured numeric contracts, cross-platform native compilation, and language-specific runtime compensation are deferred until the C vertical slice passes its correctness, security, reproducibility, and measurement gates.
