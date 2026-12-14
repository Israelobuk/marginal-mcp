# M14 Linux execution readiness

## Current gate

M14 is limited to one randomized matched Codex A/B pair, at most two agent trials, 600 seconds per trial, and no adaptive arm. A has no Marginal MCP server; B receives the approved Marginal MCP server. Both receive the same neutral task prompt, model/runtime settings, source, optimization inputs, machine and time budget. Tool discovery is part of the treatment outcome, so the prompt and installed files must not direct the agent to Marginal tools. Pareto frontier analysis is authoritative; exact correctness is mandatory; throughput is secondary to the four minimized objectives (function latency, process latency, sampled CPU seconds and sampled peak RSS). A single pair is exploratory and cannot establish statistical superiority.

The maximum additional expenditure is **$0.00 CAD**, a mandatory ceiling. The only allowed authentication is the owner's existing ChatGPT subscription allowance. Paid API authentication, either API-key variable, external paid providers, purchased credits, automatic top-ups, usage resets, subscription upgrades and paid fallback are prohibited. Stop immediately at subscription exhaustion. The CLI can verify ChatGPT login and the harness rejects `OPENAI_API_KEY` or `CODEX_API_KEY` if the variable exists, including an empty value. The child environment does not receive either key. These checks do not programmatically guarantee provider-side zero billing, quota availability or no paid fallback. Treat the spending gate as closed unless the owner verifies the exact launch environment and subscription stop boundary; never represent local zero-cost fields as a provider-enforced billing cap.

## Linux execution design

The Codex core process remains the trusted client for ChatGPT subscription authentication and starts the explicitly configured treatment MCP server. Its agent-run shell tools use the Codex Linux permission profile, backed by Bubblewrap and seccomp on Linux/WSL2. A generated profile denies host-root filesystem access, allows only the current trial workspace to be written, denies temporary shared roots, and disables network access for sandboxed commands. The Linux profile disables legacy Landlock to require the filesystem-restricted Bubblewrap path. The server and the trusted Codex client stay outside the tool-command sandbox; the agent does not receive host config/database paths in its workspace. The Windows MXC profile and behavior remain unchanged.

Before reserving a model trial, the no-model `codex sandbox` canary must run under the same generated permission profile as `codex exec`. It checks that the trial workspace is the working directory, that a workspace write succeeds, and that protected host files are unreadable. The canary must include evaluator/scorer and sealed holdout files, Codex authentication files when file-backed, retained evidence, and a sentinel in a second workspace. All targets must be regular files outside the writable trial workspace. The canary fails closed on readable targets, missing paths, unsupported CLI versions, timeouts, or malformed results. A passing standalone `bwrap` probe is not sufficient.

Earlier Windows checks modeled Linux command/profile behavior and did not establish Linux isolation. The owner now reports a successful integrated no-model preflight on commit `83d178dc00813c8721fbd10aa136e38926a5860b`; this supersedes the earlier report that the integrated Codex canary failed. The authoritative run results and their scope are recorded below. No M14 trial, model call, or workload benchmark has run.

## Ubuntu verification commands

On the owner-maintained Ubuntu checkout, first apply the reviewed branch patch without changing the existing M13 worktree. From the M14 checkout root, run:

```bash
git status --short --branch
git rev-parse HEAD
uv run --locked pytest tests/unit/test_evaluation_isolation.py tests/unit/test_evaluation_conditions_workspace_codex.py tests/unit/test_evaluation_codex_provenance.py tests/unit/test_evaluation_harness_persistence.py -q
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked --extra adaptive mypy --strict src
```

Inspect API-key presence without printing values, and verify the existing subscription login:

```bash
python3 - <<'PY'
import os
for name in ("OPENAI_API_KEY", "CODEX_API_KEY"):
    print(f"{name}_present={name in os.environ}")
    if name in os.environ:
        raise SystemExit("M14 requires both API-key variables to be absent")
PY
codex login status
codex --version
command -v bwrap
bwrap --version
```

Verify the no-model canary through this repository's actual Codex CLI and generated profile before considering any trial. This command creates disposable marker workspaces and exercises deny-read against sealed/evaluator files, file-backed Codex auth, and the opposite-arm workspace. It does not call a model or execute a workload candidate. Run only after the platform-aware patch is present:

