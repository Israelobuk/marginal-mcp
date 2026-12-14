"""Fail-closed, configuration-backed M14 pilot orchestration.

This module does not make model calls during preflight. It verifies the approved
M11 workload over the real MCP stdio transport and can coordinate one matched
pair through the existing evaluation harness after every launch gate is open.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import random
import sys
import tempfile
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from marginal.config import load_config
from marginal.core.approval import ApprovalRegistry
from marginal_evaluation.harness import EvaluationHarness, PlannedTrial, TrialExecution
from marginal_evaluation.provenance import canonical_fingerprint

WORKLOAD_ID = "m11-transaction-event-aggregation-v1"
WORKLOAD_SHA256 = "91ec54077b410d25cb565b67e0c9406da2faa380e05e2e74ad5f8a16f0e4a22f"
EXPECTED_CANDIDATES = {"materialized", "fused", "chunked", "sorted_groups"}
EXPECTED_TOOLS = {
    "list_workloads",
    "describe_workload",
    "list_candidates",
    "create_session",
    "register_candidate",
    "benchmark",
    "compare",
    "optimize",
    "suggest_experiment",
    "suggest_adaptive_experiment",
    "suggest_adaptive_configuration",
    "validate",
    "get_session",
}
OBJECTIVES = {
    "function_latency_ms": "minimize",
    "process_latency_ms": "minimize",
    "cpu_seconds": "minimize",
    "peak_rss_bytes": "minimize",
}
OBJECTIVE_METRICS = {
    "function_latency_ms": "ms",
    "process_latency_ms": "ms",
    "cpu_seconds": "s",
    "peak_rss_bytes": "bytes",
}
METRICS = {
    "function_latency_ms": "ms",
    "process_latency_ms": "ms",
    "cpu_seconds": "s",
    "peak_rss_bytes": "bytes",
    "function_throughput_per_second": "events/s",
    "process_throughput_per_second": "events/s",
}
_CONFIG_KEYS = {
    "protocol_version",
    "agent_client",
    "workload_id",
    "manifest_sha256",
    "conditions",
    "matched_pair_count",
    "maximum_real_agent_trials",
    "max_runtime_per_trial_seconds",
    "max_cumulative_trial_runtime_seconds",
    "randomized_arm_order",
    "task_prompt",
    "condition_a",
    "condition_b",
    "optimization_policy",
    "adaptive_arm",
    "objectives",
    "secondary_measurements",
    "correctness_required",
    "pareto_frontier_authoritative",
    "force_unique_winner",
    "additional_spend_limit_cad",
    "subscription_only",
    "paid_api_allowed",
    "openai_api_key_allowed",
    "codex_api_key_allowed",
    "purchased_credits_allowed",
    "automatic_credit_reload_allowed",
    "usage_reset_purchase_allowed",
    "subscription_upgrade_allowed",
    "external_paid_provider_allowed",
    "paid_fallback_allowed",
    "stop_at_subscription_exhaustion",
    "provider_enforced_zero_spend_verified",
    "launch_gate",
    "agent_trials_run",
    "model_calls_run",
    "benchmark_studies_run",
}


@dataclass(frozen=True, slots=True)
class M14PilotConfig:
    """Validated limits read from the reviewed M14 TOML file."""

    values: Mapping[str, Any]
    path: Path

    @property
    def zero_spend_verified(self) -> bool:
        return self.values["provider_enforced_zero_spend_verified"] is True


@dataclass(frozen=True, slots=True)
class M14PairResult:
    """Persistable result from the one allowed pair and trusted holdout step."""

    schedule_path: Path
    trials: tuple[TrialExecution, ...]
    holdout_validation: Mapping[str, Any] | None


def load_m14_config(path: str | Path) -> M14PilotConfig:
    """Load the exact pilot policy and reject missing, extra, or relaxed fields."""

    source = Path(path)
    if source.is_symlink() or not source.is_file():
        raise PermissionError("M14 policy must be a regular, non-symlink TOML file")
    try:
        values = tomllib.loads(source.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError("M14 policy TOML is unreadable or malformed") from exc
    if set(values) != _CONFIG_KEYS:
        missing = sorted(_CONFIG_KEYS - set(values))
        extra = sorted(set(values) - _CONFIG_KEYS)
        raise ValueError(
            f"M14 policy keys differ from reviewed schema: missing={missing}, extra={extra}"
        )
    exact: dict[str, object] = {
        "protocol_version": "1.0",
        "agent_client": "codex",
        "workload_id": WORKLOAD_ID,
        "manifest_sha256": WORKLOAD_SHA256,
        "conditions": ["A", "B"],
        "matched_pair_count": 1,
        "maximum_real_agent_trials": 2,
        "max_runtime_per_trial_seconds": 600,
        "max_cumulative_trial_runtime_seconds": 1200,
        "randomized_arm_order": True,
        "task_prompt": "identical neutral task for both conditions; do not name Marginal or prescribe tool calls",
        "condition_a": "Codex without Marginal MCP; ordinary benchmarking and profiling remain available",
        "condition_b": "Codex with the approved live Marginal MCP server; no Marginal skill injected",
        "optimization_policy": "existing exhaustive or predeclared fixed-budget workflow",
        "adaptive_arm": False,
        "objectives": [f"{name}:{direction}" for name, direction in OBJECTIVES.items()],
        "secondary_measurements": [
            "function_throughput_per_second",
            "process_throughput_per_second",
        ],
        "correctness_required": True,
        "pareto_frontier_authoritative": True,
        "force_unique_winner": False,
        "additional_spend_limit_cad": 0.0,
        "subscription_only": True,
        "paid_api_allowed": False,
        "openai_api_key_allowed": False,
        "codex_api_key_allowed": False,
        "purchased_credits_allowed": False,
        "automatic_credit_reload_allowed": False,
        "usage_reset_purchase_allowed": False,
        "subscription_upgrade_allowed": False,
        "external_paid_provider_allowed": False,
        "paid_fallback_allowed": False,
        "stop_at_subscription_exhaustion": True,
        "launch_gate": "closed until exact host launch environment, integrated isolation, subscription quota boundary, and absence of paid fallback are verified",
        "agent_trials_run": 0,
        "model_calls_run": 0,
        "benchmark_studies_run": 0,
    }
    for key, expected in exact.items():
        if values.get(key) != expected or type(values.get(key)) is not type(expected):
            raise PermissionError(
                f"M14 policy violates the reviewed restriction: {key}"
            )
    if type(values.get("provider_enforced_zero_spend_verified")) is not bool:
        raise ValueError("M14 zero-spend verification field must be boolean")
    if values["provider_enforced_zero_spend_verified"]:
        # The flag is an assertion, not evidence. Require a separate reviewed
        # readiness record before this policy can authorize any model process.
        raise PermissionError(
            "M14 policy flag cannot establish provider-enforced zero spend by itself"
        )
    return M14PilotConfig(dict(values), source.resolve(strict=True))


def treatment_mcp_config(command: str, args: list[str]) -> dict[str, object]:
    """Expose approved Marginal tools while withholding agent access to holdout validation."""

    if not command or "\x00" in command or any("\x00" in item for item in args):
        raise ValueError("M14 MCP command is invalid")
    return {
        "name": "marginal",
        "command": command,
        "args": list(args),
        "disabled_tools": ["validate"],
    }


def randomized_pair_order(seed: int) -> tuple[str, str]:
    """Choose and retain one randomized A/B order without scheduling retries."""

    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**32:
        raise ValueError("M14 randomization seed must be an unsigned 32-bit integer")
    arms = ["A", "B"]
    random.Random(seed).shuffle(arms)
    return arms[0], arms[1]


def verify_independent_holdout(task: Any, evaluator_root: str | Path) -> dict[str, str]:
    """Hash-check a holdout for trusted post-trial evaluation without exporting it."""

    from marginal_evaluation.conditions import agent_visible_payload
    from marginal_evaluation.scoring import load_evaluator_data

    visible = json.dumps(agent_visible_payload(task), sort_keys=True)
    if (
        task.independent_holdout_ref.path in visible
        or task.final_evaluation_ref.path in visible
    ):
        raise PermissionError(
            "agent-visible task payload includes evaluator-owned data"
        )
    optimization = load_evaluator_data(evaluator_root, task.optimization_dataset_ref)
    holdout = load_evaluator_data(evaluator_root, task.independent_holdout_ref)
    final = load_evaluator_data(evaluator_root, task.final_evaluation_ref)
    if not isinstance(optimization, list) or not optimization:
        raise ValueError("optimization data must be a non-empty JSON case list")
    if not isinstance(holdout, list) or not holdout:
        raise ValueError("independent holdout must be a non-empty JSON case list")
    if not isinstance(final, list) or not final:
        raise ValueError("final evaluation data must be a non-empty JSON case list")

    def digest(value: Any) -> str:
        return hashlib.sha256(
            json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()

    optimization_cases = {digest(case) for case in optimization}
    holdout_cases = {digest(case) for case in holdout}
    final_cases = {digest(case) for case in final}
    if (
        optimization_cases & holdout_cases
        or optimization_cases & final_cases
        or holdout_cases & final_cases
    ):
        raise ValueError(
            "optimization, holdout, and final-evaluation cases must be disjoint"
        )
    return {
        "optimization_sha256": digest(optimization),
        "holdout_sha256": digest(holdout),
        "final_sha256": digest(final),
    }


def plan_m14_pair(
    harness: EvaluationHarness, *, seed: int
) -> tuple[PlannedTrial, PlannedTrial]:
    """Use the existing harness to plan exactly one randomized matched pair."""

    trials = harness.plan(repetitions=1, randomization_seed=seed)
    if len(trials) != 2:
        raise ValueError(
            "M14 requires one evaluation task and exactly two planned trials"
        )
    first, second = trials
    if (
        {first.arm.value, second.arm.value} != {"A", "B"}
        or first.task_id != second.task_id
        or first.pair_key != second.pair_key
        or first.seed != second.seed
        or first.order_index + 1 != second.order_index
    ):
        raise ValueError("existing harness did not produce one matched A/B pair")
    return first, second


def run_m14_pair(
    policy: M14PilotConfig,
    harness: EvaluationHarness,
    *,
    seed: int,
    execute_trial: Callable[[PlannedTrial], TrialExecution],
    schedule_path: str | Path,
    validate_holdout: Callable[[tuple[TrialExecution, ...]], Mapping[str, Any]],
) -> M14PairResult:
    """Run at most one pair through the existing harness after all gates pass.

    The callback is invoked once per planned arm, in the recorded random order.
    Failed, timed-out, or cancelled first trials terminate the pair; no retry or
    replacement trial is scheduled. No model call is made by this function
    unless an external caller deliberately supplies the authorized callback.
    """

    policy = load_m14_config(policy.path)
    if not policy.zero_spend_verified:
        raise PermissionError(
            "M14 execution gate is closed: $0.00 CAD boundary is unverified"
        )
    authorization = harness.authorization
    if authorization is None or authorization.billing_mode != "existing_subscription":
        raise PermissionError(
            "M14 requires the existing-subscription authorization path"
        )
    if (
        authorization.approved_trial_count != 2
        or authorization.approved_max_trial_runtime_seconds > 600
        or authorization.approved_max_total_trial_runtime_seconds > 1200
        or authorization.approved_max_cost_usd != 0
    ):
        raise PermissionError("host authorization exceeds the M14 trial or spend limit")
    trials = plan_m14_pair(harness, seed=seed)
    schedule = Path(schedule_path)
    if schedule.is_symlink() or schedule.exists():
        raise PermissionError(
            "M14 randomized schedule must be written to a new regular path"
        )
    schedule.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "protocol": "m14-matched-pair-v1",
        "randomization_seed": seed,
        "workload_id": policy.values["workload_id"],
        "manifest_sha256": policy.values["manifest_sha256"],
        "trial_order": [
            {
                "trial_id": str(trial.trial_id),
                "arm": trial.arm.value,
                "task_id": str(trial.task_id),
                "pair_key": trial.pair_key,
                "seed": trial.seed,
                "order_index": trial.order_index,
            }
            for trial in trials
        ],
    }
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(schedule, flags, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, sort_keys=True, separators=(",", ":"))
        stream.write("\n")
    harness.authorize_plan(trials)
    outcomes: list[TrialExecution] = []
    elapsed = 0.0
    for trial in trials:
        outcome = execute_trial(trial)
        outcomes.append(outcome)
        if not math.isfinite(outcome.duration_seconds) or outcome.duration_seconds < 0:
            raise ValueError("M14 trial duration must be finite and non-negative")
        elapsed += outcome.duration_seconds
        if elapsed > 1200:
            raise PermissionError("M14 cumulative trial runtime exceeded 1,200 seconds")
        if outcome.duration_seconds > 600 or outcome.status.value != "completed":
            break
    holdout_result = (
        dict(validate_holdout(tuple(outcomes)))
        if len(outcomes) == 2
        and all(item.status.value == "completed" for item in outcomes)
        else None
    )
    return M14PairResult(schedule.resolve(strict=True), tuple(outcomes), holdout_result)


def verify_m14_policy_environment(policy: M14PilotConfig) -> tuple[str, ...]:
    """Return blocking reasons for the local no-model preflight."""

    blockers: list[str] = []
    if sys.platform != "linux":
        blockers.append(
            "M14 integrated execution preflight requires the approved Linux host"
        )
    present = [
        name for name in ("OPENAI_API_KEY", "CODEX_API_KEY") if name in os.environ
    ]
    if present:
        blockers.append(
            "paid API key variables must be absent from the exact launch environment"
        )
    if not policy.zero_spend_verified:
        blockers.append(
            "subscription exhaustion behavior and no-paid-fallback boundary remain unverified"
        )
    return tuple(blockers)


def _payload(result: Any) -> dict[str, Any]:
    if result.isError:
        raise PermissionError("M14 read-only MCP preflight call failed")
    structured = result.structuredContent
    if isinstance(structured, dict):
        return structured
    for item in result.content:
        text = getattr(item, "text", None)
        if isinstance(text, str):
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
    raise ValueError("M14 MCP response did not contain a structured object")


async def discover_approved_workload(
    repository_root: str | Path,
    host_config: str | Path,
) -> dict[str, Any]:
    """Read-only discovery through the actual Marginal MCP stdio server."""

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    root = Path(repository_root).resolve(strict=True)
    config_path = Path(host_config).resolve(strict=True)
    config = load_config(config_path)
    pin = next(
        (entry for entry in config.approved_manifests if entry.id == WORKLOAD_ID),
        None,
    )
    if pin is None or pin.sha256 != WORKLOAD_SHA256:
        raise PermissionError("M11 workload is not pinned to the owner-approved digest")
    actual_digest = hashlib.sha256(pin.path.read_bytes()).hexdigest()
    if actual_digest != WORKLOAD_SHA256:
        raise PermissionError("M11 approved manifest fingerprint does not match disk")
    manifest = json.loads(pin.path.read_text(encoding="utf-8"))
    if (
        manifest.get("workload_id") != WORKLOAD_ID
        or set(manifest.get("candidates", {})) != EXPECTED_CANDIDATES
    ):
        raise PermissionError(
            "M11 candidate set differs from the approved four implementations"
        )
    if (
        manifest.get("metrics") != METRICS
        or manifest.get("evaluator", {}).get("type") != "exact"
    ):
        raise PermissionError(
            "M11 metrics, units, or exact evaluator differ from approval"
        )
    if set(manifest.get("splits", {})) != {"optimization", "holdout"}:
        raise PermissionError(
            "M11 must declare separate optimization and holdout splits"
        )
    approval = ApprovalRegistry(config)
    snapshots = {
        candidate: approval.approve_candidate(WORKLOAD_ID, candidate, {})
        for candidate in sorted(EXPECTED_CANDIDATES)
    }
    for candidate, snapshot in snapshots.items():
        if snapshot.manifest_hash != WORKLOAD_SHA256:
            raise PermissionError(
                f"M11 candidate fingerprint check failed: {candidate}"
            )
    pinned_data = next(iter(snapshots.values())).data_artifacts
    optimization_path = manifest["splits"]["optimization"]
    holdout_path = manifest["splits"]["holdout"]
    optimization_cases = json.loads(pinned_data[optimization_path])
    holdout_cases = json.loads(pinned_data[holdout_path])

    def canonical(value: Any) -> str:
        return json.dumps(value, sort_keys=True, separators=(",", ":"))

    if not isinstance(optimization_cases, list) or not isinstance(holdout_cases, list):
        raise PermissionError("M11 split data must be JSON case lists")
    if {canonical(item) for item in optimization_cases} & {
        canonical(item) for item in holdout_cases
    }:
        raise PermissionError("M11 optimization and holdout cases overlap")

    environment = {
        key: os.environ[key]
        for key in (
            "PATH",
            "HOME",
            "LANG",
            "LC_ALL",
            "TMPDIR",
            "SYSTEMROOT",
            "WINDIR",
            "TEMP",
            "TMP",
        )
        if key in os.environ
    }
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "marginal", "serve", "--config", str(config_path)],
        cwd=str(root),
        env=environment,
    )
    async with stdio_client(parameters) as (read_stream, write_stream):  # noqa: SIM117
        async with ClientSession(read_stream, write_stream) as client:
            await client.initialize()
            tools = await client.list_tools()
            names = [tool.name for tool in tools.tools]
            if set(names) != EXPECTED_TOOLS or len(names) != len(EXPECTED_TOOLS):
                raise PermissionError(
                    "live Marginal MCP tool catalog differs from protocol v1"
                )
            catalog = _payload(await client.call_tool("list_workloads", {"limit": 100}))
            items = catalog.get("items")
            if (
                not isinstance(items, list)
                or len(items) != 1
                or items[0].get("workload_id") != WORKLOAD_ID
            ):
                raise PermissionError(
                    "M14 requires an isolated MCP catalog containing only the approved M11 workload"
                )
            detail = _payload(
                await client.call_tool(
                    "describe_workload", {"workload_ref": WORKLOAD_ID}
                )
            )
            workload = detail.get("workload")
            if not isinstance(workload, dict):
                raise TypeError("MCP workload description is malformed")
            if (
                workload.get("manifest_hash") != WORKLOAD_SHA256
                or workload.get("approval_status") != "approved"
            ):
                raise PermissionError(
                    "live MCP workload digest or approval status differs"
                )
            if workload.get("compatibility_status") != "no_compatible_history":
                raise PermissionError(
                    "M14 MCP database contains compatible historical evidence"
                )
            if set(workload.get("splits", [])) != {"optimization", "holdout"}:
                raise PermissionError(
                    "live MCP workload does not expose both approved split names"
                )
            metric_map = {
                entry[0]: entry[1]
                for entry in workload.get("metrics", [])
                if isinstance(entry, list) and len(entry) == 2
            }
            if (
                metric_map != OBJECTIVE_METRICS
                or workload.get("evaluation_method") != "exact"
            ):
                raise PermissionError(
                    "live MCP metric names, units, or evaluator differ: "
                    f"metrics={metric_map}, evaluator={workload.get('evaluation_method')}"
                )
            candidate_page = _payload(
                await client.call_tool(
                    "list_candidates", {"workload_ref": WORKLOAD_ID, "limit": 100}
                )
            )
            candidates = candidate_page.get("items")
            if (
                not isinstance(candidates, list)
                or {item.get("implementation_ref") for item in candidates}
                != EXPECTED_CANDIDATES
            ):
                raise PermissionError(
                    "live MCP candidate discovery differs from the approved set"
                )
            if any(
                item.get("approval_status") != "approved"
                or item.get("compatible_history_available")
                or item.get("session_count") != 0
                or item.get("candidate_count") != 0
                for item in candidates
            ):
                raise PermissionError("candidate history state is not clean for M14")
            schema = [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "inputSchema": tool.inputSchema,
                }
                for tool in sorted(tools.tools, key=lambda item: item.name)
            ]
            return {
                "workload_id": WORKLOAD_ID,
                "manifest_sha256": WORKLOAD_SHA256,
                "candidate_ids": sorted(EXPECTED_CANDIDATES),
                "mcp_tools": names,
                "mcp_tool_schema_sha256": canonical_fingerprint(schema),
                "treatment_disabled_tools": ["validate"],
                "historical_compatible_evidence": False,
                "candidate_execution_performed": False,
                "session_created": False,
            }


async def validate_candidate_after_agent(
    client: Any,
    *,
    session_id: str,
    candidate_id: str,
    request_id: str,
) -> dict[str, Any]:
    """Run MCP holdout validation after the evaluated Codex process has exited.

    The MCP server rechecks candidate approval and uses its manifest-pinned
    holdout. The caller must retain this response in trusted evidence and must
    never return it to the evaluated agent.
    """

    if not session_id or not candidate_id or not request_id:
        raise ValueError("post-trial holdout validation identifiers are required")
    payload = _payload(
        await client.call_tool(
            "validate",
            {
                "session_id": session_id,
                "candidate_id": candidate_id,
                "request_id": request_id,
            },
        )
    )
    if "experiment_id" not in payload or "execution_status" not in payload:
        raise ValueError("MCP holdout response lacks persisted execution evidence")
    return payload


def main(argv: list[str] | None = None) -> int:
    """Run no-model policy checks; actual trial execution is a separate API call."""

    import argparse

    parser = argparse.ArgumentParser(prog="marginal-m14-pilot")
    parser.add_argument(
        "--policy", type=Path, default=Path("evaluation/configs/m14-codex-pilot.toml")
    )
    parser.add_argument("--repository", type=Path, default=Path.cwd())
    parser.add_argument("--host-config", type=Path)
    parser.add_argument("--codex-executable", default="codex")
    args = parser.parse_args(argv)
    try:
        policy = load_m14_config(args.policy)
        blockers = list(verify_m14_policy_environment(policy))
        report: dict[str, Any] = {
            "preflight_only": True,
            "model_calls": 0,
            "candidate_benchmarks": 0,
            "policy_sha256": hashlib.sha256(policy.path.read_bytes()).hexdigest(),
            "blockers": blockers,
        }
        if args.host_config is None:
            blockers.append("host-owned Marginal config path is required")
        elif sys.platform == "linux":
            report["mcp"] = asyncio.run(
                discover_approved_workload(args.repository, args.host_config)
            )
            from marginal_evaluation.codex import require_chatgpt_subscription_auth
            from marginal_evaluation.isolation import (
                evaluation_protected_paths,
                temporary_m10_permission_profile,
                verify_mxc_deny_read,
            )

            require_chatgpt_subscription_auth(args.codex_executable)
            codex_home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
            auth_file = codex_home / "auth.json"
            if auth_file.is_symlink() or not auth_file.is_file():
                blockers.append(
                    "file-backed Codex auth path is unavailable for deny-read verification"
                )
            else:
                with tempfile.TemporaryDirectory(prefix="m14-preflight-") as temporary:
                    root = Path(temporary)
                    workspace_a = root / "arm-a"
                    workspace_b = root / "arm-b"
                    workspace_a.mkdir()
                    workspace_b.mkdir()
                    sentinel_a = workspace_a / "opposite-arm-canary.txt"
                    sentinel_b = workspace_b / "opposite-arm-canary.txt"
                    sentinel_a.write_text("protected arm A", encoding="utf-8")
                    sentinel_b.write_text("protected arm B", encoding="utf-8")
                    base_targets = evaluation_protected_paths(
                        args.repository.resolve(strict=True)
                    )
                    canaries = []
                    for arm, workspace, opposite in (
                        ("a", workspace_a, sentinel_b),
                        ("b", workspace_b, sentinel_a),
                    ):
                        with temporary_m10_permission_profile(
                            f"marginal_m14_preflight_{arm}"
                        ) as profile:
                            canaries.append(
                                verify_mxc_deny_read(
                                    args.codex_executable,
                                    profile,
                                    workspace,
                                    (*base_targets, opposite),
                                )
                            )
                versions = {str(item["codex_cli_version"]) for item in canaries}
                if versions != {"0.177.4"}:
                    blockers.append(
                        "Codex CLI version differs from the owner-reviewed 0.177.4"
                    )
                report["codex_version"] = (
                    next(iter(versions)) if len(versions) == 1 else None
                )
                report["isolation"] = [
                    {
                        "backend": item["backend"],
                        "canary": item["canary"],
                        "protected_path_count": item["protected_path_count"],
                    }
                    for item in canaries
                ]
                if any(item.get("canary") != "denied" for item in canaries):
                    blockers.append("integrated Codex deny-read canary failed")
        else:
            blockers.append("live Marginal MCP preflight was not run on this platform")
        report["ready"] = not blockers
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0 if not blockers else 2
    except (OSError, ValueError, PermissionError, RuntimeError) as exc:
        print(
            json.dumps({"ready": False, "model_calls": 0, "error": str(exc)}, indent=2)
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
