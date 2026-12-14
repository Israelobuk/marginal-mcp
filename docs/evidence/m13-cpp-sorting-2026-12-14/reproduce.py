#!/usr/bin/env python3
"""Independently audit the retained M13 C++ study export without MCP calls.

Run from any directory with the project environment:
    python docs/evidence/m13-cpp-sorting-2026-12-14/reproduce.py

The script reads only the copied original exports and approved local workload
data. It writes audit.json and audit.md beside this script; source exports are
never modified.
"""

from __future__ import annotations

import hashlib
import json
import math
import statistics
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ORIGINAL = HERE / "original"
EXPECTED_OBJECTIVES = [
    {"direction": "minimize", "metric": "function_latency_ms", "unit": "ms"},
    {"direction": "minimize", "metric": "process_latency_ms", "unit": "ms"},
    {"direction": "minimize", "metric": "cpu_seconds", "unit": "s"},
    {"direction": "minimize", "metric": "peak_rss_bytes", "unit": "bytes"},
]
METRIC_DIRECTIONS = {
    "function_latency_ms": "lower",
    "process_latency_ms": "lower",
    "function_throughput_per_second": "higher",
    "process_throughput_per_second": "higher",
    "cpu_seconds": "lower",
    "peak_rss_bytes": "lower",
}
METRICS = tuple(METRIC_DIRECTIONS)
BASELINE = "python-sort"
VALID = (
    "python-sort",
    "numpy-sort",
    "c-qsort",
    "cpp-qsort",
    "rust-sort-stable",
    "rust-sort-unstable",
)
SEEDS = (20261213, 20261214)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def close(a: float, b: float, *, rel: float = 1e-12, abs_: float = 1e-12) -> bool:
    return math.isclose(a, b, rel_tol=rel, abs_tol=abs_)


def median(v: list[float]) -> float:
    return float(statistics.median(v))


def pareto_frontier(vectors: dict[str, dict[str, float]]) -> list[str]:
    objectives = [
        "function_latency_ms",
        "process_latency_ms",
        "cpu_seconds",
        "peak_rss_bytes",
    ]
    result: list[str] = []
    for candidate, point in vectors.items():
        dominated = False
        for other, candidate_point in vectors.items():
            if other == candidate:
                continue
            if all(candidate_point[m] <= point[m] for m in objectives) and any(
                candidate_point[m] < point[m] for m in objectives
            ):
                dominated = True
                break
        if not dominated:
            result.append(candidate)
    return sorted(result)


def ratio_bootstrap(
    candidate: dict[str, float],
    baseline: dict[str, float],
    *,
    direction: str,
    seed: int,
    fingerprint_by_pair: dict[str, str],
    resamples: int = 10_000,
) -> tuple[float, float, float, int]:
    pair_ids = sorted(candidate.keys() & baseline.keys())
    if len(pair_ids) < 2:
        raise AssertionError("paired intervals require at least two input cases")
    by_fingerprint: dict[str, tuple[list[float], list[float]]] = {}
    for pair_id in pair_ids:
        fingerprint = fingerprint_by_pair[pair_id]
        candidate_values, baseline_values = by_fingerprint.setdefault(
            fingerprint, ([], [])
        )
        candidate_values.append(candidate[pair_id])
        baseline_values.append(baseline[pair_id])
    fingerprints = sorted(by_fingerprint)
    # Duplicate case IDs with identical pinned input are repeated observations
    # of one independent input block. Collapse them before resampling.
    c = np.asarray(
        [statistics.mean(by_fingerprint[fp][0]) for fp in fingerprints],
        dtype=np.float64,
    )
    b = np.asarray(
        [statistics.mean(by_fingerprint[fp][1]) for fp in fingerprints],
        dtype=np.float64,
    )
    if not np.isfinite(c).all() or not np.isfinite(b).all() or np.any(b <= 0):
        raise AssertionError(
            "paired observations must be finite with positive baseline"
        )
    sign = 1.0 if direction == "lower" else -1.0

    def improvement(indices: np.ndarray) -> np.ndarray:
        ratio = 1.0 - c[indices].mean(axis=1) / b[indices].mean(axis=1)
        return sign * 100.0 * ratio

    estimate = float(sign * 100.0 * (1.0 - c.mean() / b.mean()))
    rng = np.random.default_rng(seed)
    # The paired input case is the independent resampling unit. Both sides use
    # the same case indices in every resample.
    indices = rng.integers(0, len(fingerprints), size=(resamples, len(fingerprints)))
    values = improvement(indices)
    low, high = np.quantile(values, [0.025, 0.975], method="linear")
    return estimate, float(low), float(high), len(fingerprints)


def fmt(value: float, metric: str) -> str:
    if metric.endswith("throughput_per_second"):
        return f"{value:,.0f}"
    if metric == "peak_rss_bytes":
        return f"{value / (1024 * 1024):.2f} MiB"
    if metric == "cpu_seconds":
        return f"{value:.3f}"
    return f"{value:.6f}"