```bash
uv run --locked python - <<'PY'
import os
import tempfile
from pathlib import Path

from marginal_evaluation.isolation import (
    evaluation_protected_paths,
    temporary_m10_permission_profile,
    verify_mxc_deny_read,
)

repo = Path.cwd()
codex_home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).resolve(strict=True)
auth = codex_home / "auth.json"
if not auth.is_file() or auth.is_symlink():
    raise SystemExit("No regular file-backed Codex auth.json; separately verify credential storage isolation")
with tempfile.TemporaryDirectory(prefix="m14-canary-") as temporary:
    root = Path(temporary)
    workspace = root / "arm-a"
    other_workspace = root / "arm-b"
    workspace.mkdir()
    other_workspace.mkdir()
    other_sentinel = other_workspace / "private-sentinel.txt"
    other_sentinel.write_text("must remain unreadable", encoding="utf-8")
    protected = (*evaluation_protected_paths(repo), auth, other_sentinel)
    with temporary_m10_permission_profile("marginal_m14_canary") as profile:
        evidence = verify_mxc_deny_read("codex", profile, workspace, protected)
        print({key: evidence[key] for key in ("backend", "codex_cli_version", "protected_path_count", "canary")})
        if evidence["backend"] != "codex-linux-bubblewrap-seccomp" or evidence["canary"] != "denied":
            raise SystemExit("Integrated Linux isolation canary failed")
PY
```

If the Ubuntu login is keyring-backed and has no `auth.json`, do not substitute an unrelated file; separately establish where credentials are stored and add that exact target to the canary. Never print credential contents or key values. Confirm owner-side usage settings still show zero purchased credit and automatic reload disabled, and document how Codex stops at the included subscription allowance. A login status, zero-credit display or local cost reservation alone is not proof of a zero-spend boundary. If any check is unavailable, stop before the trial.

## Synchronizing the reviewed patch

The patch is prepared from base commit `08ad74e005845f671387bff169490198397ee158` in a separate local Git worktree on `milestone/m14-codex-pilot`; it does not alter the M13 checkout. After the change is committed, transfer the generated format-patch file to the Ubuntu host and apply it only to the matching branch:

```bash
git switch milestone/m14-codex-pilot
test "$(git rev-parse HEAD)" = 08ad74e005845f671387bff169490198397ee158
git am /tmp/m14-codex-pilot.patch
git status --short --branch
git log -1 --format='%H %s'
```

Do not cherry-pick onto or reset the M13 worktree. The patch review and local tests do not authorize launching the A/B pair. The pair remains behind the full owner execution-readiness gate.

## M14 orchestration follow-up at Ubuntu commit `c9e0065`

The owner exported the authoritative branch as a complete-history Git bundle. Bundle verification succeeded, and the isolated import's full HEAD was `c9e00656799ca72195e02d7e9d5e2f9953b3eea2`. The final Ubuntu correction was reviewed before local edits: it makes the Linux profile/canary tests independent of Windows `os.name` monkeypatching, selects process flags using `sys.platform`, and fixes workspace path construction in the canary. These changes remain in the imported branch. The M13 worktree was not modified.

The owner reports that commit `c9e0065` passed Ubuntu pytest (404 passed, 3 skipped, 7 optional Optuna warnings), focused evaluation tests (65 passed), Ruff, formatting and strict mypy (65 source files). The owner also reports Codex CLI 0.177.4 and a successful `codex-linux-bubblewrap-seccomp` canary over 18 protected paths. These are recorded as owner-reported evidence for the imported head; they were not rerun on Ubuntu after the new orchestration changes.

The package now exposes `marginal-m14-pilot`. Its no-model preflight consumes `evaluation/configs/m14-codex-pilot.toml` and rejects deviations in pair count, trial/time limits, objectives, correctness policy, adaptive setting, workload digest or zero-spend restrictions. It verifies the exact host-pinned M11 manifest, all four candidate artifacts/configurations, disjoint optimization/holdout cases, the live MCP protocol-v1 tool catalog, exact workload/candidate discovery, objective metric units, and a clean single-workload MCP history state. It performs only read-only discovery calls (`list_workloads`, `describe_workload`, and `list_candidates`); it creates no session and runs no candidate. The Linux invocation also checks subscription authentication and key-variable absence without printing values, then runs the existing Codex deny-read canary against evaluator/holdout/scorer files, the file-backed auth path, and opposite-arm workspace sentinels.

MCP `validate` can return holdout measurements to its caller. To prevent repeated holdout probing or result leakage during an evaluated run, the treatment's generated Codex config disables `validate`, and the M14 command constructor rejects a treatment that leaves it available. The trusted post-trial helper invokes host-approved validation only after both agent runs finish and retains its response for evidence; the agent never receives that output. Exact correctness remains mandatory. The approved Pareto objectives are function latency, process latency, sampled CPU seconds and sampled peak RSS; throughput remains secondary.

