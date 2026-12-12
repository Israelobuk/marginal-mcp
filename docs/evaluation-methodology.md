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
candidate code has run. The owner prospectively amended the pilot on
December 12, 2026 to distinguish exploratory client-level evaluation from
confirmatory model-level evaluation. The exploratory pilot may proceed without
an immutable served-model identity after all other launch gates pass. Codex's
available catalog, JSONL telemetry, and generated app-server schema do not
expose a provider-served version; the catalog currently exposes
`multi_agent_version=v2` and `comp_hash=3000`, neither of which is that
identity. This upstream limitation remains explicit. No pilot data has been
collected under the amended protocol.

M8 remains deferred. M10 does not change Marginal's runtime or add a hosted
model/provider dependency.

## Conditions and controls

- **A:** Codex with ordinary filesystem, terminal, test, and benchmarking tools.
- **B:** the same Codex model and reasoning effort, task prompt, initial files,
  dependencies, machine, seed, time allowance, and budget, with Marginal's
  explicitly configured MCP server and pinned Marginal skill added.
- **C:** a deterministic, non-LLM task-specific reference strategy when
  applicable. This is reported separately from the A/B agent comparison.

The scheduler assigns one shared seed to each matched task/repetition block,
randomizes pair order, and counterbalances which arm runs first across the
matched pairs (nine A-first and nine B-first for the 18-pair pilot). The seed
and full schedule are recorded before execution. Each trial receives a fresh directory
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
profile, `--ignore-user-config`, and the explicit requested model, recording
redacted events and token counts when usage telemetry is supplied. For this
exploratory pilot, both conditions request `gpt-6-luna` with medium reasoning.
The exact executable, client version, binary SHA-256, available catalog
metadata, effective client configuration, timestamps, and repository commit
must be recorded. `provider_served_model_identity` is recorded as unavailable;
the requested alias is never copied into that field. A structured client
signal explicitly identifying substitution or rerouting fails that trial and
stops the pilot. Codex does not currently expose a verified per-turn model
identity or reliable reroute signal, so undetected provider-side routing
remains a possible confounder. Results therefore describe this Codex client
configuration, not an identified immutable model build. The CLI has no hard
per-trial token ceiling. Wall-clock limits are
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
The exploratory pilot does not require a per-turn served-model identity source.
The strict requirement remains in force for any future confirmatory,
model-specific evaluation. See the evidence and upstream limitation in
`docs/reproducibility.md`.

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

Before launching any exploratory pilot trial, record and approve the requested
Codex model identifier, catalog metadata, medium reasoning setting, exact
executable path and SHA-256, verified client version, MCP server and skill
hashes, repository commit, environment fingerprint, trial and runtime ceilings,
and the actual subscription execution boundary. Record provider-served model
identity as unavailable. Keep the model-version launch gate mandatory for any
future confirmatory evaluation. The
owner-approved boundary is the existing ChatGPT subscription only: no paid API,
purchased credits, or automatic billing, and $0 additional monetary spend.
Unknown provider billing telemetry remains unknown, not zero. Stop if the
subscription reports usage exhaustion; do not silently switch authentication or
expand a budget. The 120-trial expanded study requires a separate protocol and
fresh explicit authorization.

Do not relax the verified MXC isolation profile to restore model connectivity.
If the approved isolation boundary prevents the Codex client from reaching the
provider, record that as a failed preflight and stop until a secure, reviewed
boundary is available.

## Acceptance criteria and launch gates

The exploratory pilot may launch only when every criterion below passes:

1. The prospective amendment is committed and merged before any pilot data is
   collected, with this methodology, acceptance criteria, configuration and
   `PLAN.md` updated together.
2. Both conditions use requested model `gpt-6-luna`, medium reasoning, and the
   same verified Codex executable, client version, task prompts, task inputs,
   dependencies, machine and per-trial budgets. No silent model substitution
   is allowed.
3. The exact executable path, version and SHA-256 are pinned and recorded;
   current catalog metadata and effective client configuration are retained.
   Each trial records UTC timestamps and repository commit. The served-model
   identity field is explicitly unavailable and never populated from the
   requested alias.
4. Six categories have three independent matched A/B repetitions each (36
   maximum); paired seeds are shared and the 18 pairs are randomized and
   counterbalanced nine A-first/nine B-first.
5. The reviewed per-trial MXC deny-read canary passes for every protected
   manifest, holdout, final-evaluation, and scoring file before reservation.
   Each trial uses a fresh isolated workspace, with artifact hash approval,
   independent scoring and holdout protections unchanged.
6. Durable enforcement remains active for 600 seconds per trial, 21,600
   seconds cumulative trial runtime, 28,800 seconds pilot wall clock, 36 total
   trials, and $0 additional spend using the existing subscription only. No
   paid API, purchased credits or automatic billing. Stop and persist a
   terminal reason on subscription exhaustion.
7. Any structured signal of model substitution or rerouting fails that trial,
   is preserved, and stops further trials. The report states that undetected
   provider-side routing remains a possible confounder.
8. Preserve every failure, timeout and negative result; score independently;
   analyze paired task outcomes with uncertainty and report missing telemetry
   as unavailable. Make no model-specific superiority, served-model
   equivalence, or universal-improvement claim.
9. Verify that the pinned Codex client can reach its provider while running
   under the already approved isolation profile. Do not loosen isolation to
   enable connectivity; if the profile blocks inference, stop before launching
   model trials and retain the failed preflight.

For confirmatory model-specific evaluation, an immutable provider-authored
served-model version and a safe pre-tool verification gate remain mandatory.
An unavailable version fails that future launch gate.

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
