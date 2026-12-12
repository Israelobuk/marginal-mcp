# M10 controlled agent evaluation methodology

## Status

The harness, versioned contracts, evaluator-side scoring helpers, statistical
utilities, six local task fixtures, and fixed-strategy deterministic Condition C
adapter are implemented. No real agent or pilot Condition C trials have been
run, and this repository contains no results comparing Codex with and without
Marginal. The owner selected `gpt-6-luna` with medium reasoning and authorized
the 36-run A/B pilot with subscription-only $0 additional spend. M10 remains
incomplete pending enforced budgets, a provider-reported exact model version,
verified isolation, and reachable subscription execution.

M8 remains deferred. M10 does not change Marginal's runtime or add a hosted
model/provider dependency.

## Conditions and controls

- **A:** Codex with ordinary filesystem, terminal, test, and benchmarking tools.
- **B:** the same Codex model and reasoning effort, task prompt, initial files,
  dependencies, machine, seed, time allowance, and budget, with Marginal's
  explicitly configured MCP server and pinned Marginal skill added.
- **C:** a deterministic, non-LLM task-specific reference strategy when
  applicable. This is reported separately from the A/B agent comparison.

The scheduler assigns one shared seed to each matched task/repetition block and
randomizes arm order with a recorded seed. Each trial receives a fresh directory
populated only from hash-checked declared task inputs. Condition B installs the
hash-pinned skill and gets the host-configured Marginal server. Condition A does
not receive that server or skill. Failed, timed-out, cancelled, and incomplete
trials remain evidence and are not silently dropped.

Budget scopes are explicit: each task budget caps that task's aggregate runs
within one condition, while each condition budget caps the whole arm. Runtime
and token ceilings are per trial; total tokens, trial count, and cost are
aggregated at the task and arm levels. The host authorization separately caps
the combined proposed cost and model-trial count across A and B. These are
preflight and observed-usage checks; they cannot cap charges inside an
already-running provider request.

## Holdout and execution limits

The task fixtures keep optimization, holdout, and final-evaluation files in
separate locations. The task export omits evaluator references and scoring
policy. `evaluation/tasks/README.md` documents the critical limitation: the
fixtures are in the repository, so an agent with repository-wide read access
could inspect their holdouts. They are not secret or secure holdouts. A pilot
must execute from a separate fresh workspace and the installed Codex sandbox
must be verified to deny access to the repository and evaluator store before
the data can be considered protected. The harness does not claim that a
subprocess or Docker is complete security isolation.

The independent scoring helpers accept observations from a trusted evaluator,
check evaluator-data path containment and hashes, calculate objective direction
and constraints, and never run candidate code. Candidate execution still
requires host review and explicit approval under the existing approval model.
An MCP request or agent-generated candidate cannot approve its own code.

The Codex CLI currently exposes JSONL events and a workspace-write sandbox flag.
The adapter starts it with a fresh workspace, `--ignore-user-config`, and an
explicit model, recording redacted events and token counts when usage telemetry
is supplied. Its documented CLI has no hard per-trial token ceiling. A wall-clock
limit is enforced; observed token and cost limits are checked after a run, not
atomically during a model request. Therefore no paid pilot may start until the
host approves a concrete exposure and budget, and the report must say when
provider billing telemetry is unavailable. The configured cost ceiling is not
a hard guarantee against an in-flight provider charge.

## Pilot design

`evaluation/configs/pilot.toml` specifies six task categories, three independent
repetitions per task for each agent condition, and a deterministic order seed.
That is 18 Condition A plus 18 Condition B trials, exactly 36 planned model
trials and the approved maximum. Condition C is excluded from this pilot and
remains an independently available deterministic baseline. The separate
Condition C adapter evaluates two fixed trusted strategies
for each of six task categories (12 deterministic candidate evaluations), using
three measurements per optimization case. It reads only hash-checked optimization
data and does not execute agent-produced code. No Condition C pilot execution has
occurred, and it does not count toward the 36 agent trials.

Before launching any pilot trial, record and approve the exact Codex model
identifier and provider-resolved version, reasoning setting, client version,
MCP server and skill hashes, repository commit, environment fingerprint, trial
and runtime ceilings, and the actual subscription execution boundary. The
owner-approved boundary is the existing ChatGPT subscription only: no paid API,
purchased credits, or automatic billing, and $0 additional monetary spend.
Unknown provider billing telemetry remains unknown, not zero. Stop if the
subscription reports usage exhaustion; do not silently switch authentication or
expand a budget. The 120-trial expanded study requires a separate protocol and
fresh explicit authorization.

## Outcomes and analysis

The six categories are algorithms, ML inference, databases, numerical
computation, concurrency, and data processing. Each task declares correctness,
objective direction, hard constraints, split references, provenance, and a
budget. A human or independent evaluator validates final artifacts without
accepting self-reported performance claims.

Primary comparisons are paired by task and repetition. Numeric statistics
operate on task-level aggregates rather than treating timing repetitions as
independent tasks. The statistics module provides descriptive means, medians,
sample standard deviations, seeded paired bootstrap intervals, absolute and
relative effects, effect sizes, and task-level wins/ties/losses. Binary paired
outcomes use an exact McNemar test. Fewer than five matched tasks are marked
insufficient for inference; six pilot tasks still support only an exploratory
result, not broad claims. Tail latency needs enough observations and will be
reported unavailable where the sample is too small.

## Local checks

Run fixture checks without invoking an agent or candidate:

```powershell
uv run python -m unittest discover -s evaluation/tasks -p 'test_*.py'
uv run pytest tests/unit/test_evaluation_contracts.py tests/unit/test_evaluation_scoring.py tests/unit/test_evaluation_statistics.py tests/unit/test_evaluation_conditions_workspace_codex.py
```

These checks validate schemas, hashes, task fixtures, isolation exports,
redaction, scoring logic, and statistical calculations. They do not constitute
real Codex trials or measured Marginal benefits.
