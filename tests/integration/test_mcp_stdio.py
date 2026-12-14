"""Exercise the packaged Marginal tools through a real MCP stdio client."""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import sys
import time
from contextlib import suppress
from pathlib import Path
from typing import Any, cast

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import (
    CancelledNotification,
    CancelledNotificationParams,
    ClientNotification,
)

from marginal_evaluation.m14_pilot import discover_approved_workload

_TOOLS = {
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


def _payload(result: Any) -> dict[str, Any]:
    if result.isError:
        raise AssertionError(result.content)
    if result.structuredContent is not None:
        return cast(dict[str, Any], result.structuredContent)
    for item in result.content:
        if item.type == "text":
            value = json.loads(item.text)
            if isinstance(value, dict):
                return cast(dict[str, Any], value)
    raise AssertionError("MCP tool response did not contain a JSON object")


def test_stdio_rejects_invalid_optimize_policy_without_corrupting_session(
    tmp_path: Path, coverage_subprocess_environment: dict[str, str] | None
) -> None:
    async def exercise() -> None:
        root = Path(__file__).resolve().parents[2]
        manifest = root / "benchmarks" / "algorithms" / "manifest.json"
        manifest_hash = hashlib.sha256(manifest.read_bytes()).hexdigest()
        config = tmp_path / "host.toml"
        config.write_text(
            "\n".join(
                (
                    f"workspace_roots = [{json.dumps(str(root / 'benchmarks'))}]",
                    f"database_path = {json.dumps(str(tmp_path / 'marginal.duckdb'))}",
                    "",
                    "[[approved_manifests]]",
                    'id = "sort-v1"',
                    f"path = {json.dumps(str(manifest))}",
                    f'sha256 = "{manifest_hash}"',
                    "",
                )
            ),
            encoding="utf-8",
        )
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "marginal", "serve", "--config", str(config)],
            cwd=root,
            env=coverage_subprocess_environment,
        )
        async with (
            stdio_client(parameters) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as client,
        ):
            await client.initialize()
            result = _payload(
                await client.call_tool(
                    "create_session",
                    {
                        "name": "integer JSON budget",
                        "workload_id": "sort-v1",
                        "objectives": [
                            {
                                "metric": "function_latency_ms",
                                "direction": "minimize",
                                "unit": "ms",
                            }
                        ],
                        "budget": {
                            "max_trials": 1,
                            "max_runtime_seconds": 120,
                        },
                    },
                )
            )
            assert result["workload_id"] == "sort-v1"
            assert len(result["session_id"]) == 36

            rejected = await client.call_tool(
                "optimize",
                {
                    "session_id": result["session_id"],
                    "selection_policy": {
                        "type": "lexicographic",
                        "metrics": ["function_latency_ms", "peak_rss_bytes"],
                    },
                },
            )
            assert rejected.isError
            assert "INVALID_ARGUMENT" in str(rejected.content)

            stored = _payload(
                await client.call_tool(
                    "get_session", {"session_id": result["session_id"]}
                )
            )
            assert stored["session"]["selection_policy"] is None

    asyncio.run(exercise())


def test_m14_preflight_discovers_only_approved_workload_without_execution(
    tmp_path: Path,
) -> None:
    async def exercise() -> None:
        root = Path(__file__).resolve().parents[2]
        manifest = (
            root
            / "benchmarks"
            / "data_processing"
            / ("m11-transaction-event-aggregation-v1.manifest.json")
        )
        config = tmp_path / "m14-host.toml"
        config.write_text(
            "\n".join(
                (
                    f"workspace_roots = [{json.dumps(str(root / 'benchmarks'))}]",
                    f"database_path = {json.dumps(str(tmp_path / 'm14-clean.duckdb'))}",
                    "",
                    "[[approved_manifests]]",
                    'id = "m11-transaction-event-aggregation-v1"',
                    f"path = {json.dumps(str(manifest))}",
                    'sha256 = "91ec54077b410d25cb565b67e0c9406da2faa380e05e2e74ad5f8a16f0e4a22f"',
                    "",
                )
            ),
            encoding="utf-8",
        )
        report = await discover_approved_workload(root, config)
        assert report["workload_id"] == "m11-transaction-event-aggregation-v1"
        assert report["manifest_sha256"] == (
            "91ec54077b410d25cb565b67e0c9406da2faa380e05e2e74ad5f8a16f0e4a22f"
        )
        assert len(report["mcp_tools"]) == 13
        assert report["treatment_disabled_tools"] == ["validate"]
        assert report["candidate_execution_performed"] is False
        assert report["session_created"] is False

    asyncio.run(exercise())


