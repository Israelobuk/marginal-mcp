"""Fresh MCP readback and paired analysis for the M12 approved-workload run."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import statistics
import sys
import tomllib
from collections import defaultdict
from pathlib import Path
from typing import Any, cast

import duckdb
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from marginal.statistics.comparison import compare_relative_paired
from marginal.statistics.confidence import bootstrap_interval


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


def _candidate_values(
    raw_rows: list[tuple[str, float, str]],
) -> tuple[dict[str, float], dict[str, str]]:
    by_pair: dict[str, list[float]] = defaultdict(list)
    for pair, value, _scope in raw_rows:
        by_pair[pair].append(value)
    return (
        {pair: statistics.fmean(values) for pair, values in by_pair.items()},
        {pair: pair for pair in by_pair},
    )


def _metric_points(run: dict[str, Any]) -> dict[str, dict[str, float]]:
    values: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for item in run["experiments"]:
        if item.get("correctness") != "passed":
            continue
        for metric, result in item.get("metrics", {}).items():
            estimate = result.get("estimate")
            if isinstance(estimate, (int, float)) and not isinstance(estimate, bool):
                values[str(item["implementation_ref"])][metric].append(float(estimate))
    return {
        ref: {metric: statistics.fmean(samples) for metric, samples in metrics.items()}
        for ref, metrics in values.items()
    }


def _frontier(points: dict[str, dict[str, float]]) -> set[str]:
    result: set[str] = set()
    for candidate, point in points.items():
        if not any(
            all(
                metric in other and other[metric] <= value
                for metric, value in point.items()
            )
            and any(other[metric] < value for metric, value in point.items())
            for other_id, other in points.items()
            if other_id != candidate
        ):
            result.add(candidate)
    return result


def _hypervolume(
    points: dict[str, dict[str, float]], reference: tuple[float, float]
) -> float:
    all_rows = [
        (point["function_latency_ms"], point["peak_rss_bytes"])
        for point in points.values()
        if "function_latency_ms" in point and "peak_rss_bytes" in point
    ]
    rows = sorted(
        point
        for point in all_rows
        if not any(
            other[0] <= point[0]
            and other[1] <= point[1]
            and (other[0] < point[0] or other[1] < point[1])
            for other in all_rows
        )
    )
    best_y = reference[1]
    area = 0.0
    for index, (x, y) in enumerate(rows):
        best_y = min(best_y, y)
        next_x = rows[index + 1][0] if index + 1 < len(rows) else reference[0]
        if next_x > x:
            area += (next_x - x) * max(0.0, reference[1] - best_y)
    return area


async def analyze(config: Path, source: Path, output: Path) -> None:
    report = json.loads(source.read_text(encoding="utf-8"))
    if not report.get("complete") or len(report.get("runs", [])) != 36:
        raise RuntimeError("Expected the complete 36-session MCP comparison.")
    root = Path(__file__).resolve().parents[2]
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "marginal", "serve", "--config", str(config)],
        cwd=root,
    )
    readbacks: dict[str, dict[str, Any]] = {}
    comparisons: dict[str, dict[str, Any]] = {}
    async with (
        stdio_client(params) as (read_stream, write_stream),
        ClientSession(read_stream, write_stream) as client,
    ):
        await client.initialize()
        for run in report["runs"]:
            session_id = str(run["session_id"])
            state = _payload(
                await client.call_tool(
                    "get_session", {"session_id": session_id, "limit": 100}
                )
            )
            expected_ids = {str(item["experiment_id"]) for item in run["experiments"]}
            validation_rows = run.get("holdout_validations", [])
            if not validation_rows and isinstance(run.get("holdout_validation"), dict):
                prior_validation = run["holdout_validation"]
                if isinstance(prior_validation.get("result"), dict):
                    validation_rows = [prior_validation]
            expected_ids.update(
                str(item["result"]["experiment_id"]) for item in validation_rows
            )
            actual_ids = {str(item["id"]) for item in state.get("experiments", [])}
            if expected_ids != actual_ids:
                raise RuntimeError(
                    f"Fresh persisted MCP readback mismatch for session {session_id}"
                )
            refs = list(
                dict.fromkeys(
                    str(item["implementation_ref"]) for item in run["experiments"]
                )
            )
            baseline_id = str(run["candidate_ids"]["native"])
            pair_results: dict[str, Any] = {}
            for ref in refs:
                if ref == "native":
                    continue
                result = await client.call_tool(
                    "compare",
                    {
                        "session_id": session_id,
                        "candidate_ids": [
                            baseline_id,
                            str(run["candidate_ids"][ref]),
                        ],
                    },
                )
                pair_results[ref] = (
                    {"status": "incompatible", "error": str(result.content)}
                    if result.isError
                    else {"status": "compared", "result": _payload(result)}
                )
            if pair_results:
                comparisons[session_id] = pair_results
            readbacks[session_id] = state

    with config.open("rb") as config_file:
        host_config = tomllib.load(config_file)
    database_path = Path(str(host_config["database_path"]))
    connection = duckdb.connect(str(database_path), read_only=True)
    try:
        session_ids = [str(run["session_id"]) for run in report["runs"]]
        placeholders = ",".join("?" for _ in session_ids)
        rows = connection.execute(
            f"""
            SELECT CAST(e.session_id AS VARCHAR), CAST(e.candidate_id AS VARCHAR),
                   e.phase, r.correctness, m.metric, CAST(m.payload AS VARCHAR)
            FROM experiments e
            JOIN results r USING (experiment_id)
            JOIN measurements m USING (experiment_id)
            WHERE CAST(e.session_id AS VARCHAR) IN ({placeholders})
            """,
            session_ids,
        ).fetchall()
    finally:
        connection.close()

    measured: dict[tuple[str, str, str], list[tuple[str, float, str]]] = defaultdict(
        list
    )
    for session_id, candidate_id, phase, correctness, metric, payload in rows:
        if phase != "benchmark" or correctness != "passed":
            continue
        sample = json.loads(payload)
        pair = str(
            sample.get("pair_id")
            or f"{sample['experiment_id']}:{sample['sample_index']}"
        )
        value = float(sample["value"])
        scope = str(sample["measurement_scope"])
        measured[(session_id, candidate_id, metric)].append((pair, value, scope))

    for run in report["runs"]:
        session_id = str(run["session_id"])
        baseline_id = str(run["candidate_ids"]["native"])
        baseline_ref = "native"
        baseline_estimates: dict[str, Any] = {}
        for ref, candidate_id_value in run["candidate_ids"].items():
            if ref == baseline_ref:
                continue
            candidate_id = str(candidate_id_value)
            effects: dict[str, Any] = {}
            for metric in (
                "function_latency_ms",
                "process_latency_ms",
                "cpu_seconds",
                "peak_rss_bytes",
            ):
                candidate_rows = measured.get((session_id, candidate_id, metric), [])
                baseline_rows = measured.get((session_id, baseline_id, metric), [])
                candidate_scopes = {row[2] for row in candidate_rows}
                baseline_scopes = {row[2] for row in baseline_rows}
                if not candidate_rows or candidate_scopes != baseline_scopes:
                    continue
                candidate_values, candidate_blocks = _candidate_values(candidate_rows)
                baseline_values, _baseline_blocks = _candidate_values(baseline_rows)
                common = candidate_values.keys() & baseline_values.keys()
                if not common:
                    continue
                comparison = compare_relative_paired(
                    {key: candidate_values[key] for key in common},
                    {key: baseline_values[key] for key in common},
                    metric=metric,
                    unit="ms"
                    if metric.endswith("_ms")
                    else "bytes"
                    if metric == "peak_rss_bytes"
                    else "s",
                    seed=0,
                    block_by_pair={key: candidate_blocks[key] for key in common},
                )
                interval = comparison.interval
                effects[metric] = {
                    "improvement_pct": comparison.improvement_pct,
                    "ci95": [interval.lower, interval.upper] if interval else None,
                    "paired_cases": comparison.paired_count,
                    "independent_blocks": comparison.independent_blocks,
                    "warnings": list(comparison.warnings),
                    "interval_method": interval.method if interval else None,
                    "measurement_scope": next(iter(candidate_scopes)),
                }
            baseline_estimates[ref] = effects
        run["baseline_relative_improvements"] = baseline_estimates
        run["fresh_mcp_comparison"] = comparisons.get(session_id)
        run["fresh_mcp_readback_verified"] = session_id in readbacks
        run["fresh_mcp_readback"] = readbacks.get(session_id)

    by_scenario = {
        (int(run["seed"]), int(run["budget"]), str(run["policy"])): run
        for run in report["runs"]
    }
    summaries: dict[str, Any] = {}
    paired_effects: dict[str, Any] = {}
    budgets = sorted({int(run["budget"]) for run in report["runs"]})
    policies = report["policies"]
    seeds = sorted({int(run["seed"]) for run in report["runs"]})
    for budget in budgets:
        exhaustive_runs = [by_scenario[(seed, budget, "exhaustive")] for seed in seeds]
        for policy in policies:
            policy_runs = [by_scenario[(seed, budget, policy)] for seed in seeds]
            frontier_recovery: list[float] = []
            hypervolume_delta: list[float] = []
            high_quality_steps: list[int | None] = []
            for run, oracle in zip(policy_runs, exhaustive_runs, strict=True):
                own = _metric_points(run)
                truth = _metric_points(oracle)
                own_frontier = _frontier(own)
                truth_frontier = _frontier(truth)
                frontier_recovery.append(
                    len(own_frontier & truth_frontier) / max(1, len(truth_frontier))
                )
                reference = (
                    max(point["function_latency_ms"] for point in truth.values()) * 1.1,
                    max(point["peak_rss_bytes"] for point in truth.values()) * 1.1,
                )
                hypervolume_delta.append(
                    _hypervolume(truth, reference) - _hypervolume(own, reference)
                )
                best = min(point["function_latency_ms"] for point in truth.values())
                high_quality_steps.append(
                    next(
                        (
                            index + 1
                            for index, item in enumerate(run["experiments"])
                            if item.get("correctness") == "passed"
                            and isinstance(
                                item.get("function_latency_ms"), (int, float)
                            )
                            and float(item["function_latency_ms"]) <= best * 1.10
                        ),
                        None,
                    )
                )
            summaries[f"{policy};budget={budget}"] = {
                "paired_search_seeds": len(seeds),
                "mean_frontier_recovery_fraction": statistics.fmean(frontier_recovery),
                "mean_hypervolume_exhaustive_minus_policy": statistics.fmean(
                    hypervolume_delta
                ),
                "high_quality_discovery_experiments_by_seed": high_quality_steps,
                "mean_high_quality_discovery_experiments": (
                    statistics.fmean(
                        float(x) for x in high_quality_steps if x is not None
                    )
                    if any(x is not None for x in high_quality_steps)
                    else None
                ),
            }
        for policy in policies:
            if policy == "exhaustive":
                continue
            for field in (
                "experiments_used",
                "charged_execution_seconds",
                "total_wallclock_seconds",
                "optimizer_overhead_seconds",
            ):
                differences = [
                    float(by_scenario[(seed, budget, policy)][field])
                    - float(by_scenario[(seed, budget, "exhaustive")][field])
                    for seed in seeds
                ]
                interval = bootstrap_interval(
                    differences,
                    block_ids=[str(seed) for seed in seeds],
                    resamples=10_000,
                    seed=20261212 + budget + len(field),
                )
                paired_effects[f"{policy}-minus-exhaustive;budget={budget};{field}"] = {
                    "mean_effect": statistics.fmean(differences),
                    "ci95": [interval.lower, interval.upper],
                    "unit": "experiments" if field == "experiments_used" else "seconds",
                    "paired_search_seeds": len(seeds),
                }

    output.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "source_file": str(source),
                "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                "fresh_mcp_readbacks_verified": len(readbacks),
                "fresh_mcp_comparisons": len(comparisons),
                "database_read_only": True,
                "host_pinned_workload_seed": 42,
                "search_seed_count": len(seeds),
                "confidence_note": "Paired intervals are exploratory with three optimizer seeds and one pinned workload input seed. Independent bootstrap blocks are input case IDs within each experiment.",
                "hypervolume_note": "The signed difference is exhaustive one-pass hypervolume minus policy hypervolume on noisy observed estimates, using the exhaustive sample's reference point. It is not true frontier regret and may be negative when the policy's repeated estimates exceed the one-pass noisy reference.",
                "summaries": summaries,
                "paired_effects_vs_exhaustive": paired_effects,
                "runs": report["runs"],
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(analyze(args.config, args.source, args.output))


if __name__ == "__main__":
    main()
