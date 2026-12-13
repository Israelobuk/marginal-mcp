# Adaptive experiment selection

`suggest_adaptive_experiment` creates an inspectable next-step proposal for
registered, host-approved candidates. The first action is always the declared
baseline. `full_coverage` (the default) continues to cover all approved
candidates before allocating repetitions. `budgeted_subset` is an explicit
alternative that caps the number of distinct candidates measured; candidates
left beyond that cap remain untested and unknown. It does not infer that an
untested implementation is poor. Repetitions use normal expected improvement
per estimated execution second, multiplied by the estimated feasibility
probability. Incorrect candidates have zero feasibility. Missing constraint
observations remain unknown and receive no invented probability. Cost is the
median observed charged runtime, or an explicitly identified session-budget
fallback when no runtime has been measured.

This is a finite candidate-arm policy. It assumes approximately normal
uncertainty and independent experiment aggregates with meaningful declared
intervals. `minimum_confidence` is used in a Bonferroni adjustment over the
finite candidate-by-repetition look family. A candidate is treated as having
no practically meaningful possible improvement only when its confidence
adjusted upper improvement bound is at or below
`minimum_practical_improvement`. This is not an anytime-valid interval for
arbitrary non-normal or dependent observations; the normality and independence
assumptions must be checked for each workload. A zero or unavailable standard
error is not evidence that the true value is known exactly; if objective
uncertainty is unavailable, the policy recommends another independent run
instead of computing a confidence-based score. The response keeps the nominal
confidence target, adjusted interval width, probability of meaningful
improvement, feasibility probability, expected improvement, cost-normalized
score, and remaining budget in separate fields. The policy does not learn
performance across workloads or environments.

## Choosing an experimentation policy

Use exhaustive evaluation by default when the finite candidate set is small
and affordable. It measures every candidate and keeps unmeasured status out of
the comparison. Use `budgeted_subset` only when the owner sets an explicit
candidate limit or experimentation budget; candidates outside the measured
subset remain untested and indeterminate. Use adaptive repetition allocation
as an optional policy when observation cost or uncertainty makes repeated
measurements worth considering. It does not replace the first two policies or
carry a superiority claim.

The selected, declared primary objective drives the current scalar acquisition.
The regular `optimize` operation constructs a measured Pareto frontier over
every declared objective after measurements are collected; this remains the
authoritative multi-objective result. Adaptive acquisition does not implement
EHVI or model Pareto dominance uncertainty. EHVI and other joint-posterior
methods are deferred until there are sufficient independent objective
observations, calibrated uncertainty, and a demonstrated use case. No BoTorch,
Gaussian-process infrastructure, or additional heavy dependency was added to
satisfy that research direction.

The adaptive budget, including exploration mode/cap and practical improvement
threshold, is stored on the first decision and cannot be changed for that
session. It bounds experiment count, cumulative charged execution time,
wall-clock time from the first adaptive decision, and repetitions per
candidate. These are hard session and host execution limits. Candidate cost is
only an admission estimate; it does not guarantee an experiment will fit. CPU
and RSS are sampled observations and are not enforced ceilings. Remaining
budget is checked for every exploration and repetition proposal, so an
unaffordable expensive choice does not hide a cheaper eligible one.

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

## Observed six-workload policy comparison

The December 13 actual-MCP comparison covers all six unchanged host-approved M11 fingerprints using the original config. Across 72 sessions, adaptive full coverage, adaptive budgeted subset and fixed order ran at matched half/full candidate budgets with two policy seeds per condition. Each run reserves one independent holdout. The selection score uses scalar function latency; the session's final optimizer evaluates the declared objective vector. This design evaluates the current scalar acquisition's behavior against measured frontiers, but it does not test EHVI or uncertainty-aware Pareto acquisition.

MCP paired 95% bootstrap intervals are computed within each session over repeated workload cases. Policy-level differences have only two scheduling seeds, and workload data use their host-pinned input seeds; therefore the seed-to-seed execution-cost ranges are descriptive, not a reliable policy-level confidence interval. These are also small finite candidate sets (4–10 arms), not medium/large candidate-space evidence. Full coverage necessarily uses the matched trial budget and showed no consistent charged-cost savings over fixed order. Budgeted subset leaves candidate arms unknown when not measured. Every decision and its selected-candidate holdout remains tied to persisted MCP experiment IDs.

CPU and peak RSS observations are sampled from the worker process tree. They are not hard ceilings; host runtime deadlines and session experiment/runtime/wall-clock budgets are enforced. SQLite function timing includes database initialization and row loading, optional index creation, and query execution. Process timing includes protocol overhead. The current protocol does not separately measure these database phases or index storage. See the retained actual-MCP analysis for per-run feasibility, frontiers, candidate effects, holdout metrics and limitations.

## Synthetic M12 scenario evidence

The six-workload actual-MCP policy result is complemented by `benchmarks/adaptive/m12_scenario_matrix.py`, a deterministic simulation across small/medium/large finite arms (4/16/64), baseline-dominant/superior-alternative/Pareto-tradeoff/infeasible-trap landscapes, stable/noisy observations, heterogeneous candidate costs and six matched synthetic seeds. It compares adaptive cost-aware selection with exhaustive, random and greedy at N and 2N trial caps. The matrix has 1,152 runs and 288 paired seeded 95% bootstrap effects; no candidate code executes.

Across 48 matched conditions, no interval-supported adaptive experiment-count or synthetic execution-cost reduction occurred (22 effects favored exhaustive, 26 were tied/inconclusive). Adaptive selection overhead was higher in all 48. One of 48 frontier-regret/recovery effects favored adaptive; 47 were inconclusive. Time-to-first-feasible was inconclusive in all 48. This supports keeping adaptive selection optional and makes no claim about real workload improvements. It addresses landscape and candidate-count coverage for simulation, while actual MCP data still have one host-pinned seed per workload and only two policy seeds.

The current acquisition remains scalar. EHVI would require a defensible joint
posterior over objectives and calibrated uncertainty; the finite 4–10 arm
real-workload data, two policy seeds and sparse correlated CPU/RSS/latency
outcomes do not provide that evidence. No EHVI or constraint-aware
multiobjective acquisition is claimed. This is an explicit scope decision and
research deferral, not an implemented capability.

The six-workload actual-MCP evaluation found no consistent experiment-count,
charged-cost, or frontier-quality advantage over simpler search. Full-coverage
adaptive used the matched trial allowance; the broader synthetic matrix found
no interval-supported experiment or modeled-cost savings over exhaustive in
48 conditions and measured higher optimizer overhead in all 48. Synthetic
outcomes are not measured workload improvements. These results make adaptive
optional and do not support an adaptive-superiority claim. The small actual
candidate sets, two policy seeds, and single host-pinned data seed per workload
limit policy-level inference. Retain the negative and inconclusive results in
`docs/results.md` and the evidence bundle.