def test_adaptive_decision_replays_after_server_restart(
    tmp_path: Path, coverage_subprocess_environment: dict[str, str] | None
) -> None:
    async def exercise() -> None:
        root = Path(__file__).resolve().parents[2]
        manifest = root / "benchmarks" / "algorithms" / "manifest.json"
        manifest_hash = hashlib.sha256(manifest.read_bytes()).hexdigest()
        config = tmp_path / "host.toml"
        config.write_text(
            "\n".join(
                (
                    f"workspace_roots = [{json.dumps(str(root / 'benchmarks'))}]",
                    f"database_path = {json.dumps(str(tmp_path / 'restart.duckdb'))}",
                    "",
                    "[[approved_manifests]]",
                    'id = "sort-v1"',
                    f"path = {json.dumps(str(manifest))}",
                    f'sha256 = "{manifest_hash}"',
                    "",
                )
            ),
            encoding="utf-8",
        )
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "marginal", "serve", "--config", str(config)],
            cwd=root,
            env=coverage_subprocess_environment,
        )
        adaptive_budget = {
            "max_experiments": 4,
            "max_execution_seconds": 120.0,
            "max_wallclock_seconds": 600.0,
            "max_repetitions": 2,
            "minimum_confidence": 0.95,
            "minimum_expected_improvement_per_second": 0.0,
            "exploration_mode": "budgeted_subset",
            "exploration_candidate_limit": 2,
            "minimum_practical_improvement": 0.01,
        }
        async with (
            stdio_client(parameters) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as client,
        ):
            await client.initialize()
            created = _payload(
                await client.call_tool(
                    "create_session",
                    {
                        "name": "adaptive restart recovery",
                        "workload_id": "sort-v1",
                        "objectives": [
                            {
                                "metric": "function_latency_ms",
                                "direction": "minimize",
                                "unit": "ms",
                            }
                        ],
                        "budget": {"max_trials": 4, "max_runtime_seconds": 120.0},
                    },
                )
            )
            session_id = created["session_id"]
            baseline = _payload(
                await client.call_tool(
                    "register_candidate",
                    {
                        "session_id": session_id,
                        "implementation_ref": "native",
                        "baseline": True,
                    },
                )
            )
            alternative = _payload(
                await client.call_tool(
                    "register_candidate",
                    {"session_id": session_id, "implementation_ref": "alternative"},
                )
            )
            decision = _payload(
                await client.call_tool(
                    "suggest_adaptive_experiment",
                    {
                        "session_id": session_id,
                        "objective_metric": "function_latency_ms",
                        "seed": 157,
                        "budget": adaptive_budget,
                    },
                )
            )
            assert decision["candidate_id"] == baseline["candidate_id"]
            before_restart = _payload(
                await client.call_tool("get_session", {"session_id": session_id})
            )
            first_decision_id = before_restart["adaptive_decisions"][0]["decision_id"]

        async with (
            stdio_client(parameters) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as client,
        ):
            await client.initialize()
            restored = _payload(
                await client.call_tool("get_session", {"session_id": session_id})
            )
            assert len(restored["adaptive_decisions"]) == 1
            assert restored["adaptive_decisions"][0]["decision_id"] == first_decision_id
            replay = _payload(
                await client.call_tool(
                    "suggest_adaptive_experiment",
                    {
                        "session_id": session_id,
                        "objective_metric": "function_latency_ms",
                        "seed": 157,
                        "budget": adaptive_budget,
                    },
                )
            )
            assert replay["candidate_id"] == baseline["candidate_id"]
            assert replay["candidate_id"] != alternative["candidate_id"]
            stored = _payload(
                await client.call_tool("get_session", {"session_id": session_id})
            )
            assert len(stored["adaptive_decisions"]) == 2

            changed_budget = {**adaptive_budget, "max_experiments": 5}
            rejected = await client.call_tool(
                "suggest_adaptive_experiment",
                {
                    "session_id": session_id,
                    "objective_metric": "function_latency_ms",
                    "seed": 157,
                    "budget": changed_budget,
                },
            )
            assert rejected.isError
            assert "INVALID_ARGUMENT" in str(rejected.content)

    asyncio.run(exercise())


