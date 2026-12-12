# M10 reproducibility record

## Current preparation

The prepared pilot is described by `evaluation/configs/pilot.toml` and
`evaluation/tasks/evaluation-manifest.json`. The task manifest fixes six
task IDs, input hashes, seeds, budgets, split references, and scoring policies.
The deterministic order seed is recorded in the pilot configuration. The
fixture checks have no dependency on an agent client and do not measure
performance.

Evaluation task files are pinned by raw-byte SHA-256 digests. `.gitattributes`
forces LF checkout for `evaluation/tasks/**`; keep these files normalized when
editing so `core.autocrlf` cannot change task fingerprints by platform.

## Reproduce local fixture and harness checks

From the repository root in PowerShell:

```powershell
uv sync --locked --all-groups
uv run python -m unittest discover -s evaluation/tasks -p 'test_*.py'
uv run pytest tests/unit/test_evaluation_contracts.py tests/unit/test_evaluation_scoring.py tests/unit/test_evaluation_statistics.py tests/unit/test_evaluation_conditions_workspace_codex.py tests/unit/test_evaluation_isolation.py tests/unit/test_evaluation_harness_persistence.py
uv run ruff check src/marginal_evaluation tests/unit/test_evaluation_*.py evaluation/tasks/test_task_suite.py
uv run mypy src/marginal_evaluation
uv build
```

The test suite must not be described as a pilot. It does not invoke Codex or
measure agent-created implementations.

## Render a retained EvaluationReport

Given a JSON `EvaluationReport` produced from independently scored evidence,
render it deterministically with:

```powershell
uv run python -m marginal_evaluation.report path\to\evaluation-report.json
```

The renderer validates the report contract and content fingerprint, lists trial
statuses and measured overhead, preserves explicit unavailable telemetry, and
prints stored task-paired comparisons without pooling repeated timings across
tasks. It does not establish that trials were real client sessions, that
holdouts were isolated, or that the pilot was authorized. Do not create a report
from fixture-agent tests and present it as real-agent evidence.

## Requirements before any pilot run

1. Choose a Codex model identifier and record its resolved version, reasoning
   effort, CLI version, exact initial prompt hash, Marginal package/commit, and
   skill/MCP configuration hashes.
2. Create and approve a host-side authorization that names the manifest hash,
   exactly 36 planned model-agent trials (18 each in A and B), a maximum of 36
   combined trials, runtime ceilings, and the execution account. The owner has
   authorized the existing ChatGPT subscription only, with $0 additional spend;
   paid API, purchased credits, and automatic billing are prohibited. Unknown
   provider cost telemetry remains unavailable, not zero. Condition C's
   deterministic adapter is excluded from this A/B pilot and is reported
   separately if later authorized.
3. Use Codex CLI 0.162.0 or newer and the temporary M10 MXC profile. Before a
   reservation or model launch, run the no-model canary from the experimental
   workspace and verify reads are denied for every manifest, holdout,
   final-evaluation, and scorer file. The profile disables network access,
   denies repository-root and shared-temp access, and permits writes only to
   the trial workspace. A failure or unsupported CLI version must stop the
   pilot before reservation.
4. Review each executable artifact and host-approve it before any independent
   benchmark execution. Do not grant approval through an MCP request.
5. Preserve the complete redacted JSONL trace, every failed trial, final
   candidate hashes, measured correctness and objective values, condition
   order, resource samples, and provenance. Mark token/cost telemetry
   unavailable when the installed client does not reliably report it. Never
   write an inferred zero.
6. Verify the client is authenticated through ChatGPT subscription and does not
   use an API key. Preserve quota/usage exhaustion as a failed trial, persist a
   terminal stop reason, and do not launch another trial after exhaustion. Do
   not infer monetary cost from unavailable telemetry.

### Model identity and diagnostic logging

The provider-resolved model must come from a provider-authored identity field,
not the requested catalog slug, `comp_hash`, or a client-side model setting.
The currently available Codex catalog, JSONL completion events, and generated
app-server turn schema do not provide that identity. The opt-in
`codex_api::responses_websocket_timing=trace` diagnostic includes full WebSocket
payloads, which can contain private request and response content. Codex may
persist trace-level events in its local SQLite log database independently of
`RUST_LOG`, and there is no verified pre-tool identity gate. Do not enable this
trace for the pilot or retain a model label extracted from it as verified
provenance. Revisit only when a supported per-turn field exposes the
provider-reported model and a test proves raw payloads are not retained.

Evidence checked 2026-12-12:

- [Codex WebSocket trace implementation](https://github.com/openai/codex/blob/main/codex-rs/codex-api/src/endpoint/responses_websocket.rs)
- [Codex trace persistence report](https://github.com/openai/codex/issues/30236)
- [Codex served-model reporting issue](https://github.com/openai/codex/issues/47779)
- [ChatGPT WebSocket missing-label report](https://github.com/openai/codex/issues/47354)

These reports do not establish the behavior of every account or build; they
are sufficient to reject trace logging as a safe, verified pilot path.

The JSONL journal is append-only and fingerprints each record. Keep the exact
manifest and report fingerprints alongside the journal. Do not edit, remove,
or omit failed evidence when preparing the final statistical report.

### Host preflight revalidation (December 12, 2026)

The current app-bundled Codex CLI is `0.177.0-alpha.2.1` and is authenticated
through ChatGPT. The no-model Windows MXC deny-read canary passed for all 14
protected files using a temporary no-secret profile. The profile SHA-256 is
`2a27c21d8d2c5bb599902d349ad9e055b5f4fc4fa5d41c5a13184248534bda9c`; the
protected-path fingerprint is
`96f89abb2a84d15e856a9d90a23390f9635eac42a74ef8ce2c4d317b9585b343`. A
network-only diagnostic also passed: the Codex WebSocket returned HTTP 101
and provider HTTP endpoints were reachable. These checks executed no model or
candidate code. The globally installed `codex` command still resolves to
`0.157.1`; any future eligible run must explicitly pin the reviewed
app-bundled executable. Exact provider-served model identity and a supported
pre-tool identity gate remain unavailable, so the pilot remains stopped. The
catalog entry for `gpt-6-luna` at medium effort currently includes
`multi_agent_version=v2` and `comp_hash=3000`; neither value identifies the
provider-served model build.
