# M10 agent comparison report

**Status: not run.** No real agent trials, A/B outcomes, agent traces, token
counts, provider costs, or Marginal-overhead measurements are present. This
document records the predeclared questions; it does not state findings.

| Hypothesis | Measure | Current result |
|---|---|---|
| H1: Marginal improves optimization success | Correct, feasible, predefined improvement rate, paired by task | Not measured |
| H2: Marginal improves computational performance | Independently scored relative performance improvement | Not measured |
| H3: Marginal reduces invalid or constraint-violating implementations | Correctness preservation and constraint satisfaction rates | Not measured |
| H4: Marginal improves experiment efficiency | Candidate runs, benchmark runs, time to first feasible candidate, and time to recommendation | Not measured |
| H5: Marginal reduces unsupported performance claims | Claims contradicted by independent scoring or lacking trace evidence | Not measured |
| H6: Marginal benefits justify overhead | Setup, approval, MCP communication, agent time, computational expense, and measured billing | Not measured |

## Pilot design

The prepared pilot covers the six tasks in `evaluation/tasks/evaluation-manifest.json`.
The schedule includes three independent matched repetitions for Conditions A
and B per task, for 36 real agent trials. Matched pair order is randomized and
counterbalanced across the 18 pairs (nine A-first and nine B-first). Condition C is separate: a fixed,
fingerprinted set of two trusted strategies per category is measured on
hash-checked optimization data, with three timing repeats per case. No C pilot
execution has occurred. A and B receive the same model, reasoning effort, task prompt,
starting implementation, dependencies, machine, input splits, seeds, and
declared budgets. B adds the host-configured Marginal MCP and the pinned skill.
The amended protocol is exploratory at the client-configuration level: both
conditions request `gpt-6-luna` at medium reasoning. The exact executable,
client version, binary SHA-256, catalog metadata, effective client
configuration, timestamps and repository commit must be retained.
Provider-served model identity is unavailable and must not be inferred from
the requested alias.

The repository fixtures and their holdouts are readable from the repository;
they are not secure holdouts. The owner selected `gpt-6-luna` at medium
reasoning effort for both conditions and approved a maximum of 36 sequential
trials, 600 seconds per trial, 21,600 seconds cumulative trial runtime, 28,800
seconds wall clock, and $0 additional spend using the existing subscription
only. No paid API, purchased credits, or automatic billing is authorized. A
no-model Windows
MXC canary passed for all 14 protected manifest, holdout, final-evaluation,
and scorer files using CLI 0.177.3 and was revalidated with app-bundled CLI
0.177.0-alpha.2.1 under a temporary no-secret profile. ChatGPT login and
endpoint checks passed with the app-bundled CLI, including WebSocket HTTP 101
and reachable provider HTTP endpoints. The global CLI remains 0.157.1. The
current catalog entry for `gpt-6-luna` at medium effort exposes
`multi_agent_version=v2` and `comp_hash=3000`, while the available JSONL events
and generated app-server schema still do not provide an immutable
provider-resolved version or a pre-tool identity gate. An explicit client
signal reporting substitution or rerouting stops the pilot and is preserved.
Undetected provider-side routing remains a possible confounder. No model or
candidate workload has executed yet. The unavailable identity blocks only
confirmatory model-specific evaluation; all isolation, holdout, artifact,
scoring, subscription and budget gates remain mandatory for the exploratory
pilot. If any of those gates fail, do not launch.
See
[`evaluation-methodology.md`](evaluation-methodology.md) and
[`reproducibility.md`](reproducibility.md) for safeguards and the remaining
gates.

## Statistical protocol

Primary comparisons are paired at the task level. For each numeric outcome,
report n, mean, median, sample standard deviation, paired effect, relative
effect where defined, seeded paired-bootstrap confidence interval, and task
wins/ties/losses. For paired binary outcomes, report discordant outcomes and
the exact two-sided McNemar test. Keep all task categories and failed trials in
the report. A lack of adequate sample size is reported as insufficient, not as
evidence of no effect. Tail-latency estimates are omitted when there are too
few independent timing observations.

## Limitations to report

Codex CLI has no documented hard per-trial token ceiling in the tested
interface, and provider billing telemetry may be unavailable. A configured
budget cannot be claimed as a hard in-flight charge cap. A process boundary or
Docker alone is not complete isolation. No conclusion about general agent
performance can be drawn from task fixtures or automated tests.

The exploratory client-level results may still be confounded by undetected
provider-side routing. Do not claim model-specific superiority, verified
served-model equivalence, or universal performance improvements.
