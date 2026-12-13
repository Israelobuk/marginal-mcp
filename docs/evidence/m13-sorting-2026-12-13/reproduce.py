"""Independently audit the M13 study from raw MCP/DuckDB JSON exports."""

from __future__ import annotations

import json
import math
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from marginal.statistics.comparison import compare_relative_paired

ROOT = Path(__file__).resolve().parents[3]
EVIDENCE = Path(__file__).resolve().parent
SIZES = (32, 4096, 65536)
FAMILIES = (
    "already-sorted",
    "duplicates",
    "int64-boundaries",
    "random-int64",
    "reverse-sorted",
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _case_parts(case_id: str) -> tuple[str, int]:
    family, size = case_id.rsplit("-n", 1)
    return family.removeprefix("optimization-").removeprefix("holdout-"), int(size)


def audit() -> dict[str, Any]:
    raw = read_json(EVIDENCE / "raw-database.json")
    persisted = read_json(EVIDENCE / "persisted-session.json")
    mcp_run = read_json(EVIDENCE / "mcp-run.json")
    previous_analysis = read_json(EVIDENCE / "analysis.json")
    source_root = ROOT / "benchmarks" / "algorithms" / "m13_sorting"
    optimization_cases = read_json(source_root / "optimization.json")
    holdout_cases = read_json(source_root / "holdout.json")
    cases = {
        **{item["id"]: item for item in optimization_cases},
        **{item["id"]: item for item in holdout_cases},
    }

    experiments = raw["experiments"]
    experiment_ids = {item["id"] for item in experiments}
    readback_ids = {item["id"] for item in persisted["experiments"]}
    assert len(experiments) == 7 and len(raw["measurements"]) == 414
    assert experiment_ids == readback_ids
    assert persisted["session"]["id"] == mcp_run["session_id"]
    assert mcp_run["readback_id_match"] and mcp_run["readback_result_match"]
    assert mcp_run["config_sha256_unchanged"] and mcp_run["workflow_complete"]
    assert (
        mcp_run["manifest_sha256"]
        == "f7272a3f34d0c12fba59815e314bcf7c650da7a9ebc39c43d7a44bcdab0eb39d"
    )

    candidate_by_id = {
        item["id"]: item["implementation_ref"] for item in persisted["candidates"]
    }
    assert set(mcp_run["candidate_ids"].values()) == set(candidate_by_id)
    response_experiment_ids = {
        call["response"]["experiment_id"]
        for call in mcp_run["calls"]
        if call["tool"] in {"benchmark", "validate"}
        and isinstance(call.get("response"), dict)
        and isinstance(call["response"].get("experiment_id"), str)
    }
    assert response_experiment_ids == experiment_ids
    measurements_by_experiment: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for measurement in raw["measurements"]:
        measurements_by_experiment[measurement["experiment_id"]].append(measurement)

    coverage: dict[str, Any] = {}
    for experiment in experiments:
        split = "holdout" if experiment["split"] == "holdout" else "optimization"
        candidate = candidate_by_id[experiment["candidate_id"]]
        rows = measurements_by_experiment[experiment["id"]]
        case_ids = sorted({row["pair_id"] for row in rows})
        if not rows:
            coverage[f"{split}:{candidate}"] = {
                "case_count": 0,
                "status": "no numeric evidence",
            }
            continue
        case_parts = [_case_parts(case_id) for case_id in case_ids]
        coverage[f"{split}:{candidate}"] = {
            "experiment_id": experiment["id"],
            "case_count": len(case_ids),
            "sizes": sorted({size for _family, size in case_parts}),
            "families": sorted({family for family, _size in case_parts}),
            "case_ids": case_ids,
        }

    # Validate stored row-level throughput against pinned input lengths/raw latency.
    raw_lookup = {
        (
            row["experiment_id"],
            row["input_id"],
            row["sample_index"],
            row["metric"],
        ): row
        for row in raw["measurements"]
    }
    throughput_checks = 0
    for measurement in raw["measurements"]:
        metric = measurement["metric"]
        if metric not in {
            "function_throughput_per_second",
            "process_throughput_per_second",
        }:
            continue
        latency_metric = metric.removesuffix("_throughput_per_second") + "_latency_ms"
        latency = raw_lookup[
            (
                measurement["experiment_id"],
                measurement["input_id"],
                measurement["sample_index"],
                latency_metric,
            )
        ]["value"]
        work_units = len(cases[measurement["pair_id"]]["input"])
        expected = work_units * 1000.0 / latency
        assert math.isclose(measurement["value"], expected, rel_tol=1e-12, abs_tol=1e-9)
        throughput_checks += 1
    assert throughput_checks == 138

    # Verify aggregate estimates from each experiment against medians of raw rows.
    result_by_exp = {item["experiment_id"]: item for item in raw["results"]}
    aggregate_checks = 0
    for experiment_id, result in result_by_exp.items():
        rows_by_metric: dict[str, list[float]] = defaultdict(list)
        for row in measurements_by_experiment[experiment_id]:
            rows_by_metric[row["metric"]].append(row["value"])
        for metric in result["metrics"]:
            values = rows_by_metric[metric["metric"]]
            assert values
            assert math.isclose(
                metric["estimate"],
                statistics.median(values),
                rel_tol=1e-12,
                abs_tol=1e-12,
            )
            aggregate_checks += 1

    # Recompute four-objective finite Pareto frontier from raw point estimates.
    objective_metrics = [
        "function_latency_ms",
        "process_latency_ms",
        "cpu_seconds",
        "peak_rss_bytes",
    ]
    opt_results: dict[str, dict[str, float]] = {}
    correctness: dict[str, str] = {}
    for experiment in experiments:
        if experiment["split"] != "optimization":
            continue
        result = result_by_exp[experiment["id"]]
        candidate = candidate_by_id[experiment["candidate_id"]]
        correctness[candidate] = result["correctness"]
        opt_results[candidate] = {
            metric["metric"]: metric["estimate"] for metric in result["metrics"]
        }
    eligible = {
        name: metrics
        for name, metrics in opt_results.items()
        if correctness[name] == "passed"
        and all(metric in metrics for metric in objective_metrics)
    }
    frontier = sorted(
        name
        for name, point in eligible.items()
        if not any(
            other != name
            and all(
                eligible[other][metric] <= point[metric] for metric in objective_metrics
            )
            and any(
                eligible[other][metric] < point[metric] for metric in objective_metrics
            )
            for other in eligible
        )
    )
    persisted_frontier = sorted(
        candidate_by_id[item] for item in persisted["recommendation"]["frontier"]
    )
    assert frontier == persisted_frontier
    assert persisted["recommendation"]["selected_candidate_id"] is None
    assert mcp_run["optimization"]["infeasible"][0]["reasons"] == ["correctness failed"]
    for candidate in ("python-sort", "numpy-sort", "c-qsort"):
        assert coverage[f"optimization:{candidate}"]["case_count"] == 15
        assert correctness[candidate] == "passed"
        assert coverage[f"holdout:{candidate}"]["case_count"] == 8
    assert all(
        result_by_exp[item["id"]]["correctness"] == "passed"
        for item in experiments
        if item["split"] == "holdout"
    )

    # Independently reproduce all relative reduction point estimates and rerun CIs
    # from raw per-case pairs with a recorded deterministic seed.
    reductions: list[dict[str, Any]] = []
    for candidate in ("numpy-sort", "c-qsort"):
        candidate_exp = next(
            item
            for item in experiments
            if item["split"] == "optimization"
            and candidate_by_id[item["candidate_id"]] == candidate
        )
        baseline_exp = next(
            item
            for item in experiments
            if item["split"] == "optimization"
            and candidate_by_id[item["candidate_id"]] == "python-sort"
        )
        for metric in ("function_latency_ms", "process_latency_ms"):
            candidate_rows = [
                row
                for row in measurements_by_experiment[candidate_exp["id"]]
                if row["metric"] == metric
            ]
            baseline_rows = [
                row
                for row in measurements_by_experiment[baseline_exp["id"]]
                if row["metric"] == metric
            ]
            candidate_values = {row["pair_id"]: row["value"] for row in candidate_rows}
            baseline_values = {row["pair_id"]: row["value"] for row in baseline_rows}
            assert len(candidate_values) == len(baseline_values) == 15
            for size in SIZES:
                pairs = sorted(
                    pair for pair in candidate_values if _case_parts(pair)[1] == size
                )
                assert len(pairs) == 5
                paired_candidate = {pair: candidate_values[pair] for pair in pairs}
                paired_baseline = {pair: baseline_values[pair] for pair in pairs}
                result = compare_relative_paired(
                    paired_candidate,
                    paired_baseline,
                    metric=metric,
                    unit="ms",
                    resamples=10_000,
                    seed=20261213,
                )
                old = next(
                    item
                    for item in previous_analysis["paired_latency_effects"]
                    if item["candidate"] == candidate
                    and item["metric"] == metric
                    and item["size"] == size
                )
                assert math.isclose(
                    result.improvement_pct, old["latency_reduction_pct"], abs_tol=1e-12
                )
                interval = result.interval
                assert interval is not None
                assert interval.lower <= interval.upper <= 100.0
                reductions.append(
                    {
                        "candidate": candidate,
                        "metric": metric,
                        "size": size,
                        "pairs": pairs,
                        "paired_count": result.paired_count,
                        "independent_blocks": result.independent_blocks,
                        "reduction_pct": result.improvement_pct,
                        "ci95_seed_20261213": [interval.lower, interval.upper],
                        "source_ci95": old["exploratory_ci95"],
                        "source_ci_seed_recorded": False,
                    }
                )

    resource_summary: dict[str, Any] = {}
    for candidate in ("python-sort", "numpy-sort", "c-qsort"):
        experiment = next(
            item
            for item in experiments
            if item["split"] == "optimization"
            and candidate_by_id[item["candidate_id"]] == candidate
        )
        rows = measurements_by_experiment[experiment["id"]]
        resource_summary[candidate] = {}
        for metric in ("cpu_seconds", "peak_rss_bytes"):
            values = [row["value"] for row in rows if row["metric"] == metric]
            resource_summary[candidate][metric] = {
                "sample_count": len(values),
                "median": statistics.median(values),
                "minimum": min(values),
                "maximum": max(values),
                "measurement_scope": next(
                    row["measurement_scope"] for row in rows if row["metric"] == metric
                ),
                "unit": next(row["unit"] for row in rows if row["metric"] == metric),
            }

    builds = []
    for experiment in experiments:
        metadata = experiment["attempt_metadata"]
        provenance = metadata.get("build_provenance")
        if provenance:
            builds.append(
                {
                    "experiment_id": experiment["id"],
                    "candidate": candidate_by_id[experiment["candidate_id"]],
                    "split": experiment["split"],
                    "build_seconds": metadata["build_seconds"],
                    "charged_seconds": metadata["charged_seconds"],
                    "provenance": provenance,
                }
            )
    assert len(builds) == 2
    assert all(
        item["provenance"]["compiler_sha256"] == mcp_run["compiler_sha256"]
        for item in builds
    )
    assert all(
        math.isclose(item["build_seconds"], item["provenance"]["build_seconds"])
        and item["charged_seconds"] >= item["build_seconds"]
        for item in builds
    )

    return {
        "session_id": persisted["session"]["id"],
        "workload_id": "m13-int64-sorting-v1",
        "manifest_sha256": mcp_run["manifest_sha256"],
        "commit": mcp_run["commit"],
        "verification": {
            "experiments": len(experiments),
            "measurements": len(raw["measurements"]),
            "aggregate_median_checks": aggregate_checks,
            "throughput_reproductions": throughput_checks,
            "fresh_readback_experiment_ids_match": experiment_ids == readback_ids,
            "mcp_readback_ids_match": mcp_run["readback_id_match"],
            "mcp_response_experiment_ids_match": response_experiment_ids
            == experiment_ids,
            "candidate_ids_match": set(mcp_run["candidate_ids"].values())
            == set(candidate_by_id),
            "manifest_unchanged": mcp_run["config_sha256_unchanged"],
            "raw_pareto_matches_persisted": frontier == persisted_frontier,
            "incorrect_control_excluded": correctness["incorrect-reverse"] == "failed",
        },
        "optimization_coverage": coverage,
        "correctness": correctness,
        "pareto": {
            "objectives": objective_metrics,
            "frontier": frontier,
            "selected_candidate": None,
            "point_estimates": opt_results,
        },
        "reductions": reductions,
        "sampled_resources": resource_summary,
        "native_builds": builds,
        "holdout_limitation": "8 cases per valid candidate; covers all three sizes and four families but no int64-boundaries case.",
        "relative_ci_method": "Paired case-level ratio bootstrap, 10,000 resamples, five input cases per size, seed 20261213 for this independent reproduction. These are exploratory case-family intervals, not broad workload-population intervals; the source analysis did not record its RNG seed.",
        "abi_latency_boundary": "C function latency times the complete marginal_run ABI call, including candidate JSON parsing, qsort, and output serialization; not isolated qsort time.",
    }


def main() -> None:
    report = audit()
    out = EVIDENCE / "reproduced-analysis.json"
    out.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(report["verification"], indent=2, sort_keys=True))
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
