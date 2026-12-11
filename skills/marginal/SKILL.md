---
name: marginal
description: Empirically compare approved software implementations and optimize them under explicit quality, latency, memory, or runtime constraints. Use when the user asks for benchmark evidence or explicitly invokes Marginal.
---

# Marginal

Use Marginal only when the user explicitly invokes it or asks for empirical comparison. Use its MCP tools for results; never invent measurements or claim a run that did not complete. The engine supports general software, model, database, RAG and data-processing workloads through the same approved JSON workload contract.

1. Start with read-only discovery: use `list_workloads`, then `describe_workload` to inspect an approved workload and its pinned implementations; use `list_candidates` to find persisted candidates and history availability. Continue pages using returned cursors. Discovery returns metadata only and never starts execution.
2. Clarify the workload, candidate references, baseline, metrics and units, constraints, and experiment budget from the user's request. Use only host-approved workload and implementation references and manifest-permitted configurations.
3. If a suitable workload or candidate is missing, explain that the host must author/prepare it and approve the exact manifest through the local CLI. MCP tool arguments cannot grant approval or supply executable code, shell commands, evaluator code, or filesystem paths. `marginal prepare` validates and hashes a draft without executing it; a host must review and explicitly approve it before use.
4. Call `create_session`, then `register_candidate` for each approved implementation. Register exactly one baseline.
5. Benchmark the baseline and alternatives with `benchmark`. Use `suggest_experiment` to decide whether further runs are useful and within budget.
6. When the optional `adaptive` extra is installed, use `suggest_adaptive_configuration` to propose a finite parameter configuration for an approved implementation. The tool checks every combination against the host-pinned manifest and uses optimization-split evidence only. Treat its output as an unvalidated prediction: register it, benchmark it, then use ordinary independent holdout validation before recommending it.
7. Use `compare` for compatible completed evidence, then `optimize` with an explicit selection policy when a single choice is requested. Preserve infeasible and indeterminate results and explain trade-offs.
8. When the recommendation is eligible and budget permits, call `validate` on the independent holdout. Finish with `get_session` so reported status and remaining budget come from persisted state.
9. Report experiment IDs, measured values and units, correctness/quality, uncertainty, constraints, exclusions, remaining budget, and validation status. Separate measurements from any prediction or explanation.

If Marginal is unavailable, say so and do not imply that a benchmark ran. Unrelated requests do not need Marginal. See [the workflow reference](references/workflow.md) for tool sequencing and result handling.
