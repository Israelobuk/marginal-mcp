"""Compare adaptive selection policies on the six host-approved M11 workloads.

The client supplies no code or manifest paths to MCP. It verifies each current
host approval and runs only candidate references/configurations returned by the
actual Marginal server. Workload input seeds remain pinned by the host.
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

APPROVED: dict[str, dict[str, str]] = {
    "concurrent-shard-aggregation-v1": {
        "sha256": "470c95d5b3859942ec4953069fc89a96ef3cef7a0223d69aebb4d062bed6ea0b",
        "baseline": "serial",
        "throughput_unit": "values/s",
    },
    "m11-numerical-integration-v1": {
        "sha256": "804d85bb043ebb3c839c9519de8c6255be27ca3c6348fade8004740ea4cd4ec0",
        "baseline": "baseline_midpoint",
        "throughput_unit": "intervals/s",
    },
    "m11-sorting-scalability-v1": {
        "sha256": "c1b2f52c410afd56e0151e2950d09743ed55e72aa0c4384d1fd20342745164b0",
        "baseline": "builtin_sort",
        "throughput_unit": "items/s",
    },
    "m11-sqlite-region-aggregation-v1": {
        "sha256": "6c1e79f47c697ce891a48d8cb84c5c962ab65b4742c520dd1c39bbc8064f012b",
        "baseline": "table_scan",
        "throughput_unit": "rows/s",
    },
    "m11-transaction-event-aggregation-v1": {
        "sha256": "91ec54077b410d25cb565b67e0c9406da2faa380e05e2e74ad5f8a16f0e4a22f",
        "baseline": "materialized",
        "throughput_unit": "events/s",
    },
    "m11-transaction-scoring-inference-v1": {
        "sha256": "32fde62c95236d3f53ef7dd88f43f9792f60107f156983fc544700ce25f62e9c",
        "baseline": "float64_reference",
        "throughput_unit": "transactions/s",
    },
}
POLICIES = ("adaptive_full_coverage", "adaptive_budgeted_subset", "fixed_order")
SEARCH_SEEDS = (20261212, 20361215)
SESSION_RUNTIME_SECONDS = 3600.0


def _payload(result: Any) -> dict[str, Any]:
    if result.isError:
        raise RuntimeError(str(result.content))
    if result.structuredContent is not None:
        return cast(dict[str, Any], result.structuredContent)
    for item in result.content:
        if item.type == "text":
            parsed = json.loads(item.text)
            if isinstance(parsed, dict):
                return cast(dict[str, Any], parsed)
    raise RuntimeError("MCP response did not contain a JSON object")


def _candidate_configurations(row: dict[str, Any]) -> list[dict[str, Any]]:
    dimensions = row.get("supported_configurations", [])
    if not dimensions:
        return [{}]
    choices: list[tuple[str, list[Any]]] = []
    for dimension in dimensions:
        if (
            not isinstance(dimension, list)
            or len(dimension) != 2
            or not isinstance(dimension[0], str)
            or not isinstance(dimension[1], list)
            or not dimension[1]
        ):
            raise RuntimeError("MCP returned a malformed configuration domain")
        choices.append((dimension[0], dimension[1]))
    return [
        dict(zip((name for name, _ in choices), values, strict=True))
        for values in itertools.product(*(domain for _, domain in choices))
    ]


async def _run(args: argparse.Namespace) -> None:
    root = Path(__file__).resolve().parents[2]
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "marginal", "serve", "--config", str(args.config)],
        cwd=root,
    )
    if args.output.exists():
        report = cast(
            dict[str, Any], json.loads(args.output.read_text(encoding="utf-8"))
        )
        if report.get("complete") is not False:
            raise RuntimeError("refusing to resume a complete or malformed study")
        failed_attempts = cast(
            list[dict[str, Any]], report.setdefault("failed_or_incomplete_attempts", [])
        )
        failure = {
            "stage": "create_session",
            "workload_id": "m11-sorting-scalability-v1",
            "error": "The initial attempt declared values/s; the approved manifest declares items/s. MCP rejected session creation before any sorting session or candidate execution.",
            "resolution": "Corrected the unit from the exact pinned manifest and resumed, retaining all prior successful sessions.",
        }
        if failure not in failed_attempts:
            failed_attempts.append(failure)
    else:
        report = {
            "schema_version": 1,
            "experiment_type": "actual-MCP six-domain adaptive policy comparison",
            "started_at_utc": datetime.now(UTC).isoformat(),
            "host_config_path": str(args.config),
            "verified_approvals": {},
            "policy_seeds": list(SEARCH_SEEDS),
            "policies": list(POLICIES),
            "budget_rule": "For each workload, compare half of its registered candidate arms and full one-pass candidate coverage; holdout is reserved as one extra host-budget trial.",
            "input_seed_note": "Policy seeds vary selection only. Each workload keeps its host-pinned input seed; they are not independent datasets.",
            "runs": [],
            "failed_or_incomplete_attempts": [],
            "complete": False,
        }
    runs: list[dict[str, Any]] = cast(list[dict[str, Any]], report["runs"])

    def checkpoint() -> None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.output.with_suffix(args.output.suffix + ".tmp")
        temporary.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        temporary.replace(args.output)

    async with stdio_client(params) as (read_stream, write_stream):  # noqa: SIM117
        async with ClientSession(read_stream, write_stream) as client:
            await client.initialize()
            workload_page = _payload(
                await client.call_tool("list_workloads", {"limit": 100})
            )
            actual_approvals = {
                str(row["workload_id"]): str(row["manifest_hash"])
                for row in workload_page["items"]
                if row.get("approval_status") == "approved"
            }
            for workload_id, pin in APPROVED.items():
                if actual_approvals.get(workload_id) != pin["sha256"]:
                    raise RuntimeError(
                        f"approved workload fingerprint mismatch: {workload_id}"
                    )

            catalogs: dict[str, list[dict[str, Any]]] = {}
            contracts: dict[str, dict[str, Any]] = {}
            for workload_id, pin in APPROVED.items():
                workload = _payload(
                    await client.call_tool(
                        "describe_workload", {"workload_ref": workload_id}
                    )
                )["workload"]
                if workload["manifest_hash"] != pin["sha256"]:
                    raise RuntimeError(
                        f"describe_workload hash mismatch: {workload_id}"
                    )
                catalog = _payload(
                    await client.call_tool(
                        "list_candidates",
                        {"workload_ref": workload_id, "limit": 100},
                    )
                )["items"]
                arms: list[dict[str, Any]] = []
                for row in catalog:
                    if row.get("approval_status") != "approved":
                        raise RuntimeError(
                            f"unapproved candidate returned for {workload_id}"
                        )
                    for configuration in _candidate_configurations(row):
                        arms.append(
                            {
                                "implementation_ref": row["implementation_ref"],
                                "configuration": configuration,
                            }
                        )
                if not arms or not any(
                    arm["implementation_ref"] == pin["baseline"]
                    and arm["configuration"] == {}
                    for arm in arms
                ):
                    raise RuntimeError(f"expected baseline missing for {workload_id}")
                arms.sort(
                    key=lambda arm: (
                        arm["implementation_ref"] != pin["baseline"],
                        arm["implementation_ref"],
                        json.dumps(arm["configuration"], sort_keys=True),
                    )
                )
                workload = dict(workload)
                workload["registered_candidate_arms"] = len(arms)
                contracts[workload_id] = workload
                catalogs[workload_id] = arms
                report["verified_approvals"][workload_id] = {
                    "manifest_sha256": pin["sha256"],
                    "baseline": pin["baseline"],
                    "candidate_arm_count": len(arms),
                    "contract": workload,
                    "candidate_arms": arms,
                }
            checkpoint()

            for workload_id, pin in APPROVED.items():
                arms = catalogs[workload_id]
                full_budget = len(arms)
                lower_budget = max(2, full_budget // 2)
                budgets = sorted({lower_budget, full_budget})
                throughput_unit = pin["throughput_unit"]
                objectives: list[dict[str, str]] = [
                    {
                        "metric": "function_latency_ms",
                        "direction": "minimize",
                        "unit": "ms",
                    },
                    {
                        "metric": "function_throughput_per_second",
                        "direction": "maximize",
                        "unit": throughput_unit,
                    },
                    {
                        "metric": "process_latency_ms",
                        "direction": "minimize",
                        "unit": "ms",
                    },
                    {
                        "metric": "process_throughput_per_second",
                        "direction": "maximize",
                        "unit": throughput_unit,
                    },
                    {"metric": "cpu_seconds", "direction": "minimize", "unit": "s"},
                    {
                        "metric": "peak_rss_bytes",
                        "direction": "minimize",
                        "unit": "bytes",
                    },
                ]
                if workload_id == "m11-transaction-scoring-inference-v1":
                    objectives.append(
                        {"metric": "accuracy", "direction": "maximize", "unit": "ratio"}
                    )
                for budget in budgets:
                    for seed in SEARCH_SEEDS:
                        for policy in POLICIES:
                            completed_keys = {
                                (
                                    str(run["workload_id"]),
                                    str(run["policy"]),
                                    int(run["budget"]),
                                    int(run["seed"]),
                                )
                                for run in runs
                                if run.get("state") == "completed"
                            }
                            if (workload_id, policy, budget, seed) in completed_keys:
                                continue
                            run_started = time.perf_counter()
                            report["active_run"] = {
                                "workload_id": workload_id,
                                "policy": policy,
                                "budget": budget,
                                "seed": seed,
                                "state": "creating_session",
                            }
                            checkpoint()
                            created = _payload(
                                await client.call_tool(
                                    "create_session",
                                    {
                                        "name": f"M12 {workload_id} {policy} budget {budget} seed {seed}",
                                        "workload_id": workload_id,
                                        "objectives": objectives,
                                        "selection_policy": {
                                            "type": "lexicographic",
                                            "metrics": [
                                                "function_latency_ms",
                                                "function_throughput_per_second",
                                            ],
                                        },
                                        "budget": {
                                            "max_trials": budget + 1,
                                            "max_runtime_seconds": SESSION_RUNTIME_SECONDS,
                                        },
                                    },
                                )
                            )
                            session_id = str(created["session_id"])
                            candidate_ids: dict[str, str] = {}
                            candidate_by_id: dict[str, dict[str, Any]] = {}
                            for arm in arms:
                                registration_args: dict[str, Any] = {
                                    "session_id": session_id,
                                    "implementation_ref": arm["implementation_ref"],
                                    "baseline": (
                                        arm["implementation_ref"] == pin["baseline"]
                                        and arm["configuration"] == {}
                                    ),
                                }
                                if arm["configuration"]:
                                    registration_args["configuration"] = arm[
                                        "configuration"
                                    ]
                                registration = _payload(
                                    await client.call_tool(
                                        "register_candidate", registration_args
                                    )
                                )
                                candidate_id = str(registration["candidate_id"])
                                arm_key = (
                                    arm["implementation_ref"]
                                    + "["
                                    + json.dumps(arm["configuration"], sort_keys=True)
                                    + "]"
                                )
                                candidate_ids[arm_key] = candidate_id
                                candidate_by_id[candidate_id] = arm
                            baseline_id = next(
                                candidate_id
                                for candidate_id, arm in candidate_by_id.items()
                                if arm["implementation_ref"] == pin["baseline"]
                                and arm["configuration"] == {}
                            )
                            ordered_ids = [baseline_id] + sorted(
                                candidate_id
                                for candidate_id in candidate_by_id
                                if candidate_id != baseline_id
                            )
                            measurements: list[dict[str, Any]] = []
                            decision_log: list[dict[str, Any]] = []
                            active: dict[str, Any] = {
                                "workload_id": workload_id,
                                "policy": policy,
                                "budget": budget,
                                "seed": seed,
                                "session_id": session_id,
                                "state": "in_progress",
                            }
                            report["active_run"] = active
                            checkpoint()
                            for step in range(budget):
                                if policy.startswith("adaptive_"):
                                    mode = (
                                        "full_coverage"
                                        if policy == "adaptive_full_coverage"
                                        else "budgeted_subset"
                                    )
                                    adaptive_budget: dict[str, Any] = {
                                        "max_experiments": budget + 1,
                                        "max_execution_seconds": SESSION_RUNTIME_SECONDS,
                                        "max_wallclock_seconds": 7200.0,
                                        "max_repetitions": budget,
                                        "minimum_confidence": 0.95,
                                        "minimum_expected_improvement_per_second": 0.0,
                                        "exploration_mode": mode,
                                    }
                                    if mode == "budgeted_subset":
                                        adaptive_budget[
                                            "exploration_candidate_limit"
                                        ] = max(2, (budget + 1) // 2)
                                    proposal = _payload(
                                        await client.call_tool(
                                            "suggest_adaptive_experiment",
                                            {
                                                "session_id": session_id,
                                                "objective_metric": "function_latency_ms",
                                                "seed": seed,
                                                "budget": adaptive_budget,
                                            },
                                        )
                                    )
                                    decision_log.append(proposal)
                                    chosen_id = proposal.get("candidate_id")
                                    if not isinstance(chosen_id, str):
                                        break
                                elif policy == "fixed_order":
                                    already = {
                                        row["candidate_id"] for row in measurements
                                    }
                                    chosen_id = next(
                                        (
                                            item
                                            for item in ordered_ids
                                            if item not in already
                                        ),
                                        None,
                                    )
                                    if chosen_id is None:
                                        break
                                else:
                                    raise RuntimeError(f"unknown policy {policy}")
                                result = _payload(
                                    await client.call_tool(
                                        "benchmark",
                                        {
                                            "session_id": session_id,
                                            "candidate_id": chosen_id,
                                            "request_id": f"m12-cross-{workload_id}-{policy}-{budget}-{seed}-{step}",
                                        },
                                    )
                                )
                                arm = candidate_by_id[chosen_id]
                                metrics = result.get("metrics", [])
                                metric_map = {
                                    item["metric"]: item
                                    for item in metrics
                                    if isinstance(item, dict) and "metric" in item
                                }
                                measurements.append(
                                    {
                                        "experiment_id": result["experiment_id"],
                                        "candidate_id": chosen_id,
                                        "implementation_ref": arm["implementation_ref"],
                                        "configuration": arm["configuration"],
                                        "correctness": result["correctness"],
                                        "execution_status": result.get(
                                            "execution_status"
                                        ),
                                        "metrics": metric_map,
                                    }
                                )
                                active["experiments_completed"] = len(measurements)
                                checkpoint()

                            optimized = _payload(
                                await client.call_tool(
                                    "optimize", {"session_id": session_id}
                                )
                            )
                            selected_id = optimized.get("selected_candidate_id")
                            validation: dict[str, Any] = {"status": "not_selected"}
                            if isinstance(selected_id, str):
                                validation = _payload(
                                    await client.call_tool(
                                        "validate",
                                        {
                                            "session_id": session_id,
                                            "candidate_id": selected_id,
                                            "request_id": f"m12-cross-holdout-{workload_id}-{policy}-{budget}-{seed}",
                                        },
                                    )
                                )
                            all_candidates = list(candidate_by_id)
                            fresh_comparison: dict[str, Any] | None = None
                            compared = await client.call_tool(
                                "compare",
                                {
                                    "session_id": session_id,
                                    "candidate_ids": all_candidates,
                                },
                            )
                            if not compared.isError:
                                fresh_comparison = _payload(compared)
                            state = _payload(
                                await client.call_tool(
                                    "get_session",
                                    {"session_id": session_id, "limit": 100},
                                )
                            )
                            expected_ids = {
                                str(row["experiment_id"]) for row in measurements
                            }
                            if isinstance(validation.get("experiment_id"), str):
                                expected_ids.add(str(validation["experiment_id"]))
                            actual_ids = {
                                str(row["id"]) for row in state.get("experiments", [])
                            }
                            if expected_ids != actual_ids:
                                raise RuntimeError(
                                    f"persisted experiment readback mismatch: {session_id}"
                                )
                            selected_arm = (
                                candidate_by_id[selected_id]
                                if isinstance(selected_id, str)
                                else None
                            )
                            run = {
                                **active,
                                "state": "completed",
                                "workload_manifest_sha256": pin["sha256"],
                                "candidate_ids": candidate_ids,
                                "candidate_arm_count": len(arms),
                                "experiment_count": len(measurements),
                                "experiments": measurements,
                                "adaptive_decisions": decision_log,
                                "optimizer_recommendation": optimized,
                                "selected_candidate": selected_arm,
                                "holdout_validation": validation,
                                "fresh_mcp_comparison": fresh_comparison,
                                "persisted_session_readback": state,
                                "persisted_experiment_ids_verified": True,
                                "charged_execution_seconds": float(
                                    state["budget"]["charged_seconds"]
                                ),
                                "session_wallclock_seconds": time.perf_counter()
                                - run_started,
                            }
                            runs.append(run)
                            report.pop("active_run", None)
                            checkpoint()
                            print(
                                f"completed {workload_id} {policy} budget={budget} seed={seed} trials={len(measurements)}",
                                file=sys.stderr,
                                flush=True,
                            )
    report["finished_at_utc"] = datetime.now(UTC).isoformat()
    report["complete"] = True
    checkpoint()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(_run(args))


if __name__ == "__main__":
    main()
