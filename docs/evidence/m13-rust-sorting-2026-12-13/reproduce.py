"""Independent, raw-measurement reanalysis for the retained Rust sorting study."""

from __future__ import annotations

import hashlib
import json
import random
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from marginal.statistics.confidence import bootstrap_interval

ROOT = Path(__file__).resolve().parent
DB = json.loads((ROOT / "raw-database.json").read_text(encoding="utf-8"))
RUN = json.loads((ROOT / "mcp-run.json").read_text(encoding="utf-8"))
SESSION_ID = "5f8d33a1-e561-4931-b02b-352fb3020fab"
CANDIDATES = {c["id"]: c["implementation_ref"] for c in DB["candidates"]}
EXPERIMENTS = {e["id"]: e for e in DB["experiments"]}
RESULTS = {r["experiment_id"]: r for r in DB["results"]}
BY_METRIC: dict[tuple[str, str], dict[str, float]] = defaultdict(dict)
for m in DB["measurements"]:
    BY_METRIC[(m["experiment_id"], m["metric"])][m["pair_id"]] = float(m["value"])
METRICS = ("function_latency_ms", "process_latency_ms", "cpu_seconds", "peak_rss_bytes")


def median_metrics(experiment_id: str) -> dict[str, float]:
    return {
        metric: statistics.median(BY_METRIC[(experiment_id, metric)].values())
        for metric in METRICS
    }


def pareto(vectors: dict[str, dict[str, float]]) -> list[str]:
    out = []
    for name, vector in vectors.items():
        dominated = any(
            other != name
            and all(vectors[other][metric] <= vector[metric] for metric in METRICS)
            and any(vectors[other][metric] < vector[metric] for metric in METRICS)
            for other in vectors
        )
        if not dominated:
            out.append(name)
    return sorted(out)


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def paired_ci(
    base_id: str, candidate_id: str, metric: str, seed: int
) -> dict[str, object]:
    base = BY_METRIC[(base_id, metric)]
    candidate = BY_METRIC[(candidate_id, metric)]
    pairs = sorted(set(base) & set(candidate))
    effects = [(1.0 - candidate[p] / base[p]) * 100.0 for p in pairs]
    rng = random.Random(seed)
    boot = [
        statistics.median(effects[rng.randrange(len(effects))] for _ in effects)
        for _ in range(20000)
    ]
    return {
        "independent_input_case_blocks": len(pairs),
        "median_paired_reduction_percent": statistics.median(effects),
        "percentile_95_ci_percent": [percentile(boot, 0.025), percentile(boot, 0.975)],
        "ratio_of_overall_medians_reduction_percent": 100
        * (
            1 - statistics.median(candidate.values()) / statistics.median(base.values())
        ),
        "estimator_upper_bound_percent": 100.0,
        "independent_unit": "one pinned pair_id/input case; repeated block uses the same case IDs and is analyzed separately",
    }


def experiment_group(split: str, seed: int) -> dict[str, str]:
    return {
        CANDIDATES[e["candidate_id"]]: e["id"]
        for e in DB["experiments"]
        if e["phase"] == "benchmark"
        and e["split"] == split
        and e["seed"] == seed
        and e["candidate_id"] in CANDIDATES
        and BY_METRIC[(e["id"], "function_latency_ms")]
    }


out: dict[str, object] = {
    "session_id": DB["sessions"][0]["id"],
    "candidate_ids": {CANDIDATES[k]: k for k in CANDIDATES},
    "experiment_count": len(DB["experiments"]),
    "raw_measurement_count": len(DB["measurements"]),
    "measurement_metric_counts": dict(Counter(m["metric"] for m in DB["measurements"])),
    "correctness": {
        CANDIDATES[k]: Counter(
            RESULTS[e["id"]]["correctness"]
            for e in DB["experiments"]
            if e["candidate_id"] == k
        )
        for k in CANDIDATES
    },
}

