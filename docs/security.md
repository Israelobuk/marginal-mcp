# Security model

## Current status

The host approval registry reads a pinned manifest and verifies the SHA-256 digests of its candidate, dataset and dependency files before returning a snapshot of the approved bytes. The Python worker accepts only that snapshot, validates bounded protocol frames, applies deadlines and cleans up its process tree on supported Windows and POSIX hosts. Session policies validate ownership and lifecycle transitions. DuckDB stores the budget ledger and conservatively charges in-flight work after restart. These controls restrict execution to host-approved workloads but do not create an operating-system sandbox.

## Intended trust boundary

The planned initial deployment is a local process communicating over stdio with an MCP client. The user and host configuration are trusted to select workloads and grant approval. Candidate programs and their outputs must be treated as potentially faulty or hostile even when a user has reviewed them. MCP input is untrusted. The agent may request work using approved identifiers and manifest-permitted parameters; it must not grant approval or supply arbitrary shell commands, evaluator code, or filesystem paths for execution.

The current execution path supports explicitly host-approved Python workloads and Linux-only native C, C++, and Rust adapters. Approval must occur outside the MCP interface. Paths are resolved and checked for containment and symlink escapes; content and dependency fingerprints are verified before execution. Changed reviewed content requires renewed approval. Native approval pins the compiler executable hash and exact version string, allowed flags, target architecture, and operating system; Rust and C++ also pin the canonical compiler path and target triple. The resulting library is integrity-fingerprinted before it is loaded.

## Threats and controls

- **Unapproved code execution:** never execute a candidate based only on an agent request. Use a host-owned approval registry and approved candidate/workload IDs.
- **Path and artifact substitution:** enforce path containment, account for symlinks, verify resolved content hashes, and bind approval to the exact reviewed snapshot and permitted configuration.
- **Host data or secret exposure:** run in a temporary working directory; avoid sensitive directories and inherited secrets; pass only an allowlisted environment.
- **Resource exhaustion or denial of service:** bound input and output sizes, wall-clock deadlines, repetition counts and resource budgets. Clean up the process tree on timeout or cancellation; fail closed when the platform cannot provide the required cleanup.
- **Malformed or deceptive output:** validate protocol frames and schemas, cap output, treat candidate output as data, and use an approved independent evaluator. A fast but incorrect result must not be eligible for recommendation.
- **MCP request abuse:** validate identifiers, parameters, session ownership and budget before work. MCP callers cannot mutate host approval or raise configured limits.
- **Dependency or environment drift:** record relevant runtime/dependency fingerprints and reject stale approval when execution-relevant artifacts change.

## Limits and non-goals

A Python subprocess, including one started with isolated interpreter flags, is not an operating-system security sandbox. It does not by itself prevent filesystem access, network access, secret access, or resource abuse. The trusted-local MVP must not be advertised as safe for arbitrary untrusted code. If the operator cannot establish the required controls on a platform, execution must be unavailable there rather than described as isolated.

The optional Docker backend reduces ambient access for approved Python workloads. It is available only through host configuration and only on Linux, where the runtime policy is exercised in CI. Containers still do not provide complete isolation. Arbitrary untrusted code execution is not supported; host review and approval remain mandatory.

## Native C, C++, and Rust adapters (M13)

Native C, C++, and Rust libraries are loaded into the same dedicated Marginal worker subprocess after a host-approved compiler invocation. Candidate source and dependency fingerprints are checked from the immutable snapshot; compiler identity and version, flags, target, OS, build time, and library hash are recorded in experiment provenance. All three adapters use fixed compiler identifiers, strict flag allowlists, argument-vector execution with `shell=False`, a controlled environment, bounded compiler output, a deadline, a process group, the shared bounded ABI, and temporary-directory cleanup. Rust and C++ additionally check the concrete resolved compiler path, binary hash, version line, and host triple. They build dependency-free shared libraries; Rust does not invoke Cargo or build scripts. The adapters do not download dependencies, accept arbitrary shell text, or expose build paths to MCP callers. Toolchain and platform mismatches fail with structured domain error codes.

These controls do not sandbox native code. C, C++, or Rust code can access the host filesystem and network, corrupt memory, or consume resources inside its worker; a crash may terminate the worker. CPU/RSS observations are sampled and are not enforced caps. Native adapters are Linux-only; the existing Docker adapter does not run native candidates. Native execution remains disabled for any candidate whose exact source, dependencies, compiler binary/version, target, and flags have not been reviewed and pinned by the host. The C, Rust, and C++ workloads each have separate owner-approved Linux manifests and retained actual-MCP evidence. Their audits preserve correctness failures, mixed results, uncertainty, build provenance, and limitations. The C++ session used owner-pinned G++ 13.3.0 and verified approval and session objectives through live MCP before execution. Its implementation calls C `qsort` through the native ABI; it demonstrates adapter compatibility, not idiomatic C++ sorting. The C++ study runner does not create a session until the live server reports approval for the exact pinned manifest and candidate fingerprints. CI fixture compiler fingerprints are never substituted for host approval.

## Restricted container adapter (M7)

The opt-in `DockerAdapter` accepts a host-supplied image reference pinned to a SHA-256 digest. Its command is fixed by Marginal: it never accepts a candidate-selected Docker command, image, mount, or runtime flag. It stages only the approved candidate snapshot and minimal worker protocol files into separate read-only mounts, disables network access and image pulls, makes the container root filesystem read-only, drops Linux capabilities, enables `no-new-privileges`, selects a non-root UID, and applies CPU, memory, PID, temporary-filesystem and protocol-frame limits. The worker lifecycle retains the existing deadline and process cleanup behavior; Marginal explicitly runs `docker rm --force` on exit and startup failure.

The host must keep the image digest and resource policy in trusted configuration; they are not MCP arguments. The only bind mounts are separate candidate and trusted-worker subdirectories inside Marginal's temporary staging directory; the Docker socket, user home, host project tree, and ambient host environment are not mounted or passed into the container. The image contract requires Python at `/usr/local/bin/python`. Container CPU and peak RSS are reported unavailable because the adapter can observe the Docker client process, not the container's cgroup. Worker-reported function latency is still untrusted evidence and must pass the independent evaluator.

The backend is selected by the host-owned `[execution]` configuration and is not selectable by MCP callers. Linux CI is configured to pull a temporary Python image, resolve its content digest, and run a live probe that checks the non-root UID, read-only root and workspace mounts, disabled networking, protocol path, and container cleanup. Local fake-worker tests verify launch restrictions and cleanup paths. This does not verify the operator's daemon configuration, image provenance, kernel, or local host. Docker is rejected by the orchestration layer on platforms other than Linux until those controls are verified there. Do not use this backend to run arbitrary unreviewed code; containers do not eliminate kernel, daemon, image, or side-channel risk.

## Reporting

Security properties should be documented only after implementation and verification on each supported platform. Report unsupported controls and failure modes plainly. Do not claim a sandbox, network isolation, filesystem isolation, or safe untrusted execution based on process separation alone.

The M13 platform evidence and limits are summarized in the [compiler/platform inventory](compiler-platform-inventory.md). Protocol boundary outcomes, caller-visible errors, and regression coverage are in the [MCP boundary/error matrix](protocol-boundary-matrix.md).
