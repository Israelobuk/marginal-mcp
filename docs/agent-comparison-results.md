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
and B per task, for 36 real agent trials. Condition C is separate: a fixed,
fingerprinted set of two trusted strategies per category is measured on
hash-checked optimization data, with three timing repeats per case. No C pilot
execution has occurred. A and B receive the same model, reasoning effort, task prompt,
starting implementation, dependencies, machine, input splits, seeds, and
declared budgets. B adds the host-configured Marginal MCP and the pinned skill.

The repository fixtures and their holdouts are readable from the repository;
they are not secure holdouts. The owner selected `gpt-6-luna` at medium
reasoning effort for both conditions and approved a maximum of 36 sequential
trials, 600 seconds per trial, 21,600 seconds cumulative trial runtime, 28,800
seconds wall clock, and $0 additional spend using the existing subscription
only. No paid API, purchased credits, or automatic billing is authorized. The
exact resolved model version must be captured at execution. The pilot remains
not run: Windows isolation has not passed its synthetic read-denial canary,
the managed shell cannot perform the elevated sandbox setup, and `codex doctor`
reports DNS failure reaching the ChatGPT inference endpoint. No agent or
candidate code has executed. See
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
