# Adaptive experiment selection

` suggest_adaptive_experiment` creates an inspectable next-step proposal for
registered, host-approved candidates. The first action is always the declared
baseline; the policy then covers each unevaluated candidate. After initial
coverage it can allocate additional repetitions using normal expected
improvement per estimated execution second, multiplied by the estimated
probability of satisfying declared constraints. A correctness failure sets
feasibility to zero. Repeated experiment aggregates estimate within-session
mean and standard error; for a single aggregate, its declared confidence
interval supplies a normal approximation. Cost is the median observed charged
runtime, or an explicitly identified session-budget fallback when no runtime
has been measured.

This is a finite candidate-arm policy. It assumes approximately normal
uncertainty, independent candidate observations, and that confidence intervals
are meaningful for the metric. It does not learn performance across workloads
or environments. The primary session objective drives the scalar acquisition;
the regular `optimize` operation still constructs a Pareto frontier over all
declared objectives from measured results. The policy performs full initial
candidate coverage and therefore does not yet prune unmeasured candidates.
It should not be described as a multiobjective EHVI optimizer or as a proven
reduction in total experiment count.

The adaptive budget is stored on the first decision and cannot be changed for
that session. It bounds total experiments, cumulative charged execution time,
wall-clock time from the first adaptive decision, and repetitions per candidate.
The orchestrator checks those limits again at the benchmark execution boundary
and caps each experiment deadline by remaining adaptive time. Existing session
budgets remain an additional limit. CPU and RSS are sampled observations;
these budgets do not enforce CPU or memory ceilings. `minimum_confidence` is
retained in the policy configuration, while the current Gaussian approximation
uses each observation's declared interval level. Confidence target and interval
precision are distinct, so a separate minimum-width stopping rule remains open.

All proposals are persisted as append-only decision records with the seed,
budget, selected candidate, acquisition inputs/score, estimated cost,
feasibility, remaining budgets, and rationale. `get_session` returns recent
records. The suggestion does not execute code; `benchmark` remains the only
execution path and rechecks host approval and budget controls. Replaying requires
the recorded candidate evidence and configuration. Hardware timing itself is
not bitwise reproducible.

## Method references

- Peter Frazier, [A Tutorial on Bayesian Optimization](https://arxiv.org/abs/1807.02811), discusses surrogate posteriors and expected improvement.
- Daulton et al., [Differentiable Expected Hypervolume Improvement for Parallel Multi-Objective Bayesian Optimization](https://proceedings.neurips.cc/paper_files/paper/2020/hash/6fec24eac8f18ed793f5eaad3dd7977c-Abstract.html), motivates EHVI for multiobjective search; Marginal's finite-arm repetition policy does not implement qEHVI.
- Xie et al., [Cost-aware Stopping for Bayesian Optimization](https://proceedings.mlr.press/v306/xie26c.html), studies cost-aware stopping. Marginal currently uses explicit count, execution and wall-clock ceilings plus a configured EI-per-cost threshold, not PBGI or LogEIPC.
- BoTorch, [Cost-aware Bayesian optimization](https://botorch.org/docs/tutorials/cost_aware_bayesian_optimization), documents expected improvement per unit cost as a practical acquisition.

These references inform method choice; they do not establish performance of this
implementation. Empirical policy comparisons and retained uncertainty results
are required before any superiority claim.