def test_adaptive_mcp_duplicate_execution_and_complete_budget_exhaustion(
    tmp_path: Path, coverage_subprocess_environment: dict[str, str] | None
) -> None:
    """The live MCP boundary is idempotent and leaves untested arms unknown."""

    async def exercise() -> None:
        root = Path(__file__).resolve().parents[2]
        manifest = root / "benchmarks" / "algorithms" / "manifest.json"
        manifest_hash = hashlib.sha256(manifest.read_bytes()).hexdigest()
        config = tmp_path / "adaptive-budget.toml"
        config.write_text(
            "\n".join(
                (
                    f"workspace_roots = [{json.dumps(str(root / 'benchmarks'))}]",
                    f"database_path = {json.dumps(str(tmp_path / 'adaptive-budget.duckdb'))}",
                    "",
                    "[[approved_manifests]]",
                    'id = "sort-v1"',
                    f"path = {json.dumps(str(manifest))}",
                    f'sha256 = "{manifest_hash}"',
                    "",
                )
            ),
            encoding="utf-8",
        )
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "marginal", "serve", "--config", str(config)],
            cwd=root,
            env=coverage_subprocess_environment,
        )
        budget = {
            "max_experiments": 2,
            "max_execution_seconds": 120.0,
            "max_wallclock_seconds": 600.0,
            "max_repetitions": 1,
            "minimum_confidence": 0.95,
            "minimum_expected_improvement_per_second": 0.0,
            "exploration_mode": "budgeted_subset",
            "exploration_candidate_limit": 2,
            "minimum_practical_improvement": 0.0,
        }
        async with (
            stdio_client(parameters) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as client,
        ):
            await client.initialize()
            created = _payload(
                await client.call_tool(
                    "create_session",
                    {
                        "name": "adaptive duplicate and exhaustion",
                        "workload_id": "sort-v1",
                        "objectives": [
                            {
                                "metric": "function_latency_ms",
                                "direction": "minimize",
                                "unit": "ms",
                            }
                        ],
                        "budget": {"max_trials": 2, "max_runtime_seconds": 120.0},
                    },
                )
            )
            session_id = created["session_id"]
            candidates: dict[str, str] = {}
            for implementation, baseline in (
                ("native", True),
                ("alternative", False),
                ("merge_sort", False),
            ):
                registered = _payload(
                    await client.call_tool(
                        "register_candidate",
                        {
                            "session_id": session_id,
                            "implementation_ref": implementation,
                            "baseline": baseline,
                        },
                    )
                )
                candidates[implementation] = registered["candidate_id"]

            proposal = _payload(
                await client.call_tool(
                    "suggest_adaptive_experiment",
                    {
                        "session_id": session_id,
                        "objective_metric": "function_latency_ms",
                        "seed": 23,
                        "budget": budget,
                    },
                )
            )
            assert proposal["candidate_id"] == candidates["native"]
            request = {
                "session_id": session_id,
                "candidate_id": candidates["native"],
                "request_id": "same-mcp-request",
                "repetitions": 1,
                "seed": 42,
            }
            first, duplicate = await asyncio.gather(
                client.call_tool("benchmark", request),
                client.call_tool("benchmark", request),
            )
            first_payload = _payload(first)
            duplicate_payload = _payload(duplicate)
            assert first_payload["experiment_id"] == duplicate_payload["experiment_id"]

            second_proposal = _payload(
                await client.call_tool(
                    "suggest_adaptive_experiment",
                    {
                        "session_id": session_id,
                        "objective_metric": "function_latency_ms",
                        "seed": 23,
                        "budget": budget,
                    },
                )
            )
            assert second_proposal["action"] == "explore"
            assert second_proposal["candidate_id"] in {
                candidates["alternative"],
                candidates["merge_sort"],
            }
            second = _payload(
                await client.call_tool(
                    "benchmark",
                    {
                        "session_id": session_id,
                        "candidate_id": second_proposal["candidate_id"],
                        "request_id": "second-mcp-request",
                        "repetitions": 1,
                        "seed": 42,
                    },
                )
            )
            assert second["status"] == "completed"

            stopped = _payload(
                await client.call_tool(
                    "suggest_adaptive_experiment",
                    {
                        "session_id": session_id,
                        "objective_metric": "function_latency_ms",
                        "seed": 23,
                        "budget": budget,
                    },
                )
            )
            assert stopped["action"] == "stop"
            assert stopped["candidate_id"] is None
            assert "exhausted" in stopped["rationale"].lower()
            stored = _payload(
                await client.call_tool("get_session", {"session_id": session_id})
            )
            measured_ids = {item["candidate_id"] for item in stored["experiments"]}
            untested_ids = set(candidates.values()) - measured_ids
            assert len(untested_ids) == 1
            optimization = _payload(
                await client.call_tool("optimize", {"session_id": session_id})
            )
            assert any(
                item["candidate_id"] in untested_ids
                for item in optimization["indeterminate"]
            )
            assert stored["budget"]["used_trials"] == 2
            assert len(stored["experiments"]) == 2
            assert len(stored["adaptive_decisions"]) == 3
            assert stored["adaptive_decisions"][-1]["payload"]["action"] == "stop"

    asyncio.run(exercise())


def test_mcp_rechecks_host_approval_before_candidate_execution(
    tmp_path: Path, coverage_subprocess_environment: dict[str, str] | None
) -> None:
    async def exercise() -> None:
        root = Path(__file__).resolve().parents[2]
        workspace = tmp_path / "approved-workload"
        shutil.copytree(root / "benchmarks" / "algorithms", workspace)
        manifest = workspace / "manifest.json"
        manifest_hash = hashlib.sha256(manifest.read_bytes()).hexdigest()
        config = tmp_path / "approval.toml"
        config.write_text(
            "\n".join(
                (
                    f"workspace_roots = [{json.dumps(str(workspace))}]",
                    f"database_path = {json.dumps(str(tmp_path / 'approval.duckdb'))}",
                    "",
                    "[[approved_manifests]]",
                    'id = "sort-v1"',
                    f"path = {json.dumps(str(manifest))}",
                    f'sha256 = "{manifest_hash}"',
                    "",
                )
            ),
            encoding="utf-8",
        )
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "marginal", "serve", "--config", str(config)],
            cwd=root,
            env=coverage_subprocess_environment,
        )
        async with (
            stdio_client(parameters) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as client,
        ):
            await client.initialize()
            created = _payload(
                await client.call_tool(
                    "create_session",
                    {
                        "name": "approval recheck",
                        "workload_id": "sort-v1",
                        "objectives": [
                            {
                                "metric": "function_latency_ms",
                                "direction": "minimize",
                                "unit": "ms",
                            }
                        ],
                        "budget": {"max_trials": 1, "max_runtime_seconds": 30.0},
                    },
                )
            )
            session_id = created["session_id"]
            candidate = _payload(
                await client.call_tool(
                    "register_candidate",
                    {
                        "session_id": session_id,
                        "implementation_ref": "native",
                        "baseline": True,
                    },
                )
            )
            native = workspace / "native.py"
            native.write_bytes(native.read_bytes() + b"\n# changed after approval\n")
            rejected = await client.call_tool(
                "benchmark",
                {
                    "session_id": session_id,
                    "candidate_id": candidate["candidate_id"],
                    "request_id": "approval-recheck",
                    "seed": 42,
                },
            )
            assert rejected.isError
            assert "ARTIFACT_CHANGED" in str(rejected.content)
            stored = _payload(
                await client.call_tool("get_session", {"session_id": session_id})
            )
            assert stored["experiments"] == []
            assert stored["budget"]["used_trials"] == 0

    asyncio.run(exercise())


