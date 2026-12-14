# M14 Linux execution readiness

## Current gate

M14 is limited to one randomized matched Codex A/B pair, at most two agent trials, 600 seconds per trial, and no adaptive arm. A has no Marginal MCP server; B receives the approved Marginal MCP server. Both receive the same neutral task prompt, model/runtime settings, source, optimization inputs, machine and time budget. Tool discovery is part of the treatment outcome, so the prompt and installed files must not direct the agent to Marginal tools. Pareto frontier analysis is authoritative; exact correctness is mandatory; throughput is secondary to the four minimized objectives (function latency, process latency, sampled CPU seconds and sampled peak RSS). A single pair is exploratory and cannot establish statistical superiority.

The maximum additional expenditure is **$0.00 CAD**, a mandatory ceiling. The only allowed authentication is the owner's existing ChatGPT subscription allowance. Paid API authentication, either API-key variable, external paid providers, purchased credits, automatic top-ups, usage resets, subscription upgrades and paid fallback are prohibited. Stop immediately at subscription exhaustion. The CLI can verify ChatGPT login and the harness rejects `OPENAI_API_KEY` or `CODEX_API_KEY` if the variable exists, including an empty value. The child environment does not receive either key. These checks do not programmatically guarantee provider-side zero billing, quota availability or no paid fallback. Treat the spending gate as closed unless the owner verifies the exact launch environment and subscription stop boundary; never represent local zero-cost fields as a provider-enforced billing cap.

## Linux execution design

The Codex core process remains the trusted client for ChatGPT subscription authentication and starts the explicitly configured treatment MCP server. Its agent-run shell tools use the Codex Linux permission profile, backed by Bubblewrap and seccomp on Linux/WSL2. A generated profile denies host-root filesystem access, allows only the current trial workspace to be written, denies temporary shared roots, and disables network access for sandboxed commands. The Linux profile disables legacy Landlock to require the filesystem-restricted Bubblewrap path. The server and the trusted Codex client stay outside the tool-command sandbox; the agent does not receive host config/database paths in its workspace. The Windows MXC profile and behavior remain unchanged.

Before reserving a model trial, the no-model `codex sandbox` canary must run under the same generated permission profile as `codex exec`. It checks that the trial workspace is the working directory, that a workspace write succeeds, and that protected host files are unreadable. The canary must include evaluator/scorer and sealed holdout files, Codex authentication files when file-backed, retained evidence, and a sentinel in a second workspace. All targets must be regular files outside the writable trial workspace. The canary fails closed on readable targets, missing paths, unsupported CLI versions, timeouts, or malformed results. A passing standalone `bwrap` probe is not sufficient.

The current repository tests on Windows exercise Linux command/profile construction and mocked canary results. They are simulated platform tests, not actual Linux verification. The owner reports a passing standalone Bubblewrap canary but a failing default Codex external-read canary. The integrated Codex canary, exact host-approved workload and MCP setup, key absence in the launch process, quota exhaustion behavior, and $0.00 CAD provider boundary remain to be independently verified. No M14 trial, model call, or workload benchmark has run.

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
