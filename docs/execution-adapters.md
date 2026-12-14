# Execution adapters

Marginal keeps one host-owned benchmark, correctness, budget, storage, statistics, optimization, MCP, and holdout path. An execution adapter only prepares and invokes the approved implementation. Python remains the compatible default when a manifest does not declare an execution language.

## Current status

The Linux C adapter completed the first host-approved workload study through the actual Marginal MCP server. The Rust adapter compiles approved Rust sources to a `cdylib` and reuses the same fixed ABI, bounded protocol-v1 native worker, process lifecycle, resource sampling, experiment engine, persistence, statistics, and Pareto optimizer. The owner supplied the exact Ubuntu compiler path, version, target, and binary SHA-256. The adapter now invokes that canonical compiler path directly instead of resolving `rustc` through `PATH`, so a Rustup proxy is not used as the compiler. Rust sorting source and an exact, separately approvable Python/NumPy/C/Rust workload are prepared; no sorting candidate has run pending the new workload's explicit host approval. A real MCP Linux integration suite with temporary ABI fixtures is added to the new branch's CI; its Linux execution remains pending. It is reliability coverage, not workload performance evidence. C++ may follow only after Rust's approved empirical, correctness, and reliability gates pass. Java remains deferred.

The C adapter supports only system C compilers named `cc`, `gcc`, or `clang`. The host-approved execution specification must pin the exact first `--version` line from the resolved compiler executable and the SHA-256 of that same executable, along with the target architecture, operating system, source artifact, and permitted flags. This distinction matters when a compiler alias such as `cc` reports a different first line than the compiler binary to which it resolves. Only `-std=c11`, `-O0`/`-O1`/`-O2`/`-O3`, `-Wall`, and `-Wextra` are currently accepted from the manifest. Marginal adds `-fPIC` and `-shared` itself. It does not accept arbitrary commands, link arbitrary libraries, run build scripts, or download dependencies. Approved dependency files are staged as include inputs and fingerprinted.

The shared library, whether produced by C or Rust, must export:

```c
int marginal_setup(const char *configuration_json, size_t configuration_length);
int marginal_run(const char *input_json, size_t input_length,
                 char *output_json, size_t output_capacity,
                 size_t *output_length);
int marginal_teardown(void);
```

Return zero on success. `marginal_run` must write exactly one strict JSON value into the bounded output buffer and set its UTF-8 byte length. Marginal validates the returned JSON independently; correctness is decided by the host-pinned workload evaluator. The ABI treats inputs and outputs as JSON bytes, so candidates must account for JSON's integer and floating-point representation explicitly. In particular, a candidate must reject values outside its native integer range rather than overflow or silently round them.

## Measurement boundaries

Compilation occurs once per benchmark invocation and is reported separately as `build_seconds` and `attempt_metadata.build_provenance`; it is excluded from function latency and included in experiment runtime accounting. Function latency measures the complete `marginal_run` ABI call inside the worker. A candidate that parses JSON, sorts, and serializes its output inside that call includes all three operations in function latency; the M13 C and proposed Rust sorting sources follow this boundary. It is not isolated sort or qsort time. Process latency measures the JSONL request/response round trip and therefore includes the outer protocol, serialization, IPC, and worker processing. Worker initialization and setup remain in the existing startup/setup fields. Native libraries are rebuilt for each experiment; no build cache is implemented.

Build provenance records source and dependency hashes, the approved compiler name/version and executable hash, flags, target architecture, OS, build-configuration hash, build time, and resulting library hash. Rust pins the canonical compiler executable path and `rustc -vV` host triple, verifies the path is the actual `rustc` binary rather than a Rustup proxy, then invokes that executable directly. It builds only a dependency-free `cdylib` with fixed arguments; Cargo and Cargo build scripts are never invoked. The temporary build directory is removed after each benchmark. CPU and peak RSS are sampled worker-process observations, not hard resource caps.

## Approval and trust

The C source, every dependency, the exact compiler fingerprint/version, target, OS, and build flags must appear in a host-reviewed pinned manifest before Marginal can build or run the candidate. Candidate registration and MCP arguments cannot supply build commands, code, arbitrary paths, or approval. A changed manifest or artifact requires renewed host approval. A compiler mismatch, missing compiler, unsupported platform, changed artifact, build failure, and build timeout have structured domain errors.

The local runner is a trusted-host facility, not an operating-system sandbox. Native code can crash, corrupt memory, read host files, access the network, and consume resources. The bounded worker detects process exit and enforces deadlines and process-tree cleanup, but those controls do not make arbitrary native code safe. Only explicitly reviewed artifacts may be executed. The optional restricted Docker backend continues to support its existing Python worker contract; it does not currently provide a native C container boundary.

## Deferred work

The C study retained 414 raw measurements across four optimization experiments and three holdouts. All valid candidates passed exact correctness; the incorrect control failed. The observed four-objective frontier contains Python, NumPy, and C with no unique selected candidate. Raw evidence and its independent audit are in `docs/evidence/m13-sorting-2026-12-13/`. Holdout retrieval observed only eight cases per candidate and omitted integer-boundary cases; confidence intervals are exploratory. The host-approved Linux compiler and manifest are recorded in the approval packet.

The C sorting approval packet records the owner-approved Linux manifest and exact GCC fingerprint. A separate Rust packet pins the owner-supplied Rust path `/home/isobu/.rustup/toolchains/stable-x86_64-unknown-linux-gnu/bin/rustc`, version `rustc 1.100.1 (20ddd0171 2026-11-25)`, SHA-256 `4b5fa0c9e8728ad557ac46724cfeee63b8e5849dd3c3e93f9f21ff32967730df`, and host triple `x86_64-unknown-linux-gnu`. Its new workload ID contains equivalent Python, NumPy, C and Rust candidates and two 30-case cohorts per split, including signed-int64 boundaries. The exact manifest still requires preparation and separate explicit owner approval. This Codex session may still receive `Wsl/E_ACCESSDENIED`; the packet therefore provides complete owner-run Ubuntu preparation, approval, preflight, and post-approval MCP commands. No Rust sorting candidate has run. See [`approval-packet.md`](../benchmarks/algorithms/m13_sorting/approval-packet.md) and [`rust-approval-packet.md`](../benchmarks/algorithms/m13_sorting/rust-approval-packet.md).

Content-addressed caching, C++, Java, general structured numeric contracts, cross-platform native compilation, and language-specific runtime compensation remain deferred. The Rust adapter is the next M13 slice; it must pass its separately approved host build, ABI correctness, reliability, and empirical gates before C++ work begins.