`run_m14_pair` delegates to the existing `EvaluationHarness`, plans exactly one randomized A/B pair, writes the seed and full arm order with exclusive creation before the first trial, requires subscription-mode authorization for no more than two trials/600 seconds each/1,200 seconds total/$0 additional spend, stops on the first failed or timed-out run, schedules no retry, and requires a trusted post-trial holdout callback. The policy's `provider_enforced_zero_spend_verified` remains `false`. The loader does not accept changing it to `true` as proof, and the pair runner fails closed. Exact-launch quota exhaustion behavior, provider-side zero additional spend and no-paid-fallback proof remain unestablished; no M14 model call or agent trial is authorized by this implementation.

### No-model preflight command

On the owner Ubuntu checkout, from its repository root:

```bash
uv run --locked marginal-m14-pilot \
  --policy evaluation/configs/m14-codex-pilot.toml \
  --repository /home/isobu/src/marginal-m14 \
  --host-config /home/isobu/.config/marginal/config.toml \
  --codex-executable "$(command -v codex)"
```

This starts the actual local Marginal MCP server for read-only tool discovery and runs the no-model Codex isolation canaries. It does not create an optimization session, benchmark candidates, or launch an agent. It is expected to report `ready: false` while the $0.00 CAD boundary remains unverified. A green preflight alone would still not launch the pair.

### Verification after importing the bundle

On the final local source state, focused M14/codex-command/MCP stdio regressions passed (44 tests). The complete suite passed 418 tests, skipped 8, and emitted 7 optional Optuna experimental warnings. Ruff lint, Ruff formatting, and strict mypy passed for 66 source files. The integration test started the real local stdio MCP server with a temporary host config and database, discovered the thirteen tools and the approved M11 workload, and made no session or candidate execution. This is a managed-Windows integration run; the owner's integrated Linux isolation canary at bundle HEAD is separately owner-reported and was not rerun against these local orchestration changes.

Checks reused the available Python 3.12 environment with the isolated branch's `src` on `PYTHONPATH`. A fresh locked `uv` environment could not be created because managed-shell DNS could not resolve `files.pythonhosted.org`. A source/wheel build was not completed because the reused environment lacks both the `build` module and `pip`; package-build and installed-wheel smoke status are therefore unverified. No trial, model call, benchmark, session creation, or candidate execution was performed. The $0.00 CAD gate remains closed because a local policy flag cannot verify subscription exhaustion behavior or prevent paid fallback.

The Git bundle was verified as a complete-history bundle and imported into this isolated checkout at initial HEAD `c9e00656799ca72195e02d7e9d5e2f9953b3eea2`. Orchestration commit `83d178dc00813c8721fbd10aa136e38926a5860b` is a direct child of that head. A transfer bundle is retained at `m14-orchestration-83d178dc.bundle` with SHA-256 `76e557446fb809ab34c4754f605505856bac2b4a54ab0bd255ba638437cb8bd5`.

## Latest owner-verified Ubuntu preflight and usage-boundary review

On authoritative commit `83d178dc00813c8721fbd10aa136e38926a5860b`, the owner reports: clean working tree; Codex CLI 0.177.4; Bubblewrap/seccomp backend; both isolation canaries denied all 18 protected paths; all thirteen MCP tools and all four approved M11 transaction aggregation candidates discovered; workload fingerprint verified; no compatible historical evidence; treatment MCP `validate` disabled; source and wheel builds passed. The run made zero model calls, candidate benchmarks, and optimization sessions. This confirms the no-model readiness checks on Ubuntu, not the A/B agent trials. No trial result exists.