# Case coverage: parse case family and N from the durable pair IDs.
coverage = {}
for e in DB["experiments"]:
    if e["phase"] not in {"benchmark", "validation"}:
        continue
    cases = sorted(
        {m["pair_id"] for m in DB["measurements"] if m["experiment_id"] == e["id"]}
    )
    if not cases:
        # Incorrect-control failures intentionally have no metric rows; evaluator cases remain in MCP calls.
        continue
    sizes = Counter(int(re.search(r"-n(\d+)$", case).group(1)) for case in cases)
    fams = Counter(
        re.sub(r"-(?:n\d+)$", "", case).split("-", 1)[-1].removeprefix("independent-")
        for case in cases
    )
    coverage[e["id"]] = {
        "candidate": CANDIDATES[e["candidate_id"]],
        "phase": e["phase"],
        "split": e["split"],
        "seed": e["seed"],
        "pair_ids": cases,
        "case_count": len(cases),
        "sizes": dict(sizes),
        "families": dict(fams),
        "signed_int64_boundary_cases": sum("int64-boundaries" in c for c in cases),
    }
out["case_coverage"] = coverage

# Per-experiment raw medians, build costs, CPU and RSS observations.
summary = {}
for e in DB["experiments"]:
    rid = e["id"]
    if rid not in RESULTS:
        continue
    md = e["attempt_metadata"]
    summary[rid] = {
        "candidate": CANDIDATES[e["candidate_id"]],
        "phase": e["phase"],
        "split": e["split"],
        "seed": e["seed"],
        "correctness": RESULTS[rid]["correctness"],
        "attempts": md["sample_attempts"],
        "failed_attempts": md["failed_attempts"],
        "build_seconds": md["build_seconds"],
        "charged_seconds": md["charged_seconds"],
        "medians": median_metrics(rid)
        if BY_METRIC[(rid, "function_latency_ms")]
        else {},
        "cpu_observations_seconds": {
            "min": min(BY_METRIC[(rid, "cpu_seconds")].values())
            if BY_METRIC[(rid, "cpu_seconds")]
            else None,
            "max": max(BY_METRIC[(rid, "cpu_seconds")].values())
            if BY_METRIC[(rid, "cpu_seconds")]
            else None,
        },
        "rss_observations_bytes": {
            "min": min(BY_METRIC[(rid, "peak_rss_bytes")].values())
            if BY_METRIC[(rid, "peak_rss_bytes")]
            else None,
            "max": max(BY_METRIC[(rid, "peak_rss_bytes")].values())
            if BY_METRIC[(rid, "peak_rss_bytes")]
            else None,
        },
        "build_provenance": md["build_provenance"],
    }
out["experiments"] = summary

# Per-sample derived-throughput audit, pairing by experiment and case.
throughput_errors = {"function": [], "process": []}
for e in DB["experiments"]:
    eid = e["id"]
    if not BY_METRIC[(eid, "function_latency_ms")]:
        continue
    for pair, latency in BY_METRIC[(eid, "function_latency_ms")].items():
        n = int(re.search(r"-n(\d+)$", pair).group(1))
        expected = n / (latency / 1000)
        observed = BY_METRIC[(eid, "function_throughput_per_second")][pair]
        throughput_errors["function"].append(
            abs(expected - observed) / max(abs(expected), 1)
        )
    for pair, latency in BY_METRIC[(eid, "process_latency_ms")].items():
        n = int(re.search(r"-n(\d+)$", pair).group(1))
        expected = n / (latency / 1000)
        observed = BY_METRIC[(eid, "process_throughput_per_second")][pair]
        throughput_errors["process"].append(
            abs(expected - observed) / max(abs(expected), 1)
        )
out["throughput_reproduction"] = {
    key: {
        "samples": len(errs),
        "max_relative_error": max(errs, default=0),
        "formula": "n / (latency_ms / 1000)",
    }
    for key, errs in throughput_errors.items()
}