def main() -> None:
    preflight = read_json(ORIGINAL / "preflight.json")
    study = read_json(ORIGINAL / "study.json")
    raw = read_json(ORIGINAL / "raw-database.json")

    file_hashes = {
        name: {
            "sha256": digest(ORIGINAL / name),
            "bytes": (ORIGINAL / name).stat().st_size,
        }
        for name in ("preflight.json", "study.json", "raw-database.json")
    }
    session_id = study["session_id"]
    assert study["workflow_complete"] is True
    assert study["candidate_execution_started"] is True
    assert study["manifest_sha256"] == preflight["manifest_sha256"]
    assert study["session_objectives"]["verified"] is True
    assert study["session_objectives"]["objectives"] == EXPECTED_OBJECTIVES
    assert len(raw["sessions"]) == 1 and raw["sessions"][0]["id"] == session_id
    assert raw["sessions"][0]["objectives"] == EXPECTED_OBJECTIVES
    assert len(raw["candidates"]) == 7
    assert len(raw["experiments"]) == 20
    assert len(raw["results"]) == 20
    assert len(raw["measurements"]) == 3_240
    assert len(raw["aggregates"]) == 108
    assert len(raw["recommendations"]) == 1

    id_by_name = study["candidate_ids"]
    name_by_id = {value: key for key, value in id_by_name.items()}
    experiments = {item["id"]: item for item in raw["experiments"]}
    results = {item["experiment_id"]: item for item in raw["results"]}
    assert len(experiments) == len(raw["experiments"])
    assert set(study["same_server_experiment_ids"]) == set(experiments)
    assert study["same_server_readback_ids_match"] is True
    fresh = study["fresh_server_readback"]
    assert set(fresh["experiment_ids"]) == set(experiments)
    assert fresh["experiment_ids_match"] is True
    assert fresh["recommendation_match"] is True
    assert fresh["recommendation"] == raw["recommendations"][0]

    # Match the runner's candidate/seed/split mapping against raw records.
    measurement_values: dict[str, dict[str, dict[str, dict[str, float]]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(dict))
    )
    for row in raw["measurements"]:
        exp_id = row["experiment_id"]
        pair_id = row["pair_id"]
        metric = row["metric"]
        by_pair = measurement_values[exp_id][metric]
        if pair_id in by_pair:
            raise AssertionError(
                f"duplicate metric/pair measurement: {exp_id}/{metric}/{pair_id}"
            )
        by_pair[pair_id] = float(row["value"])
        expected_scope = {
            "function_latency_ms": "worker",
            "function_throughput_per_second": "worker",
            "process_latency_ms": "process",
            "process_throughput_per_second": "process",
            "cpu_seconds": "worker_process_tree",
            "peak_rss_bytes": "worker_process_tree",
        }[metric]
        assert row["measurement_scope"] == expected_scope

    successes: dict[str, dict[str, Any]] = {}
    failures: list[str] = []
    metric_median_mismatches: list[dict[str, Any]] = []
    metric_coverage: dict[str, dict[str, int]] = {}
    provenance: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for exp_id, experiment in experiments.items():
        candidate = name_by_id[experiment["candidate_id"]]
        group = (
            "holdout"
            if experiment["phase"] == "validation"
            else str(experiment["seed"])
        )
        key = f"{group}/{candidate}"
        result = results[exp_id]
        measurements = measurement_values.get(exp_id, {})
        if result["correctness"] == "failed":
            failures.append(exp_id)
            assert candidate == "incorrect-reverse"
            assert not measurements and result["metrics"] == []
            continue
        assert result["correctness"] == "passed"
        assert set(measurements) == set(METRICS)
        assert all(len(values) == 30 for values in measurements.values())
        pair_sets = {tuple(sorted(values)) for values in measurements.values()}
        assert len(pair_sets) == 1
        pair_ids = next(iter(pair_sets))
        assert len(pair_ids) == 30
        successes[key] = {
            "experiment_id": exp_id,
            "candidate": candidate,
            "group": group,
            "correctness": result["correctness"],
            "pairs": pair_ids,
            "metrics": {
                metric: dict(values) for metric, values in measurements.items()
            },
            "aggregates": {item["metric"]: item for item in result["metrics"]},
            "build_seconds": experiment["attempt_metadata"].get("build_seconds"),
            "charged_seconds": experiment["attempt_metadata"].get("charged_seconds"),
            "provenance": experiment["attempt_metadata"].get("build_provenance"),
        }
        for aggregate in result["metrics"]:
            actual = median(list(measurements[aggregate["metric"]].values()))
            if not close(actual, float(aggregate["estimate"])):
                metric_median_mismatches.append(
                    {
                        "experiment_id": exp_id,
                        "metric": aggregate["metric"],
                        "raw_median": actual,
                        "persisted_estimate": aggregate["estimate"],
                    }
                )
        for metric in METRICS:
            metric_coverage.setdefault(group, {})[metric] = len(measurements[metric])
        prov = experiment["attempt_metadata"].get("build_provenance")
        if prov:
            provenance[candidate].append(
                {
                    "group": group,
                    "experiment_id": exp_id,
                    "build_seconds": experiment["attempt_metadata"]["build_seconds"],
                    "charged_seconds": experiment["attempt_metadata"][
                        "charged_seconds"
                    ],
                    "source_sha256": prov["source_sha256"],
                    "compiler_sha256": prov["compiler_sha256"],
                    "configuration_sha256": prov["configuration_sha256"],
                    "dependency_sha256": prov["dependency_sha256"],
                    "artifact_sha256": prov["artifact_sha256"],
                    "compiler_path": prov.get("compiler_path"),
                    "compiler_version": prov["compiler_version"],
                    "target_triple": prov.get("target_triple"),
                    "target_architecture": prov["target_architecture"],
                    "operating_system": prov["operating_system"],
                    "flags": prov["flags"],
                    "build_config": prov,
                }
            )
    assert len(successes) == 18
    assert len(failures) == 2
    assert not metric_median_mismatches, metric_median_mismatches[:5]

    # The study's runner-level responses and raw persisted results agree on IDs,
    # correctness, and every reported aggregate estimate.
    summary_results: dict[str, Any] = {}
    for seed, records in study["optimization_results"].items():
        assert set(records) == set(id_by_name)
        for candidate, response in records.items():
            exp_id = response.get("experiment_id")
            assert exp_id in experiments
            assert experiments[exp_id]["seed"] == int(seed)
            assert experiments[exp_id]["split"] == "optimization"
            assert experiments[exp_id]["candidate_id"] == id_by_name[candidate]
            assert response["correctness"] == results[exp_id]["correctness"]
            assert [m["estimate"] for m in response.get("metrics", [])] == [
                m["estimate"] for m in results[exp_id]["metrics"]
            ]
            summary_results[exp_id] = response
    assert set(study["holdout_results"]) == set(VALID) - {BASELINE} | {BASELINE}
    for candidate, response in study["holdout_results"].items():
        exp_id = response["experiment_id"]
        assert exp_id in experiments
        assert experiments[exp_id]["phase"] == "validation"
        assert experiments[exp_id]["candidate_id"] == id_by_name[candidate]
        assert response["correctness"] == "passed"
        assert response["validation_status"] == "confirmed"
        assert response["correctness"] == results[exp_id]["correctness"]
        summary_results[exp_id] = response

    order_by_seed = {
        str(seed): [
            name_by_id[experiment["candidate_id"]]
            for experiment in sorted(
                (
                    item
                    for item in experiments.values()
                    if item["split"] == "optimization" and item["seed"] == seed
                ),
                key=lambda item: item["started_at"],
            )
        ]
        for seed in SEEDS
    }
    assert order_by_seed["20261214"] == list(reversed(order_by_seed["20261213"]))

    # Independently verify exact per-case throughput from workload work units.
    manifest = read_json(
        ROOT / "benchmarks/algorithms/m13_sorting/manifest-cpp-draft.json"
    )
    data_dir = ROOT / "benchmarks/algorithms/m13_sorting"
    work_units: dict[str, int] = {}
    for split_file in manifest["splits"].values():
        for case in read_json(data_dir / split_file):
            work_units[case["id"]] = int(case["work_units"])

    expected_source = study["manifest_preflight"]["source_sha256"]
    # Rehash source bytes from Git objects to avoid checkout EOL conversion.
    for candidate, expected_sha in expected_source.items():
        execution = manifest.get("execution", {}).get(candidate)
        if execution is None:
            continue
        source_path = f"benchmarks/algorithms/m13_sorting/{execution['source']}"
        git_bytes = subprocess.run(
            ["git", "show", f"HEAD:{source_path}"],
            cwd=ROOT,
            check=True,
            capture_output=True,
        ).stdout
        assert hashlib.sha256(git_bytes).hexdigest() == expected_sha

    compiler_preflight = study["local_compiler_preflight"]
    config_fields = (
        "compiler",
        "compiler_path",
        "compiler_version",
        "compiler_sha256",
        "target_triple",
        "flags",
        "crate_type",
        "source",
        "source_sha256",
        "dependency_sha256",
        "dependency_files",
        "target_architecture",
        "operating_system",
    )
    for candidate, builds in provenance.items():
        execution = manifest["execution"][candidate]
        language_key = (
            "cpp"
            if candidate == "cpp-qsort"
            else "rust"
            if candidate.startswith("rust-")
            else "c"
        )
        pin = compiler_preflight[language_key]
        for build in builds:
            provenance_record = build["build_config"]
            assert provenance_record["compiler_version"] == pin["version"]
            assert provenance_record["compiler_sha256"] == pin["sha256"]
            assert (
                provenance_record["target_architecture"]
                == execution["target_architecture"]
            )
            assert (
                provenance_record["operating_system"] == execution["operating_system"]
            )
            assert provenance_record["flags"] == execution["flags"]
            assert provenance_record["source"] == execution["source"]
            if language_key != "c":
                assert provenance_record["target_triple"] == pin["target"]
                assert provenance_record["compiler_path"] == pin["path"]
            included_config_fields = (
                config_fields
                if language_key != "c"
                else tuple(
                    key
                    for key in config_fields
                    if key not in ("compiler_path", "target_triple")
                )
            )
            config = {
                key: provenance_record[key]
                for key in included_config_fields
                if key in provenance_record
            }
            config_digest = hashlib.sha256(
                json.dumps(config, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            assert config_digest == provenance_record["configuration_sha256"]

    throughput_checks = 0
    throughput_errors: list[dict[str, Any]] = []
    for exp_id, measured in measurement_values.items():
        if "function_throughput_per_second" not in measured:
            continue
        for pair_id in measured["function_throughput_per_second"]:
            units = work_units[pair_id]
            function_ms = measured["function_latency_ms"][pair_id]
            process_ms = measured["process_latency_ms"][pair_id]
            expected_function = units / (function_ms / 1000.0)
            expected_process = units / (process_ms / 1000.0)
            for metric, expected in (
                ("function_throughput_per_second", expected_function),
                ("process_throughput_per_second", expected_process),
            ):
                reported_value = measured[metric][pair_id]
                throughput_checks += 1
                if not close(reported_value, expected, rel=3e-12, abs_=1e-9):
                    throughput_errors.append(
                        {
                            "experiment_id": exp_id,
                            "pair_id": pair_id,
                            "metric": metric,
                            "reported": reported_value,
                            "derived": expected,
                        }
                    )
    assert not throughput_errors, throughput_errors[:5]

    # Workload case fingerprints, not only case names, determine overlap.
    coverage = preflight["manifest_preflight"]["case_coverage"]
    fp_by_split: dict[str, dict[str, str]] = {}
    for split, filename in manifest["splits"].items():
        cases = read_json(data_dir / filename)
        fp_by_split[split] = {
            case["id"]: json.dumps(case["input"], separators=(",", ":"))
            for case in cases
        }
        assert len(fp_by_split[split]) == coverage[split]["case_count"]
        # The preflight fingerprint inventory is de-duplicated, so case IDs
        # and fingerprints intentionally have different lengths when inputs
        # repeat within a split.
        assert set(fp_by_split[split].values()) == set(
            coverage[split]["input_case_fingerprints"]
        )
    optimization_fps = set(fp_by_split["optimization"].values())
    overlap_ids = [
        case_id
        for case_id, fingerprint in fp_by_split["holdout"].items()
        if fingerprint in optimization_fps
    ]
    overlap_fps = optimization_fps & set(fp_by_split["holdout"].values())
    assert len(fp_by_split["optimization"]) == 30
    assert len(fp_by_split["holdout"]) == 30
    reported_overlap = set(
        coverage["holdout"]["overlap_with_prior_split_input_fingerprints"]
    )
    assert overlap_fps == reported_overlap
    holdout_pairs = set(successes["holdout/python-sort"]["pairs"])
    assert holdout_pairs == set(fp_by_split["holdout"])
    independent_holdout_pairs = sorted(holdout_pairs - set(overlap_ids))
    fingerprint_by_pair = {
        **fp_by_split["optimization"],
        **fp_by_split["holdout"],
    }
    independent_optimization_fingerprints = len(
        set(fp_by_split["optimization"].values())
    )

    # Exact four-objective point-estimate frontiers, using raw median observations
    # and the persisted objective directions. Keep the two seed cohorts separate.
    frontiers: dict[str, Any] = {}
    for seed in SEEDS:
        group = str(seed)
        vectors: dict[str, dict[str, float]] = {}
        for candidate in VALID:
            record = successes[f"{group}/{candidate}"]
            vectors[candidate] = {
                metric: median(list(record["metrics"][metric].values()))
                for metric in (
                    "function_latency_ms",
                    "process_latency_ms",
                    "cpu_seconds",
                    "peak_rss_bytes",
                )
            }
        frontiers[group] = {
            "frontier": pareto_frontier(vectors),
            "vectors": vectors,
            "excluded": {"incorrect-reverse": "correctness failed"},
        }
        expected = study["independent_block_frontiers"][group]
        assert frontiers[group]["frontier"] == expected["frontier"]
        for candidate, vector in vectors.items():
            for metric, value in vector.items():
                assert close(value, expected["objective_vectors"][candidate][metric])

    # Reconstruct the compatibility-group optimizer choice and expose the runner
    # label mismatch: both optimize calls return seed 20261213 evidence.
    final_rec = raw["recommendations"][0]
    rec_evidence = set(final_rec["evidence_experiment_ids"])
    rec_group = next(
        str(seed)
        for seed in SEEDS
        if rec_evidence
        == {
            record["experiment_id"]
            for candidate in id_by_name
            for record in [study["optimization_results"][str(seed)][candidate]]
        }
    )
    snapshot_groups: dict[str, str | None] = {}
    for trigger_seed, snapshot in study["block_optimizer_snapshots"].items():
        snapshot_evidence = set(snapshot["evidence_experiment_ids"])
        actual_group = next(
            (
                str(seed)
                for seed in SEEDS
                if snapshot_evidence
                == {
                    study["optimization_results"][str(seed)][candidate]["experiment_id"]
                    for candidate in id_by_name
                }
            ),
            None,
        )
        snapshot_groups[trigger_seed] = actual_group
    assert snapshot_groups["20261213"] == "20261213"
    assert snapshot_groups["20261214"] == "20261213"
    assert rec_group == "20261213"
    assert final_rec["selected_candidate_id"] is None
    assert final_rec["validation_status"] == "pending"
    assert set(final_rec["frontier"]) == {
        id_by_name[candidate] for candidate in frontiers[rec_group]["frontier"]
    }
    assert all(
        study["holdout_results"][candidate]["validation_status"] == "confirmed"
        for candidate in frontiers[rec_group]["frontier"]
    )

    # Compare every alternative to Python within each seed and on holdout. The
    # two optimization seeds share pinned cases, so never pool them as 60 inputs.
    paired: list[dict[str, Any]] = []
    scope_data: list[tuple[str, str, dict[str, dict[str, float]], list[str]]] = []
    for seed in SEEDS:
        group = str(seed)
        scope_data.append(
            (
                group,
                group,
                {c: successes[f"{group}/{c}"]["metrics"] for c in VALID},
                sorted(set(successes[f"{group}/{BASELINE}"]["pairs"])),
            )
        )
    scope_data.append(
        (
            "holdout",
            "holdout",
            {c: successes[f"holdout/{c}"]["metrics"] for c in VALID},
            independent_holdout_pairs,
        )
    )
    for display, group, candidates_data, eligible_pairs in scope_data:
        for candidate_index, candidate in enumerate(c for c in VALID if c != BASELINE):
            for metric_index, metric in enumerate(METRICS):
                candidate_values = candidates_data[candidate][metric]
                baseline_values = candidates_data[BASELINE][metric]
                paired.append(
                    {
                        "scope": display,
                        "candidate": candidate,
                        "metric": metric,
                        "direction": METRIC_DIRECTIONS[metric],
                        **dict(
                            zip(
                                (
                                    "estimate_pct",
                                    "lower_95_pct",
                                    "upper_95_pct",
                                    "paired_cases",
                                ),
                                ratio_bootstrap(
                                    {
                                        key: candidate_values[key]
                                        for key in eligible_pairs
                                    },
                                    {
                                        key: baseline_values[key]
                                        for key in eligible_pairs
                                    },
                                    direction=METRIC_DIRECTIONS[metric],
                                    seed=(
                                        int(group.replace("holdout", "0") or "0")
                                        + 17 * candidate_index
                                        + metric_index
                                    ),
                                    fingerprint_by_pair=fingerprint_by_pair,
                                ),
                                strict=True,
                            )
                        ),
                    }
                )

    # Validate native compiler/source/config/dependency identities against the
    # preflight pins; binary digests are recorded per build, not rehashed here.
    expected_source = study["manifest_preflight"]["source_sha256"]
    expected_compilers = {
        "c-qsort": study["local_compiler_preflight"]["c"]["sha256"],
        "cpp-qsort": study["local_compiler_preflight"]["cpp"]["sha256"],
        "rust-sort-stable": study["local_compiler_preflight"]["rust"]["sha256"],
        "rust-sort-unstable": study["local_compiler_preflight"]["rust"]["sha256"],
    }
    provenance_checks: list[dict[str, Any]] = []
    provenance_mismatches: list[dict[str, Any]] = []
    for candidate, builds in provenance.items():
        for build in builds:
            if build["source_sha256"] != expected_source[candidate]:
                provenance_mismatches.append(
                    {"candidate": candidate, "field": "source_sha256"}
                )
            if build["compiler_sha256"] != expected_compilers[candidate]:
                provenance_mismatches.append(
                    {"candidate": candidate, "field": "compiler_sha256"}
                )
            provenance_checks.append(build)
    assert not provenance_mismatches, provenance_mismatches
    assert len(provenance_checks) == 12
    config_hashes: dict[str, set[str]] = defaultdict(set)
    dependency_hashes: dict[str, set[str]] = defaultdict(set)
    artifact_hashes: dict[str, set[str]] = defaultdict(set)
    for candidate, builds in provenance.items():
        for build in builds:
            config_hashes[candidate].add(build["configuration_sha256"])
            dependency_hashes[candidate].add(build["dependency_sha256"])
            artifact_hashes[candidate].add(build["artifact_sha256"])
    assert all(len(v) == 1 for v in config_hashes.values())
    assert all(len(v) == 1 for v in dependency_hashes.values())

    # Max budget is 24 trials / 1800 s; final persisted readback reports 20 / 193.39 s.
    final_budget = study["holdout_results"]["rust-sort-unstable"]["budget"]
    assert final_budget["max_trials"] == 24
    assert final_budget["used_trials"] == 20
    assert final_budget["max_runtime_seconds"] == 1800.0
    assert final_budget["charged_seconds"] < final_budget["max_runtime_seconds"]

    medians: list[dict[str, Any]] = []
    for scope, group, group_data, _ in scope_data:
        for candidate in VALID:
            record = successes[f"{group}/{candidate}"]
            medians.append(
                {
                    "scope": scope,
                    "candidate": candidate,
                    "correctness": "passed",
                    "experiment_id": record["experiment_id"],
                    "metrics": {
                        metric: median(list(group_data[candidate][metric].values()))
                        for metric in METRICS
                    },
                    "build_seconds": record["build_seconds"],
                    "charged_seconds": record["charged_seconds"],
                }
            )

    audit = {
        "source_file_hashes": file_hashes,
        "session_id": session_id,
        "workload_id": study["workload_id"],
        "manifest_sha256": study["manifest_sha256"],
        "raw_counts": {
            key: len(value) for key, value in raw.items() if isinstance(value, list)
        },
        "experiment_ids": sorted(experiments),
        "same_server_readback_matches": study["same_server_readback_ids_match"],
        "fresh_server_readback_matches": fresh["experiment_ids_match"]
        and fresh["recommendation_match"],
        "objective_policy": EXPECTED_OBJECTIVES,
        "optimization_case_count_per_seed": 30,
        "holdout_case_count_per_candidate": 30,
        "optimization_holdout_overlap_case_ids": sorted(overlap_ids),
        "optimization_holdout_overlap_distinct_inputs": len(overlap_fps),
        "independent_optimization_input_count": independent_optimization_fingerprints,
        "independent_holdout_case_count": len(independent_holdout_pairs),
        "optimization_holdout_overlap_int64_boundary_case_ids": sorted(
            case_id for case_id in overlap_ids if "int64-boundaries" in case_id
        ),
        "correctness_failures": sorted(failures),
        "correctness_median_mismatches": metric_median_mismatches,
        "throughput_measurement_checks": throughput_checks,
        "throughput_mismatches": throughput_errors,
        "throughput_formula": "work_units / latency_seconds, paired by input case",
        "independent_frontiers": frontiers,
        "optimizer_compatibility_group": {
            "warning_excluded_experiments": 7,
            "final_recommendation_evidence_seed": rec_group,
            "block_snapshot_evidence_seed_by_trigger": snapshot_groups,
            "reason": "optimizer groups evidence by environment/workload/split/seed and deterministically chooses one largest compatible bucket; equal-sized seeds are not pooled",
        },
        "holdout_results_confirmed": {
            candidate: study["holdout_results"][candidate]["validation_status"]
            for candidate in study["holdout_results"]
        },
        "recommendation": study["final_recommendation"],
        "raw_persisted_recommendation": final_rec,
        "recommendation_validation_explanation": (
            "All six valid implementations have confirmed holdout results. The optimizer selected no unique candidate, and its validation_status is selected-candidate scoped; the runner's final optimize call rebuilt the recommendation with pending status. The five frontier candidates in the chosen seed group nevertheless all passed holdout."
        ),
        "session_budget": final_budget,
        "provenance": dict(provenance),
        "configuration_hashes_by_candidate": {
            k: sorted(v) for k, v in config_hashes.items()
        },
        "dependency_hashes_by_candidate": {
            k: sorted(v) for k, v in dependency_hashes.items()
        },
        "artifact_hashes_by_candidate": {
            k: sorted(v) for k, v in artifact_hashes.items()
        },
        "aggregate_median_verification": "all persisted result medians exactly reproduce from raw per-case values",
        "throughput_verification": "all function/process throughput values independently derive from pinned work units and corresponding raw latency",
        "paired_effects": paired,
        "descriptive_medians": medians,
        "limitations": [
            "The optimization seeds reuse the same pinned input cases and are reported separately.",
            "Holdout has three distinct input fingerprints overlapping optimization; paired holdout intervals use only the 27 disjoint case IDs.",
            "The 30 observations per experiment do not support reliable P95/P99 tail claims.",
            "The bootstrap intervals are exploratory, use case-level resampling, have no multiplicity adjustment, and do not establish language-level causal effects.",
            "CPU and peak RSS are sampled process-tree observations, not enforced caps.",
            "C++ calls C qsort through the native ABI, not std::sort; function latency includes parsing, allocation, sorting, and serialization inside the ABI call.",
            "Build artifact hashes are persisted provenance values, but the actual binary files were not included in the evidence export and therefore cannot be rehashed independently here.",
            "Host execution/compiler fingerprints are audited from owner-host preflight and persisted provenance; this Windows audit environment cannot re-execute or inspect the WSL compiler binaries.",
        ],
    }
    (HERE / "audit.json").write_text(
        json.dumps(audit, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (HERE / "independent-analysis.md").write_text(
        render_markdown(audit), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "audit": str(HERE / "audit.json"),
                "analysis": str(HERE / "independent-analysis.md"),
                "session_id": session_id,
                "experiments": len(experiments),
                "measurements": len(raw["measurements"]),
                "frontiers": {
                    key: value["frontier"] for key, value in frontiers.items()
                },
                "optimization_holdout_overlap": sorted(overlap_ids),
                "recommendation_selected": final_rec["selected_candidate_id"],
                "validation_status": final_rec["validation_status"],
            },
            indent=2,
        )
    )


def render_markdown(audit: dict[str, Any]) -> str:
    lines = [
        "# M13 C++ Sorting: Independent Raw Evidence Audit",
        "",
        f"Session `{audit['session_id']}`; workload `{audit['workload_id']}`; approved manifest SHA-256 `{audit['manifest_sha256']}`.",
        "",
        "## Integrity and persisted coverage",
        "",
        f"The original `preflight.json`, `study.json`, and `raw-database.json` were copied byte-for-byte. SHA-256: `{audit['source_file_hashes']['preflight.json']['sha256']}`, `{audit['source_file_hashes']['study.json']['sha256']}`, and `{audit['source_file_hashes']['raw-database.json']['sha256']}` respectively.",
        "",
        f"Raw export counts: {audit['raw_counts']['sessions']} session, {audit['raw_counts']['candidates']} candidates, {audit['raw_counts']['experiments']} experiments, {audit['raw_counts']['results']} results, {audit['raw_counts']['measurements']} measurements, {audit['raw_counts']['aggregates']} aggregate metrics, and {audit['raw_counts']['recommendations']} recommendation. Same-server and fresh-server readbacks match the 20 experiment IDs and recommendation.",
        "",
        "The four persisted objectives are minimize function latency (ms), process latency (ms), sampled CPU (s), and sampled peak RSS (bytes). Each of the 14 optimization experiments has 30 paired cases in its seed cohort. Each of the six valid candidates has a 30-case holdout with confirmed correctness/validation. The two incorrect-reverse optimization attempts failed exact correctness and retain no metric rows; their 60 failed attempts remain in the experiment records.",
        "",
        f"The two seed cohorts reuse the same optimization cases and are not pooled. Each optimization block has 30 case IDs representing {audit['independent_optimization_input_count']} distinct input fingerprints. Holdout overlaps optimization on {audit['optimization_holdout_overlap_distinct_inputs']} distinct input fingerprints, represented by six repeated case IDs ({', '.join(audit['optimization_holdout_overlap_case_ids'])}); paired holdout intervals therefore use only the {audit['independent_holdout_case_count']} disjoint input fingerprints. All 30 holdout cases remain correctness checks.",
        "",
        "## Descriptive per-case medians",
        "",
        "All values below are medians reproduced from raw measurements. Throughput is items/s; RSS is MiB. Build seconds are reported separately and are included in charged experiment runtime, not function latency.",
        "",
        "| Cohort | Candidate | Correctness | Function ms | Process ms | Function items/s | Process items/s | CPU s | Peak RSS | Build s |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in audit["descriptive_medians"]:
        vals = row["metrics"]
        lines.append(
            f"| {row['scope']} | {row['candidate']} | passed | {fmt(vals['function_latency_ms'], 'function_latency_ms')} | {fmt(vals['process_latency_ms'], 'process_latency_ms')} | {fmt(vals['function_throughput_per_second'], 'function_throughput_per_second')} | {fmt(vals['process_throughput_per_second'], 'process_throughput_per_second')} | {fmt(vals['cpu_seconds'], 'cpu_seconds')} | {fmt(vals['peak_rss_bytes'], 'peak_rss_bytes')} | {row['build_seconds'] if row['build_seconds'] is not None else '—'} |"
        )
    lines.extend(
        [
            "",
            "The C++ candidate calls C `qsort` through the shared native ABI. This verifies C++ adapter execution, not idiomatic `std::sort` performance. Function latency includes JSON parsing, native allocation, sorting, and output serialization inside the ABI call. Compiler/build time is separate from function latency but is charged to experiment runtime.",
            "",
            "## Paired relative effects against Python",
            "",
            "Positive percentages favor the alternative. Lower-is-better metrics use `100 × (1 − candidate / Python)`; throughput uses `100 × (candidate / Python − 1)`. Percentile 95% intervals are an independent reproduction using 10,000 paired input-fingerprint block resamples, with the same blocks for numerator and baseline. Duplicate case IDs with identical input are averaged within one independent block. Seed cohorts are separate; holdout intervals exclude the three overlapping input fingerprints. Intervals are exploratory, unadjusted for multiple comparisons, and do not establish language-level causal effects.",
            "",
            "| Cohort | Candidate | Metric | Relative effect, 95% CI | Independent blocks | Interpretation |",
            "|---|---|---|---:|---:|---|",
        ]
    )
    for row in audit["paired_effects"]:
        estimate = row["estimate_pct"]
        lo, hi = row["lower_95_pct"], row["upper_95_pct"]
        if lo > 0:
            signal = "interval above zero"
        elif hi < 0:
            signal = "interval below zero"
        else:
            signal = "inconclusive"
        lines.append(
            f"| {row['scope']} | {row['candidate']} | {row['metric']} | {estimate:+.2f}% [{lo:+.2f}, {hi:+.2f}] | {row['paired_cases']} | {signal} |"
        )
    lines.extend(
        [
            "",
            "These are measurement-scoped paired estimates on one pinned workload/environment; they are not isolated language/algorithm effects. Thirty observations per experiment are too few for reliable P95/P99 tail claims.",
            "",
            "## Four-objective frontiers and optimizer group behavior",
            "",
            "Frontiers use the actual four minimized objectives and each seed's persisted median estimates, with exact Pareto dominance and ties retained:",
            "",
        ]
    )
    for seed, result in audit["independent_frontiers"].items():
        lines.append(
            f"- Seed `{seed}`: {', '.join(result['frontier'])}; incorrect-reverse excluded for failed correctness."
        )
    optimizer = audit["optimizer_compatibility_group"]
    lines.extend(
        [
            "",
            f"The optimizer compatibility key includes environment, workload, split, and seed. It cannot combine the two seed buckets. The seven-experiment warning is therefore expected compatibility filtering. The final recommendation uses seed `{optimizer['final_recommendation_evidence_seed']}`; this is one evidence group, not a replication or pooled recommendation.",
            f"The study runner's snapshot keyed by trigger seed mapped to evidence seed as follows: `{optimizer['block_snapshot_evidence_seed_by_trigger']}`. The second snapshot was labelled by when `optimize` ran, but its evidence IDs still came from the first cohort. This is a runner reporting/attribution bug, not an optimizer defect; future runner output must record the actual evidence seed separately.",
            "",
            f"The persisted recommendation has `{audit['recommendation']['status']}`, `selected_candidate_id: null`, and `validation_status: pending`. All six correct candidates passed their holdouts, and all members of the chosen seed's five-candidate frontier passed. The recommendation validation field is currently tied to an explicitly selected candidate; because trade-offs prevented a unique selection and the runner invoked `optimize` after holdouts, the persisted top-level status remains pending. This should be read as no selected winner to validate, not as a holdout failure. The per-candidate confirmed results are retained separately.",
            "",
            "## Provenance, budget, and limits",
            "",
            f"Session budget: {audit['session_budget']['used_trials']}/{audit['session_budget']['max_trials']} trials and {audit['session_budget']['charged_seconds']:.3f}/{audit['session_budget']['max_runtime_seconds']:.0f} charged seconds. CPU and RSS are sampled observations, not enforced ceilings; the host runtime budget is enforced.",
            "",
            "Every C, C++, and Rust experiment has compiler, source, configuration, dependency, flags, target, build-time, and artifact SHA-256 provenance. Compiler/source pins match the owner-host preflight. Configuration and dependency hashes remain stable per candidate. The actual compiled binary files were not exported, so artifact SHA-256 values are verified as persisted provenance, not rehashed from binary bytes here. Rust artifact digests vary by build; the evidence preserves each value. C++ uses the owner-pinned G++ 13.3.0 executable SHA-256 `ad9c7cecc1abde5f9da20189dad25b53bf0ff1c6abd7cfed5545455bbd7b1fc7`, target `x86_64-linux-gnu`.",
            "",
            "The observed tables are descriptive medians. Relative intervals resample paired input-case blocks, not individual language runtimes as a causal treatment; cases are heterogeneous and only 27 holdout cases are disjoint from optimization. No objective weights or unique winner are inferred.",
            "",
            "The two earlier failed C++ preflight attempts remain in the prior evidence bundle and are not rewritten as executions. This new bundle is the successful owner-approved execution. The original raw files are retained unchanged under `original/`.",
            "",
        ]
    )
    return "\n".join(lines)


if __name__ == "__main__":
    main()
