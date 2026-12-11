# M10.4 task suite (research fixtures)

This directory contains six small deterministic performance-optimization tasks: algorithms, ML inference, databases, numerical computation, concurrent workloads, and data processing. Each task includes an initial implementation, optimization input, independent holdout input, separate final-evaluation input, task manifest, and a trusted reference implementation used by the fixture checks.

The fixtures are intentionally small and use only Python's standard library. They are suitable for exercising task/evaluation plumbing and known-result scoring. Their timing metrics are directions and measurement suggestions only; no performance measurements or agent outcomes are included.

## Holdout handling

Optimization data lives under `optimization/`, independent holdout data under `holdout/`, and the final-evaluation fixture under `final_evaluation/`. Trial workspace preparation hash-checks and stages only the optimization dataset as `datasets/optimization.json`; holdout and final-evaluation references are omitted from the agent-facing task export. This is a separation convention, not a security boundary: these are repository research artifacts, so an agent with repository-wide read access can inspect holdout and final-evaluation files. They must not be described as secret, blinded, or secure.

## Contract mapping

The evaluation contract uses the six computational categories directly and records `performance_optimization` as the separate task type. Per-task `task-manifest.json` carries the runnable benchmark specification and the measured environment fingerprint for this development host. A pilot on a different host must create a new approved manifest and record its environment. `evaluation-manifest.json` is the versioned contract-facing index. Fingerprints are deterministic SHA-256 digests of canonical JSON payloads; task digests omit provenance, and the manifest digest omits its own field while treating each provenance manifest digest as 64 zeroes.

Run the local fixture checks with `python -m unittest discover -s evaluation/tasks -p 'test_*.py'` from the repository root. These checks compare each baseline to an independent oracle on the optimization, holdout, and final-evaluation fixture files and check manifest fingerprints; they do not execute or evaluate an agent.