aggregate_differences = []
for result in DB["results"]:
    eid = result["experiment_id"]
    for aggregate in result["metrics"]:
        raw_rows = [
            m
            for m in DB["measurements"]
            if m["experiment_id"] == eid and m["metric"] == aggregate["metric"]
        ]
        raw_values = [float(m["value"]) for m in raw_rows]
        raw_estimate = statistics.median(raw_values) if raw_values else None
        interval = (
            bootstrap_interval(
                raw_values,
                statistic=lambda values: float(np.median(values)),
                confidence_level=0.95,
                resamples=2_000,
                seed=0,
                block_ids=[m["pair_id"] for m in raw_rows],
            )
            if len(raw_values) >= 2
            else None
        )
        aggregate_differences.append(
            {
                "experiment_id": eid,
                "metric": aggregate["metric"],
                "stored_estimate": aggregate["estimate"],
                "raw_median": raw_estimate,
                "absolute_difference": abs(aggregate["estimate"] - raw_estimate)
                if raw_estimate is not None
                else None,
                "sample_count_matches": aggregate["sample_count"] == len(raw_values),
                "lower_bound_difference": abs(aggregate["lower_bound"] - interval.lower)
                if interval is not None and aggregate["lower_bound"] is not None
                else None,
                "upper_bound_difference": abs(aggregate["upper_bound"] - interval.upper)
                if interval is not None and aggregate["upper_bound"] is not None
                else None,
            }
        )
out["stored_aggregate_audit"] = {
    "aggregate_count": len(aggregate_differences),
    "independent_checks_against_raw_medians": aggregate_differences,
    "all_estimates_match": all(
        item["absolute_difference"] == 0 for item in aggregate_differences
    ),
    "all_sample_counts_match": all(
        item["sample_count_matches"] for item in aggregate_differences
    ),
    "all_bootstrap_bounds_match": all(
        item["lower_bound_difference"] == 0 and item["upper_bound_difference"] == 0
        for item in aggregate_differences
    ),
}

blocks = {}
for seed in (20261213, 20261214):
    ids = experiment_group("optimization", seed)
    vectors = {name: median_metrics(eid) for name, eid in ids.items()}
    baseline = ids["python-sort"]
    comparisons = {}
    for name in sorted(set(ids) - {"python-sort"}):
        comparisons[name] = {
            metric: paired_ci(
                baseline, ids[name], metric, seed ^ sum(map(ord, name + metric))
            )
            for metric in ("function_latency_ms", "process_latency_ms")
        }
    blocks[str(seed)] = {
        "experiment_ids_by_candidate": ids,
        "median_objective_vectors": vectors,
        "four_objective_frontier": pareto(vectors),
        "paired_relative_latency_effects": comparisons,
    }
out["optimization_blocks"] = blocks

holdout_ids = {
    CANDIDATES[e["candidate_id"]]: e["id"]
    for e in DB["experiments"]
    if e["phase"] == "validation" and BY_METRIC[(e["id"], "function_latency_ms")]
}
holdout_pairs = {}
for name in sorted(set(holdout_ids) - {"python-sort"}):
    holdout_pairs[name] = {
        metric: paired_ci(
            holdout_ids["python-sort"],
            holdout_ids[name],
            metric,
            20261215 ^ sum(map(ord, name + metric)),
        )
        for metric in ("function_latency_ms", "process_latency_ms")
    }
out["holdout_paired_relative_latency_effects"] = holdout_pairs

# Explicit shared optimizer evidence selection and excluded groups.
recommendation = DB["recommendations"][0]
out["persisted_recommendation"] = recommendation
out["warning_audit"] = {
    "warning": recommendation["warnings"],
    "selected_group_ids": recommendation["evidence_experiment_ids"],
    "selected_group": "optimization split, seed 20261213, Linux environment fingerprint; includes five correct implementations plus the failed control",
    "six_excluded": [
        e["id"]
        for e in DB["experiments"]
        if e["phase"] == "benchmark" and e["seed"] == 20261214
    ],
    "holdout_excluded_from_optimizer": "validation-phase experiments are not eligible optimizer evidence",
    "tie_behavior": "the optimizer selects one largest compatible group; it does not pool the two equal-size block groups",
}

# Provenance consistency and exact artifacts.
provenance = []
for e in DB["experiments"]:
    p = e["attempt_metadata"].get("build_provenance")
    if p:
        provenance.append(
            {
                "experiment_id": e["id"],
                "candidate": CANDIDATES[e["candidate_id"]],
                "phase": e["phase"],
                "seed": e["seed"],
                **p,
            }
        )