def test_stdio_allows_workload_scoped_units_for_generic_throughput(
    tmp_path: Path, coverage_subprocess_environment: dict[str, str] | None
) -> None:
    async def exercise() -> None:
        root = Path(__file__).resolve().parents[2]
        manifests = (
            (
                "m11-sorting-scalability-v1",
                root
                / "benchmarks"
                / "algorithms"
                / "m11_sorting"
                / "m11-sorting-scalability-v1.manifest.json",
            ),
            (
                "m11-transaction-event-aggregation-v1",
                root
                / "benchmarks"
                / "data_processing"
                / "m11-transaction-event-aggregation-v1.manifest.json",
            ),
        )
        config = tmp_path / "host.toml"
        lines = [
            f"workspace_roots = [{json.dumps(str(root / 'benchmarks'))}]",
            f"database_path = {json.dumps(str(tmp_path / 'marginal.duckdb'))}",
        ]
        for workload_id, manifest in manifests:
            lines.extend(
                (
                    "",
                    "[[approved_manifests]]",
                    f"id = {json.dumps(workload_id)}",
                    f"path = {json.dumps(str(manifest))}",
                    f'sha256 = "{hashlib.sha256(manifest.read_bytes()).hexdigest()}"',
                )
            )
        config.write_text("\n".join(lines) + "\n", encoding="utf-8")
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "marginal", "serve", "--config", str(config)],
            cwd=root,
            env=coverage_subprocess_environment,
        )
        async with (
            stdio_client(parameters) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as client,
        ):
            await client.initialize()
            wrong_unit = await client.call_tool(
                "create_session",
                {
                    "name": "reject cross-workload unit",
                    "workload_id": "m11-sorting-scalability-v1",
                    "objectives": [
                        {
                            "metric": "function_throughput_per_second",
                            "direction": "maximize",
                            "unit": "events/s",
                        }
                    ],
                    "budget": {
                        "max_trials": 1,
                        "max_runtime_seconds": 120,
                    },
                },
            )
            assert wrong_unit.isError
            result = _payload(
                await client.call_tool(
                    "create_session",
                    {
                        "name": "generic throughput unit scope",
                        "workload_id": "m11-sorting-scalability-v1",
                        "objectives": [
                            {
                                "metric": "function_throughput_per_second",
                                "direction": "maximize",
                                "unit": "items/s",
                            }
                        ],
                        "budget": {
                            "max_trials": 1,
                            "max_runtime_seconds": 120,
                        },
                    },
                )
            )
        assert result["accepted_metrics"]["function_throughput_per_second"] == "items/s"

    asyncio.run(exercise())


def test_compare_rejects_explicitly_mixed_seed_evidence(
    tmp_path: Path, coverage_subprocess_environment: dict[str, str] | None
) -> None:
    """An explicit comparison cannot pair candidates from different seed groups."""

    async def exercise() -> None:
        root = Path(__file__).resolve().parents[2]
        workspace = tmp_path / "incompatible-evidence"
        shutil.copytree(root / "benchmarks" / "algorithms", workspace)
        manifest = workspace / "manifest.json"
        manifest_data = json.loads(manifest.read_text(encoding="utf-8"))
        manifest_data["allowed_seeds"] = [42, 43]
        manifest.write_text(json.dumps(manifest_data), encoding="utf-8")
        manifest_hash = hashlib.sha256(manifest.read_bytes()).hexdigest()
        config = tmp_path / "incompatible-evidence.toml"
        config.write_text(
            "\n".join(
                (
                    f"workspace_roots = [{json.dumps(str(workspace))}]",
                    f"database_path = {json.dumps(str(tmp_path / 'incompatible.duckdb'))}",
                    "",
                    "[[approved_manifests]]",
                    'id = "sort-v1"',
                    f"path = {json.dumps(str(manifest))}",
                    f'sha256 = "{manifest_hash}"',
                    "",
                )
            ),
            encoding="utf-8",
        )
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "marginal", "serve", "--config", str(config)],
            cwd=root,
            env=coverage_subprocess_environment,
        )
        async with (
            stdio_client(parameters) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as client,
        ):
            await client.initialize()
            created = _payload(
                await client.call_tool(
                    "create_session",
                    {
                        "name": "reject mixed seed evidence",
                        "workload_id": "sort-v1",
                        "objectives": [
                            {
                                "metric": "function_latency_ms",
                                "direction": "minimize",
                                "unit": "ms",
                            }
                        ],
                        "budget": {"max_trials": 4, "max_runtime_seconds": 120},
                    },
                )
            )
            session_id = created["session_id"]
            candidates: dict[str, str] = {}
            for implementation, baseline in (("native", True), ("alternative", False)):
                registered = _payload(
                    await client.call_tool(
                        "register_candidate",
                        {
                            "session_id": session_id,
                            "implementation_ref": implementation,
                            "baseline": baseline,
                        },
                    )
                )
                candidates[implementation] = registered["candidate_id"]

            experiments: dict[tuple[str, int], str] = {}
            for seed in (42, 43):
                for implementation in ("native", "alternative"):
                    measured = _payload(
                        await client.call_tool(
                            "benchmark",
                            {
                                "session_id": session_id,
                                "candidate_id": candidates[implementation],
                                "request_id": f"seed-{seed}-{implementation}",
                                "repetitions": 1,
                                "seed": seed,
                            },
                        )
                    )
                    assert measured["status"] == "completed"
                    experiments[(implementation, seed)] = measured["experiment_id"]

            mixed = await client.call_tool(
                "compare",
                {
                    "session_id": session_id,
                    "candidate_ids": list(candidates.values()),
                    "experiment_ids": [
                        experiments[("native", 42)],
                        experiments[("alternative", 43)],
                    ],
                },
            )
            assert mixed.isError
            assert "INCOMPATIBLE_EVIDENCE" in str(mixed.content)

    asyncio.run(exercise())


