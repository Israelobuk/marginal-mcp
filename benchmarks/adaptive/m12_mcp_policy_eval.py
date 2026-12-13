"""Run matched-budget M12 policies through a host-configured Marginal MCP server.

This client accepts only a configured, pinned workload and its approved candidate
references. It supplies no candidate code or manifest paths to MCP tools.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import sys
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from marginal.statistics.confidence import bootstrap_interval

POLICIES = (
    "adaptive_cost_aware",
    "exhaustive",
    "random",
    "greedy",
    "uniform",
    "cost_unaware_bo",
)
EXPECTED_WORKLOAD_HASH = (
    "1efc7212afef0d70aa54e8d6885864de1df5dfd731d45cf5f2b53f5848ad9df6"
)
EXPERIMENT_REPETITIONS = 4
SESSION_RUNTIME_SECONDS = 120.0


def _payload(result: Any) -> dict[str, Any]:
    if result.isError:
        raise RuntimeError(str(result.content))
    if result.structuredContent is not None:
        return cast(dict[str, Any], result.structuredContent)
    for item in result.content:
        if item.type == "text":
            value = json.loads(item.text)
            if isinstance(value, dict):
                return cast(dict[str, Any], value)
    raise RuntimeError("MCP response did not contain a JSON object")


def _metric_map(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    metrics = result.get("metrics", [])
    return {
        str(metric["metric"]): metric
        for metric in metrics
        if isinstance(metric, dict) and isinstance(metric.get("metric"), str)
    }


def _candidate_metrics(run: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rows = [
        _metric_map(item)
        for item in run["experiments"]
        if item.get("correctness") == "passed"
    ]
    by_metric: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        for name, item in row.items():
            value = item.get("estimate")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                by_metric[name].append(float(value))
    return {
        name: {"estimate": statistics.fmean(values), "observations": len(values)}
        for name, values in by_metric.items()
    }


def _choose(
    policy: str,
    candidate_refs: list[str],
    baseline_ref: str,
    experiments: list[dict[str, Any]],
    *,
    seed: int,
    budget: int,
) -> str | None:
    if not experiments:
        return baseline_ref
    measured: dict[str, list[float]] = defaultdict(list)
    for row in experiments:
        value = row.get("function_latency_ms")
        if row.get("correctness") == "passed" and isinstance(value, (int, float)):
            measured[str(row["implementation_ref"])].append(float(value))
    counts = {ref: 0 for ref in candidate_refs}
    for row in experiments:
        counts[str(row["implementation_ref"])] += 1
    remaining = [ref for ref in candidate_refs if counts[ref] < budget]
    if not remaining:
        return None
    rng = random.Random(seed + len(experiments) * 73)
    if policy == "exhaustive":
        return next((ref for ref in candidate_refs if counts[ref] == 0), None)
    if policy == "random":
        return rng.choice(remaining)
    if policy == "uniform":
        least = min(counts[ref] for ref in remaining)
        return rng.choice([ref for ref in remaining if counts[ref] == least])
    if policy == "greedy":
        known = [ref for ref in remaining if measured[ref]]
        if not known:
            return baseline_ref
        return min(known, key=lambda ref: (statistics.fmean(measured[ref]), ref))
    if policy == "cost_unaware_bo":
        import optuna

        study = optuna.create_study(
            direction="minimize", sampler=optuna.samplers.TPESampler(seed=seed)
        )
        for row in experiments:
            value = row.get("function_latency_ms")
            if row.get("correctness") != "passed" or not isinstance(
                value, (int, float)
            ):
                continue
            ref = str(row["implementation_ref"])
            study.add_trial(
                optuna.trial.create_trial(
                    params={"candidate": candidate_refs.index(ref)},
                    distributions={
                        "candidate": optuna.distributions.IntDistribution(
                            0, len(candidate_refs) - 1
                        )
                    },
                    value=float(value),
                )
            )
        proposal = study.ask()
        index = proposal.suggest_int("candidate", 0, len(candidate_refs) - 1)
        proposed = candidate_refs[index]
        return proposed if proposed in remaining else rng.choice(remaining)
    raise ValueError(f"unknown policy: {policy}")


def _point_frontier(points: dict[str, dict[str, float]]) -> set[str]:
    frontier: set[str] = set()
    for candidate, point in points.items():
        dominated = any(
            all(other[metric] <= point[metric] for metric in point)
            and any(other[metric] < point[metric] for metric in point)
            for other_id, other in points.items()
            if other_id != candidate and all(metric in other for metric in point)
        )
        if not dominated:
            frontier.add(candidate)
    return frontier


def _hypervolume_2d(
    points: dict[str, dict[str, float]], reference: tuple[float, float]
) -> float:
    eligible = [
        (row["function_latency_ms"], row["peak_rss_bytes"])
        for row in points.values()
        if "function_latency_ms" in row and "peak_rss_bytes" in row
    ]
    nondominated = [
        point
        for point in eligible
        if not any(
            other[0] <= point[0] and other[1] <= point[1] and other != point
            for other in eligible
        )
    ]
    ordered = sorted(nondominated)
    area = 0.0
    best_y = reference[1]
    for index, (x, y) in enumerate(ordered):
        best_y = min(best_y, y)
        next_x = ordered[index + 1][0] if index + 1 < len(ordered) else reference[0]
        if next_x > x:
            area += (next_x - x) * max(0.0, reference[1] - best_y)
    return area


def _summarize(runs: list[dict[str, Any]], seeds: int) -> dict[str, Any]:
    by_key: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for run in runs:
        by_key[(str(run["policy"]), int(run["budget"]))].append(run)
    summaries: dict[str, Any] = {}
    for (policy, budget), group in sorted(by_key.items()):
        summaries[f"{policy};budget={budget}"] = {
            "paired_seed_count": len(group),
            "experiments_mean": statistics.fmean(
                int(run["experiments_used"]) for run in group
            ),
            "charged_execution_seconds_mean": statistics.fmean(
                float(run["charged_execution_seconds"]) for run in group
            ),
            "total_wallclock_seconds_mean": statistics.fmean(
                float(run["total_wallclock_seconds"]) for run in group
            ),
            "optimizer_overhead_seconds_mean": statistics.fmean(
                float(run["optimizer_overhead_seconds"]) for run in group
            ),
            "pareto_frontier_size_mean": statistics.fmean(
                len(run["recommendation"].get("frontier", [])) for run in group
            ),
            "incorrect_experiments_mean": statistics.fmean(
                sum(item.get("correctness") != "passed" for item in run["experiments"])
                for run in group
            ),
            "holdout_validations": [run["holdout_validation"] for run in group],
        }

    paired: dict[str, Any] = {}
    exhaustive = {
        (int(run["budget"]), int(run["seed"])): run
        for run in runs
        if run["policy"] == "exhaustive"
    }
    for policy in POLICIES:
        if policy == "exhaustive":
            continue
        policy_runs = [run for run in runs if run["policy"] == policy]
        for budget in sorted({int(run["budget"]) for run in policy_runs}):
            left = sorted(
                (run for run in policy_runs if int(run["budget"]) == budget),
                key=lambda run: int(run["seed"]),
            )
            if any((budget, int(run["seed"])) not in exhaustive for run in left):
                continue
            right = [exhaustive[(budget, int(run["seed"]))] for run in left]
            if len(left) != seeds:
                continue
            for field, unit in (
                ("experiments_used", "experiments"),
                ("charged_execution_seconds", "seconds"),
                ("total_wallclock_seconds", "seconds"),
                ("optimizer_overhead_seconds", "seconds"),
            ):
                differences = [
                    float(a[field]) - float(b[field])
                    for a, b in zip(left, right, strict=True)
                ]
                interval = bootstrap_interval(
                    differences,
                    block_ids=[str(run["seed"]) for run in left],
                    resamples=5000,
                    seed=20261212 + budget + len(field),
                )
                paired[f"{policy}-minus-exhaustive;budget={budget};{field}"] = {
                    "mean_effect": statistics.fmean(differences),
                    "ci95": [interval.lower, interval.upper],
                    "unit": unit,
                    "paired_seeds": len(differences),
                }
    return {"summaries": summaries, "paired_effects": paired}


async def run(config: Path, output: Path, seeds: int) -> None:
    root = Path(__file__).resolve().parents[2]
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "marginal", "serve", "--config", str(config)],
        cwd=root,
    )
    report: dict[str, Any] = {
        "schema_version": 1,
        "experiment_type": "host-approved Marginal MCP adaptive-policy comparison",
        "started_at_utc": datetime.now(UTC).isoformat(),
        "host_config_path": str(config),
        "expected_workload_id": "sort-v1",
        "expected_manifest_sha256": EXPECTED_WORKLOAD_HASH,
        "policies": list(POLICIES),
        "seed_count": seeds,
        "experiment_repetitions": EXPERIMENT_REPETITIONS,
        "runs": [],
        "failed_or_incomplete_attempts": [],
        "complete": False,
    }
    runs: list[dict[str, Any]] = report["runs"]

    def checkpoint() -> None:
        report["analysis"] = _summarize(runs, seeds) if runs else {}
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_suffix(output.suffix + ".tmp")
        temporary.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        temporary.replace(output)

    async with stdio_client(params) as (read_stream, write_stream):  # noqa: SIM117
        async with ClientSession(read_stream, write_stream) as client:
            await client.initialize()
            workloads = _payload(
                await client.call_tool("list_workloads", {"limit": 100})
            )
            approved = [
                row
                for row in workloads["items"]
                if row["workload_id"] == "sort-v1"
                and row["approval_status"] == "approved"
            ]
            if (
                len(approved) != 1
                or approved[0]["manifest_hash"] != EXPECTED_WORKLOAD_HASH
            ):
                raise RuntimeError(
                    "Host MCP does not expose the expected approved sort-v1 fingerprint."
                )
            workload = _payload(
                await client.call_tool("describe_workload", {"workload_ref": "sort-v1"})
            )["workload"]
            if workload["approved_candidate_count"] != 5:
                raise RuntimeError("Expected exactly five approved sort-v1 candidates.")
            catalog = _payload(
                await client.call_tool(
                    "list_candidates", {"workload_ref": "sort-v1", "limit": 100}
                )
            )["items"]
            refs = [str(row["implementation_ref"]) for row in catalog]
            if len(refs) != 5 or any(
                row["approval_status"] != "approved" for row in catalog
            ):
                raise RuntimeError("Candidate catalog is incomplete or not approved.")
            if "native" not in refs:
                raise RuntimeError("The expected native baseline candidate is missing.")
            report["verified_mcp_workload"] = approved[0]
            report["verified_mcp_candidates"] = catalog
            report["workload_contract"] = workload
            checkpoint()

            for seed_index in range(seeds):
                seed = 20261212 + seed_index * 100_003
                for budget in (len(refs), len(refs) * 2):
                    for policy in POLICIES:
                        started = time.perf_counter()
                        created = _payload(
                            await client.call_tool(
                                "create_session",
                                {
                                    "name": f"M12 {policy} seed {seed} budget {budget}",
                                    "workload_id": "sort-v1",
                                    "objectives": [
                                        {
                                            "metric": "function_latency_ms",
                                            "direction": "minimize",
                                            "unit": "ms",
                                        },
                                        {
                                            "metric": "process_latency_ms",
                                            "direction": "minimize",
                                            "unit": "ms",
                                        },
                                        {
                                            "metric": "peak_rss_bytes",
                                            "direction": "minimize",
                                            "unit": "bytes",
                                        },
                                        {
                                            "metric": "cpu_seconds",
                                            "direction": "minimize",
                                            "unit": "s",
                                        },
                                    ],
                                    "selection_policy": {
                                        "type": "lexicographic",
                                        "metrics": [
                                            "function_latency_ms",
                                            "peak_rss_bytes",
                                        ],
                                    },
                                    "budget": {
                                        # Reserve one independent validation trial.
                                        "max_trials": budget + 1,
                                        "max_runtime_seconds": SESSION_RUNTIME_SECONDS,
                                    },
                                },
                            )
                        )
                        session_id = str(created["session_id"])
                        candidate_ids: dict[str, str] = {}
                        for ref in refs:
                            registration = _payload(
                                await client.call_tool(
                                    "register_candidate",
                                    {
                                        "session_id": session_id,
                                        "implementation_ref": ref,
                                        "baseline": ref == "native",
                                    },
                                )
                            )
                            candidate_ids[ref] = str(registration["candidate_id"])
                        measurements: list[dict[str, Any]] = []
                        optimizer_overhead = 0.0
                        active_run = {
                            "policy": policy,
                            "seed": seed,
                            "budget": budget,
                            "session_id": session_id,
                            "candidate_ids": candidate_ids,
                            "experiments": measurements,
                            "state": "in_progress",
                        }
                        report["active_run"] = active_run
                        checkpoint()
                        while len(measurements) < budget:
                            choose_start = time.perf_counter()
                            if policy == "adaptive_cost_aware":
                                choice = _payload(
                                    await client.call_tool(
                                        "suggest_adaptive_experiment",
                                        {
                                            "session_id": session_id,
                                            "objective_metric": "function_latency_ms",
                                            "seed": seed,
                                            "budget": {
                                                # Holdout validation is also counted by
                                                # the adaptive execution boundary.
                                                "max_experiments": budget + 1,
                                                "max_execution_seconds": SESSION_RUNTIME_SECONDS,
                                                "max_wallclock_seconds": 900.0,
                                                "max_repetitions": 4,
                                                "minimum_confidence": 0.95,
                                                "minimum_expected_improvement_per_second": 0.0,
                                            },
                                        },
                                    )
                                )
                                chosen_id = choice.get("candidate_id")
                                chosen_ref = next(
                                    (
                                        ref
                                        for ref, value in candidate_ids.items()
                                        if value == chosen_id
                                    ),
                                    None,
                                )
                                optimizer_overhead += time.perf_counter() - choose_start
                                if chosen_ref is None:
                                    break
                            else:
                                chosen_ref = _choose(
                                    policy,
                                    refs,
                                    "native",
                                    measurements,
                                    seed=seed,
                                    budget=budget,
                                )
                                optimizer_overhead += time.perf_counter() - choose_start
                                if chosen_ref is None:
                                    break
                            measured = _payload(
                                await client.call_tool(
                                    "benchmark",
                                    {
                                        "session_id": session_id,
                                        "candidate_id": candidate_ids[chosen_ref],
                                        "request_id": f"m12-{policy}-{seed}-{budget}-{len(measurements)}",
                                        "repetitions": EXPERIMENT_REPETITIONS,
                                    },
                                )
                            )
                            metric_map = _metric_map(measured)
                            measurements.append(
                                {
                                    "experiment_id": measured.get("experiment_id"),
                                    "implementation_ref": chosen_ref,
                                    "candidate_id": candidate_ids[chosen_ref],
                                    "status": measured.get("status"),
                                    "correctness": measured.get("correctness"),
                                    "optimizer_seed": seed,
                                    "workload_input_seed": 42,
                                    "metrics": metric_map,
                                    "function_latency_ms": metric_map.get(
                                        "function_latency_ms", {}
                                    ).get("estimate"),
                                }
                            )
                            checkpoint()
                            if measured.get("status") != "completed":
                                break
                        if not any(
                            item.get("implementation_ref") == "native"
                            for item in measurements
                        ):
                            raise RuntimeError(
                                f"Baseline was not measured for session {session_id}."
                            )
                        optimized = _payload(
                            await client.call_tool(
                                "optimize", {"session_id": session_id}
                            )
                        )
                        validation: dict[str, Any] = {"status": "not_selected"}
                        selected_id = optimized.get("selected_candidate_id")
                        if isinstance(selected_id, str):
                            selected_ref = next(
                                (
                                    ref
                                    for ref, value in candidate_ids.items()
                                    if value == selected_id
                                ),
                                None,
                            )
                            if selected_ref is not None:
                                valid = _payload(
                                    await client.call_tool(
                                        "validate",
                                        {
                                            "session_id": session_id,
                                            "candidate_id": selected_id,
                                            "request_id": f"m12-holdout-{policy}-{seed}-{budget}",
                                        },
                                    )
                                )
                                validation = {
                                    "implementation_ref": selected_ref,
                                    "result": valid,
                                }
                        state = _payload(
                            await client.call_tool(
                                "get_session", {"session_id": session_id, "limit": 100}
                            )
                        )
                        expected_experiment_ids = {
                            str(item["experiment_id"]) for item in measurements
                        }
                        persisted_ids = {
                            str(item["id"])
                            for item in state.get("experiments", [])
                            if item.get("phase") == "benchmark"
                        }
                        run = {
                            "policy": policy,
                            "seed": seed,
                            "budget": budget,
                            "session_id": session_id,
                            "candidate_ids": candidate_ids,
                            "experiments": measurements,
                            "experiments_used": len(measurements),
                            "optimizer_overhead_seconds": optimizer_overhead,
                            "total_wallclock_seconds": time.perf_counter() - started,
                            "recommendation": optimized,
                            "holdout_validation": validation,
                            "persisted_session_readback": state,
                            "persisted_benchmark_ids_verified": expected_experiment_ids
                            == persisted_ids,
                            "charged_execution_seconds": float(
                                state["budget"]["charged_seconds"]
                            ),
                        }
                        if expected_experiment_ids != persisted_ids:
                            raise RuntimeError(
                                f"MCP persistence verification failed for {session_id}"
                            )
                        runs.append(run)
                        report.pop("active_run", None)
                        checkpoint()
                        print(
                            f"completed {policy} seed={seed} budget={budget} "
                            f"experiments={len(measurements)} frontier={len(optimized.get('frontier', []))}",
                            file=sys.stderr,
                            flush=True,
                        )
    report["analysis"] = _summarize(runs, seeds)
    report["finished_at_utc"] = datetime.now(UTC).isoformat()
    report["complete"] = True
    output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        required=True,
        help="Host-owned Marginal configuration path",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seeds", type=int, default=3)
    args = parser.parse_args()
    if args.seeds < 2:
        raise SystemExit("at least two independent seeds are required")
    asyncio.run(run(args.config, args.output, args.seeds))


if __name__ == "__main__":
    main()