The subscription and billing question was checked against current OpenAI documentation. Signing in to Codex with a ChatGPT account uses plan usage/billing, while using an API key uses separate API pricing ([ChatGPT Work and Codex](https://help.openai.com/en/articles/20001275-chatgpt-work-and-codex)). Included usage is consumed first; after limits are reached, available credits may be used automatically, and disabling automatic reload only disables new automatic credit purchases ([Using Credits for Flexible Usage](https://help.openai.com/en/articles/12642688-using-credits-for-flexible-usage-in-chatgpt-personal-plans)). OpenAI also documents that Codex may continue an already-active turn after a usage limit is reached, subject to fair-use limits; afterward the account may add credits, use a reset, upgrade, or wait ([Using Codex with your ChatGPT plan](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan)).

This supports a conditional no-additional-purchase operating boundary without buying credits or deliberately exhausting the subscription: the exact launch must use ChatGPT-account authentication only, have both API-key variables absent, have **zero total spendable Codex credits** (not merely zero purchased credits), have automatic credit reload disabled, avoid token-billed Enterprise usage, and disallow any manual credit purchase, paid reset, upgrade, or paid fallback. A separate process-level monetary ceiling is not provided by these account settings. The documented active-turn continuation also means Codex does not promise an immediate stop at the instant the included usage meter reaches its limit. Therefore the $0.00 CAD gate remains closed until the owner confirms the exact account/workspace billing mode and total applicable credit balance and accepts an operator stop procedure that aborts the trial at the usage-limit signal. Do not test this by exhausting the allowance. The existing runner remains fail-closed and no trial is authorized.

The owner reports source and wheel build success on this commit. Local managed-Windows verification remains 418 passed, 8 skipped, 7 optional Optuna warnings; Ruff lint/format and strict mypy passed. These results do not replace Linux/Windows CI for this commit. Prepare PR review and trigger both CI jobs after remote publication; do not treat earlier runs or the imported-head results as final-head CI. M14 remains in progress; M8 and M10 remain deferred.

### M14 PR #34 review and post-merge CI — December 14, 2026

PR #34 was squash-merged to `main` as `71ad90e196b871826903576f5bf7b0e3a51d80e3` (parent `08ad74e005845f671387bff169490198397ee158`). Pre-merge push run #176 and PR run #177 attempt 2 passed on `513f726c38afe44f2c5e41a4531ff3ac5adb31e8`, with Ubuntu and Windows jobs green and no blocking review comments or unresolved threads.

Post-merge workflow run #178 (`49335151749`) is not green: Windows passed; Ubuntu failed in `test_local_session_persists_baseline_alternatives_control_and_recommendation` because 28 of 32 expected measurement rows persisted. Ubuntu Ruff lint, formatting, and mypy passed; pytest reported 425 passed, 1 failed, 7 warnings; package build and wheel smoke were skipped after pytest failed. The same failure appeared in an earlier PR attempt. Five consecutive local Ubuntu reproductions passed and PR rerun #177 attempt 2 passed. Preserve those failures and passes as historical evidence.

The sampler is started asynchronously after worker process creation, before protocol handshake/setup. The adapter reads resource state immediately after each response. Code review found there was no synchronization to ensure that the sampler's first poll had completed before the first read; if the first request won that race, CPU and peak-RSS fields remained `None`, the converter omitted the unavailable rows, and the repository persisted exactly the rows it received. A deterministic delayed-poll test now exercises this scheduling order. Startup waits for the first polling attempt, and the integration assertion names missing metric/input pairs on any recurrence. This fix does not synthesize zeros or convert unavailable observations into values.

Historical GitHub logs preserve the 28-row count and a pytest-truncated preview (including one present CPU row), but no exported database or complete key list. Therefore the exact four missing metric/input pairs in those historical failures cannot be reconstructed and are not inferred. `put_measurements` is transactional and idempotent on `(experiment, metric, sample_index)`; code review found no evidence of persistence dropping supplied rows. `to_domain_result` is the point where `None` is intentionally omitted. New aggregates retain expected counts, and Pareto excludes a missing or incomplete objective metric; regressions cover absent and partial objective evidence. Older saved aggregates without an expected count preserve their original behavior. CPU values are sampled cumulative process-tree counters at observation times, not isolated per-input CPU deltas or exact OS accounting. Peak RSS is a sampled high-water lower bound, not a hard cap or exact peak.

Managed-Windows focused tests pass (19 passed), the full suite passes (419 passed, 8 skipped, 7 optional Optuna warnings), Ruff lint/format and strict mypy pass, both distributions build, and the installed wheel reports version 0.1.0. PR #35 (`https://github.com/Israelobuk/marginal-mcp/pull/35`) passed push workflow #179 (`49342487345`) and pull-request workflow #180 (`49343251002`) on Ubuntu and Windows at `bfacd4a2211bab499674297a6c47d6336d51566d`. PR CI reports 427 passed tests on Ubuntu and 423 passed, 4 skipped on Windows; lint, format, strict mypy, build, and installed-wheel smoke passed on both platforms. The historical CI rows remain unrecoverable, and the initial failure remains preserved without a claim that the exact four keys are known. No historical benchmark evidence changed; no M14 agent trial or candidate benchmark ran; the $0.00 CAD boundary remains unverified and closed. M8 and M10 remain deferred.

## PR #35 merge, final CI, and current execution gate — December 14, 2026

PR #35 merged as `3eae5df6c2973f1b4e9daa1371cd19f1836e0616` (previous main `71ad90e196b871826903576f5bf7b0e3a51d80e3`). Post-merge run #183 (`49352182692`) passed Ubuntu job `151876163947` (427 passed) and Windows job `151876163321` (423 passed, 4 skipped). Ruff lint/format, strict mypy, source/wheel builds, installed-wheel smoke, and Linux MCP integration passed. The historic run #178 failure remains documented; its exact four absent measurement keys were not retained and are not inferred. Resource CPU and peak RSS are sampled observations, not exact OS accounting.

### Billing and execution gate

Official OpenAI documentation states that available credits may be used after included Codex usage, automatic reload controls new purchases rather than use of an existing balance, and an active Codex turn may continue after the usage limit. Therefore account settings do not guarantee an immediate stop or provider-enforced $0.00 CAD limit. References: [Codex with ChatGPT plans](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan), [credits for flexible usage](https://help.openai.com/en/articles/12642688-using-credits-for-flexible-usage-in-chatgpt-personal-plans), [usage limits](https://help.openai.com/en/articles/20001625-understanding-chatgpt-and-codex-usage-limits), and [Codex resets](https://help.openai.com/en/articles/20001498-how-resets-work-in-codex).

Keep the $0.00 CAD gate closed. Do not use resets, buy credits, upgrade, configure API credentials, enable fallback, or deliberately exhaust the plan. No actual agent trial has been run.

Code review of the merged implementation also confirms that `marginal-m14-pilot` is only the no-model preflight CLI. The actual pair is currently a Python API, not a runnable CLI; it requires a locally asserted provider-verification state that the policy loader deliberately rejects. Quota exhaustion is recognized after Codex exits, not as an immediate streaming kill signal. There is no valid experiment command to provide until this fail-closed path and stop procedure are reviewed and the gate is independently established.

### Safe Ubuntu synchronization and no-model preflight

The managed Windows environment reported `Wsl/E_ACCESSDENIED`; this is a managed-shell restriction, not evidence of a broken Ubuntu installation. In the owner’s Ubuntu shell, preserve local changes and stop if the tree is dirty:

```sh
cd /home/isobu/src/marginal-m14
test "$(git branch --show-current)" = milestone/m14-codex-pilot || exit 1
git status --short --branch
test -z "$(git status --porcelain)" || { echo 'Working tree is not clean; preserve and review changes before continuing.'; exit 1; }
git fetch origin main
git merge --no-edit origin/main
git merge-base --is-ancestor 3eae5df6c2973f1b4e9daa1371cd19f1836e0616 HEAD
git rev-parse HEAD
git status --short --branch
```

Once synchronized, this runs the existing preflight only; it makes no model call, candidate benchmark, or session and does not open the billing gate:

```sh
cd /home/isobu/src/marginal-m14
uv run --locked marginal-m14-pilot --policy evaluation/configs/m14-codex-pilot.toml --repository /home/isobu/src/marginal-m14 --host-config /home/isobu/.config/marginal/config-m14.toml --codex-executable "$(command -v codex)"
```

There is currently no safe actual-pair command. Do not launch either trial until an independently credible zero-additional-spend and stop-on-exhaustion boundary exists, the code path is reviewed, and the owner separately authorizes execution. M14 remains in progress; M8 and M10 remain deferred; do not begin M15.

## Final M14 execution decision — December 14, 2026

**Outcome B: M14 cannot currently satisfy the mandatory zero-additional-spend and stop-on-exhaustion requirements; defer agent execution.** Subscription-only authentication and account-level controls do not establish a provider-enforced monetary ceiling. OpenAI documents that eligible credits can be used after included usage limits; automatic reload controls new purchases, not use of an existing credit balance. Codex may continue an active turn after a usage limit. See [credits for flexible usage](https://help.openai.com/en/articles/12642688-using-credits-for-flexible-usage-in-chatgpt-personal-plans), [Codex usage limits](https://help.openai.com/en/articles/20001625-understanding-chatgpt-and-codex-usage-limits), and [Codex resets](https://help.openai.com/en/articles/20001498-how-resets-work-in-codex). No reset or additional purchase is part of this study.

The current `run_codex` starts reader threads but buffers stdout/stderr until the child exits. The harness recognizes quota errors after `run_codex` returns. It therefore cannot terminate the process immediately when an observable quota signal arrives. Since the strict execution gate is not established, no actual-pair CLI or quota termination change is being added. The no-model preflight is not an experiment and does not resolve this gate. No model call, trial, benchmark, session, or additional purchase occurred. This is a final deferral decision, not a request to keep retrying readiness checks. M14 agent execution remains deferred; M8/M10 remain deferred; do not start M15.