def test_stdio_client_discovers_and_executes_approved_workflow(
    tmp_path: Path, coverage_subprocess_environment: dict[str, str] | None
) -> None:
    async def exercise() -> None:
        root = Path(__file__).resolve().parents[2]
        manifest = root / "benchmarks" / "algorithms" / "manifest.json"
        manifest_hash = hashlib.sha256(manifest.read_bytes()).hexdigest()
        config = tmp_path / "host.toml"
        config.write_text(
            "\n".join(
                (
                    f"workspace_roots = [{json.dumps(str(root / 'benchmarks'))}]",
                    f"database_path = {json.dumps(str(tmp_path / 'marginal.duckdb'))}",
                    "",
                    "[[approved_manifests]]",
                    'id = "sort-v1"',
                    f"path = {json.dumps(str(manifest))}",
                    f'sha256 = "{manifest_hash}"',
                    "",
                )
            ),
            encoding="utf-8",
        )
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "marginal", "serve", "--config", str(config)],
            cwd=root,
            env=coverage_subprocess_environment,
        )
        async with stdio_client(parameters) as (read_stream, write_stream):  # noqa: SIM117
            async with ClientSession(read_stream, write_stream) as client:
                await client.initialize()
                tools = await client.list_tools()
                assert {tool.name for tool in tools.tools} == _TOOLS

                catalog = _payload(
                    await client.call_tool("list_workloads", {"limit": 50})
                )
                assert any(
                    item["workload_id"] == "sort-v1" for item in catalog["items"]
                )
                detail = _payload(
                    await client.call_tool(
                        "describe_workload", {"workload_ref": "sort-v1"}
                    )
                )
                assert detail["workload"]["evaluation_method"] == "exact"
                assert detail["workload"]["approved_candidate_count"] == 5
                assert "candidates" not in detail
                page = _payload(
                    await client.call_tool(
                        "list_candidates",
                        {"workload_ref": "sort-v1", "limit": 2},
                    )
                )
                assert len(page["items"]) == 2
                assert page["next_cursor"]
                malformed_cursor = await client.call_tool(
                    "list_candidates",
                    {"workload_ref": "sort-v1", "cursor": "!", "limit": 2},
                )
                assert malformed_cursor.isError
                assert "INVALID_ARGUMENT" in str(malformed_cursor.content)
                cross_scope_cursor = await client.call_tool(
                    "list_workloads",
                    {"cursor": page["next_cursor"], "limit": 2},
                )
                assert cross_scope_cursor.isError
                assert "INVALID_ARGUMENT" in str(cross_scope_cursor.content)
                assert len(page["items"][0]["artifact_fingerprint"]) == 64
                assert str(root) not in json.dumps(
                    {"catalog": catalog, "detail": detail, "page": page}
                )
                assert "optimization.json" not in json.dumps(detail)

                denied = await client.call_tool(
                    "create_session",
                    {
                        "name": "unapproved",
                        "workload_id": "not-host-approved",
                        "objectives": [
                            {
                                "metric": "function_latency_ms",
                                "direction": "minimize",
                                "unit": "ms",
                            }
                        ],
                        "budget": {
                            "max_trials": 3,
                            "max_runtime_seconds": 120.0,
                        },
                    },
                )
                assert denied.isError
                assert "NOT_APPROVED" in str(denied.content)

                created = _payload(
                    await client.call_tool(
                        "create_session",
                        {
                            "name": "stdio integration",
                            "workload_id": "sort-v1",
                            "objectives": [
                                {
                                    "metric": "function_latency_ms",
                                    "direction": "minimize",
                                    "unit": "ms",
                                }
                            ],
                            "budget": {
                                "max_trials": 3,
                                # JSON clients often serialize integral runtime
                                # values as integer tokens rather than 120.0.
                                "max_runtime_seconds": 120,
                            },
                        },
                    )
                )
                session_id = created["session_id"]
                invalid_session_cursor = await client.call_tool(
                    "get_session", {"session_id": session_id, "cursor": "!"}
                )
                assert invalid_session_cursor.isError
                assert "INVALID_ARGUMENT" in str(invalid_session_cursor.content)

                unknown_implementation = await client.call_tool(
                    "register_candidate",
                    {
                        "session_id": session_id,
                        "implementation_ref": "not-in-approved-manifest",
                    },
                )
                assert unknown_implementation.isError
                assert "NOT_APPROVED" in str(unknown_implementation.content)

                invalid_configuration = await client.call_tool(
                    "register_candidate",
                    {
                        "session_id": session_id,
                        "implementation_ref": "native",
                        "configuration": {"arbitrary": True},
                    },
                )
                assert invalid_configuration.isError
                assert "NOT_APPROVED" in str(invalid_configuration.content)

                candidates: dict[str, str] = {}
                for implementation, baseline in (
                    ("native", True),
                    ("alternative", False),
                ):
                    registered = _payload(
                        await client.call_tool(
                            "register_candidate",
                            {
                                "session_id": session_id,
                                "implementation_ref": implementation,
                                "baseline": baseline,
                            },
                        )
                    )
                    candidates[implementation] = registered["candidate_id"]

                adaptive = _payload(
                    await client.call_tool(
                        "suggest_adaptive_experiment",
                        {
                            "session_id": session_id,
                            "objective_metric": "function_latency_ms",
                            "seed": 9,
                            "budget": {
                                "max_experiments": 3,
                                "max_execution_seconds": 120.0,
                                "max_wallclock_seconds": 600.0,
                                "max_repetitions": 1,
                                "minimum_confidence": 0.95,
                                "minimum_expected_improvement_per_second": 0.0,
                            },
                        },
                    )
                )
                assert adaptive["candidate_id"] == candidates["native"]
                assert adaptive["action"] == "explore"
                adaptive_state = _payload(
                    await client.call_tool("get_session", {"session_id": session_id})
                )
                assert len(adaptive_state["adaptive_decisions"]) == 1
                assert (
                    adaptive_state["adaptive_decisions"][0]["payload"]["configuration"][
                        "seed"
                    ]
                    == 9
                )

                invalid = await client.call_tool(
                    "benchmark",
                    {
                        "session_id": session_id,
                        "candidate_id": candidates["native"],
                        "request_id": "stdio-invalid-repetitions",
                        "repetitions": 0,
                        "seed": 42,
                    },
                )
                assert invalid.isError
                untouched = _payload(
                    await client.call_tool("get_session", {"session_id": session_id})
                )
                assert untouched["experiments"] == []
                assert untouched["budget"]["used_trials"] == 0

                experiment_ids = []
                for implementation in ("native", "alternative"):
                    measured = _payload(
                        await client.call_tool(
                            "benchmark",
                            {
                                "session_id": session_id,
                                "candidate_id": candidates[implementation],
                                "request_id": f"stdio-{implementation}",
                                "repetitions": 1,
                                "seed": 42,
                            },
                        )
                    )
                    assert measured["status"] == "completed"
                    assert measured["correctness"] == "passed"
                    experiment_ids.append(measured["experiment_id"])
                    if implementation == "native":
                        repeated = await client.call_tool(
                            "benchmark",
                            {
                                "session_id": session_id,
                                "candidate_id": candidates["native"],
                                "request_id": "stdio-adaptive-repeat-blocked",
                                "repetitions": 1,
                                "seed": 42,
                            },
                        )
                        assert repeated.isError
                        assert "BUDGET_EXHAUSTED" in str(repeated.content)

                compared = _payload(
                    await client.call_tool(
                        "compare",
                        {
                            "session_id": session_id,
                            "candidate_ids": list(candidates.values()),
                            "experiment_ids": experiment_ids,
                        },
                    )
                )
                assert compared["compatible_experiment_ids"]

                _payload(
                    await client.call_tool(
                        "suggest_experiment", {"session_id": session_id}
                    )
                )
                optimized = _payload(
                    await client.call_tool("optimize", {"session_id": session_id})
                )
                selected = optimized["selected_candidate_id"]
                assert selected in candidates.values()
                validated = _payload(
                    await client.call_tool(
                        "validate",
                        {
                            "session_id": session_id,
                            "candidate_id": selected,
                            "request_id": "stdio-validation",
                        },
                    )
                )
                assert validated["execution_status"] == "completed"
                assert validated["experiment_id"]

                persisted = _payload(
                    await client.call_tool("get_session", {"session_id": session_id})
                )
                assert persisted["session"]["id"] == session_id
                assert persisted["recommendation"]["validation_status"] == "confirmed"
                assert all(
                    "validation is pending" not in warning
                    for warning in persisted["recommendation"]["warnings"]
                )
                assert len(persisted["experiments"]) == 3
                assert persisted["budget"]["used_trials"] == 3

    asyncio.run(exercise())


