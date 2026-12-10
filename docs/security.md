# Security model

## Current status

The host approval registry reads a pinned manifest and verifies the SHA-256 digests of its candidate, dataset and dependency files before returning a snapshot of the approved bytes. Session policies validate ownership and lifecycle transitions. The budget ledger reserves one trial at a time. The process controls below are required for the execution milestone.

## Intended trust boundary

The planned initial deployment is a local process communicating over stdio with an MCP client. The user and host configuration are trusted to select workloads and grant approval. Candidate programs and their outputs must be treated as potentially faulty or hostile even when a user has reviewed them. MCP input is untrusted. The agent may request work using approved identifiers and manifest-permitted parameters; it must not grant approval or supply arbitrary shell commands, evaluator code, or filesystem paths for execution.

A future MVP execution path is limited to explicitly host-approved local scripts/workloads and immutable reviewed snapshots. Approval must occur outside the MCP interface. Resolve and validate paths, reject traversal and symlink escapes, verify content and dependency fingerprints, and require renewed approval when reviewed content changes.

## Threats and required controls before execution ships

- **Unapproved code execution:** never execute a candidate based only on an agent request. Use a host-owned approval registry and approved candidate/workload IDs.
- **Path and artifact substitution:** enforce path containment, account for symlinks, verify resolved content hashes, and bind approval to the exact reviewed snapshot and permitted configuration.
- **Host data or secret exposure:** run in a temporary working directory; avoid sensitive directories and inherited secrets; pass only an allowlisted environment.
- **Resource exhaustion or denial of service:** bound input and output sizes, wall-clock deadlines, repetition counts and resource budgets. Clean up the process tree on timeout or cancellation; fail closed when the platform cannot provide the required cleanup.
- **Malformed or deceptive output:** validate protocol frames and schemas, cap output, treat candidate output as data, and use an approved independent evaluator. A fast but incorrect result must not be eligible for recommendation.
- **MCP request abuse:** validate identifiers, parameters, session ownership and budget before work. MCP callers cannot mutate host approval or raise configured limits.
- **Dependency or environment drift:** record relevant runtime/dependency fingerprints and reject stale approval when execution-relevant artifacts change.

## Limits and non-goals

A Python subprocess, including one started with isolated interpreter flags, is not an operating-system security sandbox. It does not by itself prevent filesystem access, network access, secret access, or resource abuse. The trusted-local MVP must not be advertised as safe for arbitrary untrusted code. If the operator cannot establish the required controls on a platform, execution must be unavailable there rather than described as isolated.

A restricted container backend is deferred. If introduced, it needs least privilege, no network by default, minimal read-only mounts, resource and process limits, and no Docker socket or sensitive secrets. Containers also do not guarantee complete isolation. Supporting untrusted code is a separate release decision.

## Reporting

Security properties should be documented only after implementation and verification on each supported platform. Report unsupported controls and failure modes plainly. Do not claim a sandbox, network isolation, filesystem isolation, or safe untrusted execution based on process separation alone.
