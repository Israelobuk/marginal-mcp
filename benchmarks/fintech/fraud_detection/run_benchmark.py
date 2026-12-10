"""Run the seeded fraud workload, optimization comparison and final holdout."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import statistics
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import psutil  # type: ignore[import-untyped]
import sklearn  # type: ignore[import-untyped]
from sklearn.metrics import average_precision_score  # type: ignore[import-untyped]

from .evaluate import (
    OPERATIONAL_PRECISION,
    bootstrap_average_precision_interval,
    choose_threshold,
    quality_metrics,
)
from .generate_data import DEFAULT_COUNT, DEFAULT_SEED, generate
from .split_data import split
from .train import fit_candidates

P99_LIMIT_MS = 50.0
TIMED_REQUESTS = 2_000
WARMUP_REQUESTS = 100


def percentile(values: list[float], probability: float) -> float:
    return float(np.quantile(np.asarray(values, dtype=np.float64), probability))


def measure_requests(
    predict: Callable[[dict[str, Any]], float],
    rows: list[dict[str, Any]],
    count: int,
    seed: int,
) -> dict[str, Any]:
    if count < 1 or not rows:
        raise ValueError("measurement count and rows must be positive")
    rng = np.random.default_rng(seed)
    indices = rng.integers(0, len(rows), size=count + WARMUP_REQUESTS)
    for index in indices[:WARMUP_REQUESTS]:
        predict(rows[int(index)])
    latencies_ms: list[float] = []
    start = time.perf_counter()
    for index in indices[WARMUP_REQUESTS:]:
        before = time.perf_counter_ns()
        predict(rows[int(index)])
        latencies_ms.append((time.perf_counter_ns() - before) / 1_000_000)
    elapsed_seconds = time.perf_counter() - start
    return {
        "request_count": count,
        "warmup_request_count": WARMUP_REQUESTS,
        "measurement_scope": "feature extraction plus single-row predict_proba; in-process, no serialization",
        "latency_ms": {
            "p50": percentile(latencies_ms, 0.50),
            "p95": percentile(latencies_ms, 0.95),
            "p99": percentile(latencies_ms, 0.99),
            "mean": statistics.fmean(latencies_ms),
        },
        "throughput_requests_per_second": count / elapsed_seconds,
        "raw_latency_ms": latencies_ms,
    }


def non_dominated(rows: list[dict[str, Any]]) -> list[str]:
    """Frontier for maximizing optimization AP and minimizing optimization p99."""
    frontier: list[str] = []
    for candidate in rows:
        dominated = any(
            other["candidate_id"] != candidate["candidate_id"]
            and other["optimization"]["average_precision"]
            >= candidate["optimization"]["average_precision"]
            and other["optimization"]["latency"]["latency_ms"]["p99"]
            <= candidate["optimization"]["latency"]["latency_ms"]["p99"]
            and (
                other["optimization"]["average_precision"]
                > candidate["optimization"]["average_precision"]
                or other["optimization"]["latency"]["latency_ms"]["p99"]
                < candidate["optimization"]["latency"]["latency_ms"]["p99"]
            )
            for other in rows
        )
        if not dominated:
            frontier.append(candidate["candidate_id"])
    return sorted(frontier)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(
    seed: int,
    count: int,
    output_dir: Path,
    timed_requests: int,
    bootstrap_replicates: int,
) -> dict[str, Any]:
    started = time.perf_counter()
    rows = generate(seed, count)
    partitions = split(rows)
    train_rows = partitions["train"]
    optimization_rows = partitions["optimization"]
    test_rows = partitions["test"]
    optimization_labels = [int(row["label"]) for row in optimization_rows]
    test_labels = [int(row["label"]) for row in test_rows]
    candidates = fit_candidates(train_rows, seed)
    fitted_rss_bytes = psutil.Process().memory_info().rss
    output_candidates: list[dict[str, Any]] = []
    predictions_by_candidate: dict[str, np.ndarray] = {}
    thresholds: dict[str, float] = {}

    # Candidate search and threshold selection use only the optimization split.
    for candidate in candidates:
        probabilities = candidate.predict_positive(optimization_rows)
        predictions_by_candidate[candidate.candidate_id] = probabilities
        ap = float(average_precision_score(optimization_labels, probabilities))
        threshold, threshold_metrics = choose_threshold(
            optimization_labels, probabilities, OPERATIONAL_PRECISION
        )
        thresholds[candidate.candidate_id] = threshold
        latency = measure_requests(
            candidate.predict_one,
            optimization_rows,
            timed_requests,
            seed + len(output_candidates),
        )
        output_candidates.append(
            {
                "candidate_id": candidate.candidate_id,
                "config": candidate.config,
                "train_rows": len(train_rows),
                "optimization_rows": len(optimization_rows),
                "optimization_positive_rate": sum(optimization_labels)
                / len(optimization_labels),
                "optimization": {
                    "average_precision": ap,
                    "threshold_selection": {
                        "method": "maximize recall subject to precision >= target",
                        "precision_target": OPERATIONAL_PRECISION,
                        **threshold_metrics,
                    },
                    "latency": latency,
                },
            }
        )

    feasible = [
        row
        for row in output_candidates
        if row["optimization"]["threshold_selection"]["target_met"] == 1.0
        and row["optimization"]["latency"]["latency_ms"]["p99"] <= P99_LIMIT_MS
    ]
    frontier = non_dominated(feasible)
    ranked = sorted(
        output_candidates,
        key=lambda row: (
            -row["optimization"]["average_precision"],
            row["optimization"]["latency"]["latency_ms"]["p99"],
            row["candidate_id"],
        ),
    )
    frontier_ids = set(frontier)
    selected_id = next(
        (
            candidate["candidate_id"]
            for candidate in ranked
            if candidate["candidate_id"] in frontier_ids
        ),
        None,
    )
    # If constraints yield no feasible candidate, validate the best optimization
    # candidate diagnostically and state clearly that no feasible recommendation
    # exists. The test split is not used to choose/reorder candidates.
    diagnostic_fallback = selected_id is None
    if diagnostic_fallback:
        selected_id = ranked[0]["candidate_id"]
    assert selected_id is not None
    selected = next(
        candidate for candidate in candidates if candidate.candidate_id == selected_id
    )
    holdout_probabilities = selected.predict_positive(test_rows)
    test_quality = quality_metrics(
        test_labels, holdout_probabilities, thresholds[selected_id]
    )
    test_ci = bootstrap_average_precision_interval(
        test_labels,
        holdout_probabilities,
        seed + 7_919,
        replicates=bootstrap_replicates,
        block_size=100,
    )
    holdout_latency = measure_requests(
        selected.predict_one, test_rows, timed_requests, seed + 11
    )
    serving_rss_bytes = psutil.Process().memory_info().rss

    source_names = (
        "generate_data.py",
        "split_data.py",
        "features.py",
        "candidates.py",
        "train.py",
        "evaluate.py",
        "run_benchmark.py",
    )
    source_dir = Path(__file__).resolve().parent
    elapsed_seconds = time.perf_counter() - started
    result: dict[str, Any] = {
        "benchmark_id": "fraud-detection-synthetic-v1",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "seed": seed,
        "generation": {
            "rows": count,
            "first_timestamp": rows[0]["timestamp"],
            "last_timestamp": rows[-1]["timestamp"],
            "label_positive_count": sum(int(row["label"]) for row in rows),
            "label_positive_rate": sum(int(row["label"]) for row in rows) / count,
            "assumptions": (
                "Toy probability depends on amount, current local hour, cross-border status, "
                "risky-merchant latent flag, first-seen customer, online channel and smooth "
                "temporal drift. The latent merchant flag is not exposed as a feature."
            ),
        },
        "splits": {
            name: {
                "rows": len(partition),
                "first_timestamp": partition[0]["timestamp"],
                "last_timestamp": partition[-1]["timestamp"],
                "positive_count": sum(int(row["label"]) for row in partition),
                "positive_rate": sum(int(row["label"]) for row in partition)
                / len(partition),
            }
            for name, partition in partitions.items()
        },
        "candidate_search": {
            "training_partition": "train",
            "selection_partition": "optimization",
            "primary_metric": "average_precision",
            "constraints": {
                "optimization_precision_target": OPERATIONAL_PRECISION,
                "p99_latency_limit_ms": P99_LIMIT_MS,
            },
            "feasible_candidate_ids": [row["candidate_id"] for row in feasible],
            "feasible_frontier_candidate_ids": frontier,
            "recommended_candidate_id": None if diagnostic_fallback else selected_id,
            "diagnostic_holdout_candidate_id": selected_id
            if diagnostic_fallback
            else None,
            "no_feasible_recommendation": diagnostic_fallback,
            "candidates": output_candidates,
        },
        "independent_test_validation": {
            "partition": "test",
            "candidate_id": selected_id,
            "selected_using": "optimization split only",
            "threshold": thresholds[selected_id],
            "threshold_learned_on": "optimization split only",
            "quality": test_quality,
            "average_precision_95_percent_contiguous_block_bootstrap_ci": test_ci,
            "bootstrap_block_size_rows": 100,
            "latency": holdout_latency,
            "latency_p99_limit_ms": P99_LIMIT_MS,
            "latency_constraint_met": holdout_latency["latency_ms"]["p99"]
            <= P99_LIMIT_MS,
        },
        "resource_observations": {
            "rss_after_all_models_fit_bytes": fitted_rss_bytes,
            "rss_after_selected_holdout_bytes": serving_rss_bytes,
            "scope": "whole benchmark process RSS snapshot; includes interpreter, all fitted models and data, not isolated per-candidate peak",
        },
        "environment": {
            "python": sys.version,
            "platform": platform.platform(),
            "processor": platform.processor(),
            "scikit_learn": sklearn.__version__,
            "numpy": np.__version__,
            "psutil": psutil.__version__,
        },
        "methodology_warnings": [
            "Synthetic data is a methodology fixture and supports no production fraud-performance claim.",
            "P99 uses 2,000 measured one-request invocations (about 20 observations in the upper 1%); its tail estimate is coarse.",
            "The 100-row contiguous-block bootstrap represents short-range temporal dependence only and does not account for all entity dependence or model-selection uncertainty.",
            "Latency excludes training, process startup, serialization, network/MCP transport and storage. It includes feature extraction and predict_proba.",
            "RSS values are whole-process snapshots and include all fitted models; they are not per-candidate peak memory.",
            "No monetary cost is estimated because no metered cost inputs were supplied.",
        ],
        "elapsed_wall_seconds": elapsed_seconds,
        "source_sha256": {name: sha256(source_dir / name) for name in source_names},
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "results.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--count", type=int, default=DEFAULT_COUNT)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--timed-requests", type=int, default=TIMED_REQUESTS)
    parser.add_argument("--bootstrap-replicates", type=int, default=500)
    args = parser.parse_args()
    result = run(
        args.seed,
        args.count,
        args.output_dir,
        args.timed_requests,
        args.bootstrap_replicates,
    )
    compact_candidates = [
        {
            "candidate_id": candidate["candidate_id"],
            "optimization_average_precision": candidate["optimization"][
                "average_precision"
            ],
            "optimization_p99_ms": candidate["optimization"]["latency"]["latency_ms"][
                "p99"
            ],
            "optimization_precision": candidate["optimization"]["threshold_selection"][
                "precision"
            ],
            "optimization_recall": candidate["optimization"]["threshold_selection"][
                "recall"
            ],
        }
        for candidate in result["candidate_search"]["candidates"]
    ]
    print(
        json.dumps(
            {
                "results_path": str(args.output_dir / "results.json"),
                "recommended_candidate_id": result["candidate_search"][
                    "recommended_candidate_id"
                ],
                "diagnostic_holdout_candidate_id": result["candidate_search"][
                    "diagnostic_holdout_candidate_id"
                ],
                "candidates": compact_candidates,
                "holdout": {
                    key: value
                    for key, value in result["independent_test_validation"].items()
                    if key != "latency"
                },
                "elapsed_wall_seconds": result["elapsed_wall_seconds"],
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