def test_stdio_timeout_persists_budget_and_stops_worker(
    tmp_path: Path, coverage_subprocess_environment: dict[str, str] | None
) -> None:
    async def exercise() -> None:
        root = Path(__file__).resolve().parents[2]
        workspace = tmp_path / "approved-timeout"
        workspace.mkdir()
        marker = tmp_path / "worker-finished.txt"
        candidate = workspace / "slow.py"
        failing_candidate = workspace / "failure.py"
        candidate.write_text(
            "import time\n\n"
            "def setup(configuration):\n    return None\n\n"
            "def execute(state, value):\n"
            "    time.sleep(5)\n"
            f"    open({str(marker)!r}, 'w').write('finished')\n"
            "    return value\n\n"
            "def teardown(state):\n    return None\n",
            encoding="utf-8",
        )
        failing_candidate.write_text(
            "def setup(configuration):\n    return None\n\n"
            "def execute(state, value):\n"
            "    raise RuntimeError('deliberate MCP integration failure')\n\n"
            "def teardown(state):\n    return None\n",
            encoding="utf-8",
        )
        for name in ("optimization.json", "holdout.json"):
            (workspace / name).write_text(
                json.dumps([{"id": "row-1", "input": 1, "expected": 1}]),
                encoding="utf-8",
            )
        manifest = {
            "protocol_version": 1,
            "workload_id": "timeout-v1",
            "candidates": {
                "slow": {
                    "path": candidate.name,
                    "sha256": hashlib.sha256(candidate.read_bytes()).hexdigest(),
                },
                "failing": {
                    "path": failing_candidate.name,
                    "sha256": hashlib.sha256(
                        failing_candidate.read_bytes()
                    ).hexdigest(),
                },
            },
            "entrypoints": {"slow": "slow.py", "failing": "failure.py"},
            "configurations": {"slow": {}, "failing": {}},
            "data": [
                {
                    "path": name,
                    "sha256": hashlib.sha256(
                        (workspace / name).read_bytes()
                    ).hexdigest(),
                }
                for name in ("optimization.json", "holdout.json")
            ],
            "splits": {
                "optimization": "optimization.json",
                "holdout": "holdout.json",
            },
            "warmups": 0,
            "repetitions": 1,
            "max_repetitions": 1,
            "resource_limits": {"max_runtime_seconds": 2.0},
            "seed": 42,
            "allowed_seeds": [42],
            "evaluator": {"type": "exact"},
            "metrics": {"function_latency_ms": "ms"},
        }
        manifest_path = workspace / "manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        config = tmp_path / "timeout.toml"
        config.write_text(
            "\n".join(
                (
                    f"workspace_roots = [{json.dumps(str(workspace))}]",
                    f"database_path = {json.dumps(str(tmp_path / 'timeout.duckdb'))}",
                    "",
                    "[[approved_manifests]]",
                    'id = "timeout-v1"',
                    f"path = {json.dumps(str(manifest_path))}",
                    f'sha256 = "{hashlib.sha256(manifest_path.read_bytes()).hexdigest()}"',
                    "",
                )
            ),
            encoding="utf-8",
        )
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "marginal", "serve", "--config", str(config)],
            cwd=root,
            env=coverage_subprocess_environment,
        )
        async with stdio_client(parameters) as (read_stream, write_stream):  # noqa: SIM117
            async with ClientSession(read_stream, write_stream) as client:
                await client.initialize()
                created = _payload(
                    await client.call_tool(
                        "create_session",
                        {
                            "name": "timeout integration",
                            "workload_id": "timeout-v1",
                            "objectives": [
                                {
                                    "metric": "function_latency_ms",
                                    "direction": "minimize",
                                    "unit": "ms",
                                }
                            ],
                            "budget": {
                                "max_trials": 2,
                                "max_runtime_seconds": 10.0,
                            },
                        },
                    )
                )
                session_id = created["session_id"]
                registered = _payload(
                    await client.call_tool(
                        "register_candidate",
                        {
                            "session_id": session_id,
                            "implementation_ref": "slow",
                            "baseline": True,
                        },
                    )
                )
                failing = _payload(
                    await client.call_tool(
                        "register_candidate",
                        {
                            "session_id": session_id,
                            "implementation_ref": "failing",
                        },
                    )
                )
                adaptive_budget = {
                    "max_experiments": 2,
                    "max_execution_seconds": 10.0,
                    "max_wallclock_seconds": 60.0,
                    "max_repetitions": 1,
                    "minimum_confidence": 0.95,
                    "minimum_expected_improvement_per_second": 0.0,
                }
                proposed = _payload(
                    await client.call_tool(
                        "suggest_adaptive_experiment",
                        {
                            "session_id": session_id,
                            "objective_metric": "function_latency_ms",
                            "seed": 3,
                            "budget": adaptive_budget,
                        },
                    )
                )
                assert proposed["candidate_id"] == registered["candidate_id"]
                started = time.monotonic()
                result = _payload(
                    await client.call_tool(
                        "benchmark",
                        {
                            "session_id": session_id,
                            "candidate_id": registered["candidate_id"],
                            "request_id": "stdio-timeout",
                            "repetitions": 1,
                            "seed": 42,
                        },
                    )
                )
                assert result["status"] == "timeout"
                assert time.monotonic() - started < 4.0
                persisted = _payload(
                    await client.call_tool("get_session", {"session_id": session_id})
                )
                assert persisted["budget"]["used_trials"] == 1
                assert persisted["budget"]["charged_seconds"] > 0
                assert persisted["experiments"][0]["status"] == "timeout"
                next_proposal = _payload(
                    await client.call_tool(
                        "suggest_adaptive_experiment",
                        {
                            "session_id": session_id,
                            "objective_metric": "function_latency_ms",
                            "seed": 3,
                            "budget": adaptive_budget,
                        },
                    )
                )
                assert next_proposal["action"] == "explore"
                assert next_proposal["candidate_id"] == failing["candidate_id"]
                failed = _payload(
                    await client.call_tool(
                        "benchmark",
                        {
                            "session_id": session_id,
                            "candidate_id": failing["candidate_id"],
                            "request_id": "stdio-failure",
                            "repetitions": 1,
                            "seed": 42,
                        },
                    )
                )
                assert failed["status"] == "failed"
                stopped = _payload(
                    await client.call_tool(
                        "suggest_adaptive_experiment",
                        {
                            "session_id": session_id,
                            "objective_metric": "function_latency_ms",
                            "seed": 3,
                            "budget": adaptive_budget,
                        },
                    )
                )
                assert stopped["action"] == "stop"
                assert "exhausted" in stopped["rationale"].lower()
                final_state = _payload(
                    await client.call_tool("get_session", {"session_id": session_id})
                )
                assert final_state["budget"]["used_trials"] == 2
                assert {item["status"] for item in final_state["experiments"]} == {
                    "timeout",
                    "failed",
                }
        await asyncio.sleep(0.2)
        assert not marker.exists(), "Worker continued after the MCP timeout"

    asyncio.run(exercise())