out["build_provenance_records"] = provenance
project_root = ROOT.parents[2]
source_paths = {
    "C": project_root / "benchmarks/algorithms/m13_sorting/sort.c",
    "Rust": project_root / "benchmarks/algorithms/m13_sorting/rust_sort.rs",
}
rust_builds = [item for item in provenance if item["candidate"].startswith("rust-")]
c_builds = [item for item in provenance if item["candidate"] == "c-qsort"]
build_cost_records = []
for experiment in DB["experiments"]:
    metadata = experiment["attempt_metadata"]
    build = metadata.get("build_provenance")
    if build is None:
        continue
    build_cost_records.append(
        {
            "experiment_id": experiment["id"],
            "candidate": CANDIDATES[experiment["candidate_id"]],
            "build_seconds_match_provenance": metadata["build_seconds"]
            == build.get("build_seconds"),
            "charged_seconds_include_build": metadata["charged_seconds"]
            >= metadata["build_seconds"],
            "build_seconds": metadata["build_seconds"],
            "charged_seconds": metadata["charged_seconds"],
        }
    )
out["build_accounting_audit"] = {
    "build_records": len(provenance),
    "rust_build_records": len(rust_builds),
    "c_build_records": len(c_builds),
    "rust_compiler_pins_match_owner_preflight": all(
        item["compiler_path"]
        == "/home/isobu/.rustup/toolchains/stable-x86_64-unknown-linux-gnu/bin/rustc"
        and item["compiler_version"] == "rustc 1.100.1 (20ddd0171 2026-11-25)"
        and item["compiler_sha256"]
        == "4b5fa0c9e8728ad557ac46724cfeee63b8e5849dd3c3e93f9f21ff32967730df"
        and item["target_triple"] == "x86_64-unknown-linux-gnu"
        for item in rust_builds
    ),
    "rust_source_hashes_match_checkout": all(
        item["source_sha256"]
        == hashlib.sha256(source_paths["Rust"].read_bytes()).hexdigest()
        for item in rust_builds
    ),
    "c_source_hashes_match_checkout": all(
        item["source_sha256"]
        == hashlib.sha256(source_paths["C"].read_bytes()).hexdigest()
        for item in c_builds
    ),
    "all_build_costs_separate_and_charged": all(
        item["build_seconds_match_provenance"] and item["charged_seconds_include_build"]
        for item in build_cost_records
    ),
    "per_experiment_build_costs": build_cost_records,
    "artifact_sha256_values_present": all(
        isinstance(item.get("artifact_sha256"), str)
        and len(item["artifact_sha256"]) == 64
        for item in provenance
    ),
    "toolchain_records_in_actual_mcp_preflight": RUN["preflight"]["toolchains"],
    "artifact_files_rehashed_after_worker_cleanup": False,
    "artifact_integrity_scope": "Persisted artifact SHA-256 values are retained; temporary binaries were removed after each experiment, so post-run rehash is unavailable.",
}
out["mcp_readback"] = {
    "runner_claimed_readback_ids_match": RUN.get("readback_experiment_ids_match"),
    "runner_get_session_calls": sum(c["tool"] == "get_session" for c in RUN["calls"]),
    "server_processes_in_runner": 1,
    "fresh_server_reconnection_verified": False,
    "persisted_recommendation_validation_status": recommendation.get(
        "validation_status"
    ),
    "holdout_experiments_passed": sum(
        e["phase"] == "validation" and RESULTS[e["id"]]["correctness"] == "passed"
        for e in DB["experiments"]
    ),
    "holdout_experiments_total": sum(
        e["phase"] == "validation" for e in DB["experiments"]
    ),
    "conclusion": "Holdouts passed, but the stored recommendation remains pending because no candidate was uniquely selected; validation only promotes the uniquely selected candidate. The runner's readback used the same MCP process, not a fresh server process.",
}

(ROOT / "independent-analysis.json").write_text(
    json.dumps(out, indent=2, sort_keys=True) + "\n", encoding="utf-8"
)
print(
    json.dumps(
        {
            "session": out["session_id"],
            "experiments": out["experiment_count"],
            "measurements": out["raw_measurement_count"],
            "block_frontiers": {
                k: v["four_objective_frontier"] for k, v in blocks.items()
            },
            "recommendation": recommendation["frontier"],
            "throughput_max_relative_error": out["throughput_reproduction"],
            "output": str(ROOT / "independent-analysis.json"),
        },
        indent=2,
    )
)
