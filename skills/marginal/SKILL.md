---
name: marginal
description: Empirically compare approved software implementations and optimize them under explicit quality, latency, memory, or runtime constraints. Use when the user asks for benchmark evidence or explicitly invokes Marginal.
---

# Marginal

Use Marginal's MCP tools for empirical results. Never invent measurements or claim a run that did not complete.

1. Clarify the workload, candidate references, baseline, metrics and units, constraints, and experiment budget from the user's request. Use only workload IDs listed by the host and candidates already pinned by the host.
2. If a workload, candidate, metric, or approval is missing, explain what the host must approve or configure. MCP tool arguments cannot grant approval or supply executable code, shell commands, evaluator code, or filesystem paths.
3. Call `create_session`, then `register_candidate` for each approved implementation. Register exactly one baseline.
4. Benchmark the baseline and alternatives with `benchmark`. Use `suggest_experiment` to decide whether further runs are useful and within budget.
5. When the optional `adaptive` extra is installed, use `suggest_adaptive_configuration` to propose a finite parameter configuration for an approved implementation. The tool checks every combination against the host-pinned manifest and uses optimization-split evidence only. Treat its output as an unvalidated prediction: register it, benchmark it, then use the ordinary independent holdout validation before recommending it.
5. Use `compare` for compatible completed evidence, then `optimize` with an explicit selection policy when a single choice is requested. Preserve infeasible and indeterminate results and explain trade-offs.
6. When the recommendation is eligible and budget permits, call `validate` on the independent holdout. Finish with `get_session` so reported status and remaining budget come from persisted state.
7. Report experiment IDs, measured values and units, correctness, uncertainty, constraints, exclusions, remaining budget, and validation status. Separate measurements from any prediction or explanation.

If Marginal is unavailable, say so and do not imply that a benchmark ran. Unrelated requests do not need Marginal. See [the workflow reference](references/workflow.md) for tool sequencing and result handling.