def test_stdio_cancellation_stops_worker_and_persists_charge(
    tmp_path: Path, coverage_subprocess_environment: dict[str, str] | None
) -> None:
    async def exercise() -> None:
        root = Path(__file__).resolve().parents[2]
        workspace = tmp_path / "approved"
        workspace.mkdir()
        candidate = workspace / "slow.py"
        candidate.write_text(
            "import time\n\n"
            "def setup(configuration):\n    return None\n\n"
            "def execute(state, value):\n    time.sleep(20)\n    return value\n\n"
            "def teardown(state):\n    return None\n",
            encoding="utf-8",
        )
        for name in ("optimization.json", "holdout.json"):
            (workspace / name).write_text(
                json.dumps([{"id": "row-1", "input": 1, "expected": 1}]),
                encoding="utf-8",
            )
        manifest = {
            "protocol_version": 1,
            "workload_id": "slow-v1",
            "candidates": {
                "slow": {
                    "path": candidate.name,
                    "sha256": hashlib.sha256(candidate.read_bytes()).hexdigest(),
                }
            },
            "entrypoints": {"slow": "slow.py"},
            "configurations": {"slow": {}},
            "data": [
                {
                    "path": name,
                    "sha256": hashlib.sha256(
                        (workspace / name).read_bytes()
                    ).hexdigest(),
                }
                for name in ("optimization.json", "holdout.json")
            ],
            "splits": {
                "optimization": "optimization.json",
                "holdout": "holdout.json",
            },
            "warmups": 0,
            "repetitions": 1,
            "max_repetitions": 1,
            "seed": 42,
            "allowed_seeds": [42],
            "evaluator": {"type": "exact"},
            "metrics": {"function_latency_ms": "ms"},
        }
        manifest_path = workspace / "manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        config = tmp_path / "host.toml"
        config.write_text(
            "\n".join(
                (
                    f"workspace_roots = [{json.dumps(str(workspace))}]",
                    f"database_path = {json.dumps(str(tmp_path / 'cancel.duckdb'))}",
                    "",
                    "[[approved_manifests]]",
                    'id = "slow-v1"',
                    f"path = {json.dumps(str(manifest_path))}",
                    f'sha256 = "{hashlib.sha256(manifest_path.read_bytes()).hexdigest()}"',
                    "",
                )
            ),
            encoding="utf-8",
        )
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "marginal", "serve", "--config", str(config)],
            cwd=root,
            env=coverage_subprocess_environment,
        )
        async with stdio_client(parameters) as (read_stream, write_stream):  # noqa: SIM117
            async with ClientSession(read_stream, write_stream) as client:
                await client.initialize()
                created = _payload(
                    await client.call_tool(
                        "create_session",
                        {
                            "name": "cancellation integration",
                            "workload_id": "slow-v1",
                            "objectives": [
                                {
                                    "metric": "function_latency_ms",
                                    "direction": "minimize",
                                    "unit": "ms",
                                }
                            ],
                            "budget": {
                                "max_trials": 2,
                                "max_runtime_seconds": 60.0,
                            },
                        },
                    )
                )
                session_id = created["session_id"]
                registered = _payload(
                    await client.call_tool(
                        "register_candidate",
                        {
                            "session_id": session_id,
                            "implementation_ref": "slow",
                            "baseline": True,
                        },
                    )
                )
                next_request_id = client._request_id
                task = asyncio.create_task(
                    client.call_tool(
                        "benchmark",
                        {
                            "session_id": session_id,
                            "candidate_id": registered["candidate_id"],
                            "request_id": "stdio-cancel",
                            "repetitions": 1,
                            "seed": 42,
                        },
                    )
                )
                while client._request_id == next_request_id:
                    await asyncio.sleep(0)
                request_id = next_request_id
                for _ in range(50):
                    state = _payload(
                        await client.call_tool(
                            "get_session", {"session_id": session_id}
                        )
                    )
                    if state["experiments"]:
                        break
                    await asyncio.sleep(0.1)
                else:
                    raise AssertionError("Benchmark did not reserve a trial")
                started_at = time.monotonic()
                await client.send_notification(
                    ClientNotification(
                        root=CancelledNotification(
                            params=CancelledNotificationParams(
                                requestId=request_id,
                                reason="integration cancellation",
                            )
                        )
                    )
                )
                for _ in range(50):
                    persisted = _payload(
                        await client.call_tool(
                            "get_session", {"session_id": session_id}
                        )
                    )
                    if (
                        persisted["experiments"]
                        and persisted["experiments"][0]["status"] == "cancelled"
                    ):
                        break
                    await asyncio.sleep(0.1)
                else:
                    raise AssertionError(
                        f"Cancelled worker did not settle: {persisted['experiments']}"
                    )
                elapsed = time.monotonic() - started_at
                assert elapsed < 10.0
                assert persisted["budget"]["used_trials"] == 1
                assert persisted["budget"]["charged_seconds"] > 0
                task.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await task

    asyncio.run(exercise())
