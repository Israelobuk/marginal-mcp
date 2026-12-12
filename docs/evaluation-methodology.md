# M10 controlled agent evaluation methodology

## Status

The harness, versioned contracts, evaluator-side scoring helpers, statistical
utilities, six local task fixtures, and fixed-strategy deterministic Condition C
adapter are implemented. No real agent or pilot Condition C trials have been
run, and this repository contains no results comparing Codex with and without
Marginal. The owner selected `gpt-6-luna` with medium reasoning and authorized
the 36-run A/B pilot with subscription-only $0 additional spend. Durable
serial budget enforcement is implemented. A no-model Windows MXC canary has
verified denied reads for all 14 repository holdout, final-evaluation,
manifest, and scorer files using Codex CLI 0.177.3; its temporary profile
denies network access, repository-root reads, and shared temporary folders,
and permits writes only in the trial workspace. The Codex 0.177.3 ChatGPT
login and inference endpoint checks also succeeded. On December 12, the same
14-file canary was revalidated with the app-bundled Codex CLI
0.177.0-alpha.2.1 under a temporary no-secret profile (profile SHA-256
`2a27c21d8d2c5bb599902d349ad9e055b5f4fc4fa5d41c5a13184248534bda9c`; protected
path fingerprint
`96f89abb2a84d15e856a9d90a23390f9635eac42a74ef8ce2c4d317b9585b343`). Its
ChatGPT login and network-only diagnostics also passed, including WebSocket
HTTP 101 and reachable provider HTTP endpoints. The globally installed `codex`
command remains 0.157.1 and is not the approved pilot executable. No model or
candidate code has run. M10 remains incomplete because Codex's available
catalog, JSONL telemetry, and generated app-server schema do not provide an
immutable provider-resolved model version or a supported pre-tool identity
gate. The current catalog entry for `gpt-6-luna` at medium effort exposes
`multi_agent_version=v2` and `comp_hash=3000`; neither is provider-served model
identity.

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
policy. `evaluation/tasks/README.md` documents that fixtures are stored in the
repository and are not protected unless the active OS sandbox denies access.
The harness now creates a temporary, no-secret MXC profile for each trial,
denies repository-root and shared-temp access, disables network access, and
allows writes only to the fresh trial workspace. Before any durable reservation
or model launch, a harmless MXC process proves it cannot read the repository
holdouts, final-evaluation files, manifest, or scorer. This host canary passed
for 14 files using CLI 0.177.3 and revalidated with app-bundled CLI
0.177.0-alpha.2.1. The harness fails closed if the CLI is older or any
protected read succeeds. The pilot must use the explicitly pinned app-bundled
executable; the PATH CLI is 0.157.1. This verified boundary is specific to the
tested Windows host and CLI; it is not a claim that subprocesses or Docker
alone provide complete isolation.

The independent scoring helpers accept observations from a trusted evaluator,
check evaluator-data path containment and hashes, calculate objective direction
and constraints, and never run candidate code. Candidate execution still
requires host review and explicit approval under the existing approval model.
An MCP request or agent-generated candidate cannot approve its own code.

The adapter starts Codex with a fresh workspace, the verified MXC permission
profile, `--ignore-user-config`, and an explicit model, recording redacted
events and token counts when usage telemetry is supplied. Its JSONL completion
events and available model catalog do not supply an immutable provider-resolved
model version. The owner-approved `gpt-6-luna` must therefore remain blocked
until that exact identity can be captured; no default or substitute model may
be used. The CLI has no hard per-trial token ceiling. Wall-clock limits are
enforced; observed token and cost limits are checked after a run, not atomically
during a provider request. The report must say when billing telemetry is
unavailable.

Do not work around the identity gap by enabling Codex's
`codex_api::responses_websocket_timing=trace` diagnostic. It records full
WebSocket payloads, and Codex's local SQLite log sink may persist trace-level
events independently of the stderr log filter. A filtered stderr reader would
not prove that raw prompts and responses were not written elsewhere. The
available app-server turn schema also lacks a provider-served model field, and
there is no verified gate that checks identity before task tools can execute.
The pilot remains stopped until a supported, safe, per-turn model identity
source is available. See the evidence links in `docs/reproducibility.md`.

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
uv run pytest tests/unit/test_evaluation_contracts.py tests/unit/test_evaluation_scoring.py tests/unit/test_evaluation_statistics.py tests/unit/test_evaluation_conditions_workspace_codex.py tests/unit/test_evaluation_isolation.py tests/unit/test_evaluation_harness_persistence.py
```

These checks validate schemas, hashes, task fixtures, isolation exports,
redaction, scoring logic, and statistical calculations. They do not constitute
real Codex trials or measured Marginal benefits.
