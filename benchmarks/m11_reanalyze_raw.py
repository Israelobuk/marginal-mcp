"""Recompute paired M11 relative effects from the host database (read-only)."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import tomllib
from collections import defaultdict
from pathlib import Path
from typing import Any, cast

import duckdb

from marginal.statistics.comparison import compare_relative_paired

FINAL_SESSIONS = {
    "m11-sorting-scalability-v1": "2f3a142d-02d3-475f-8384-4122ac0a9c67",
    "m11-transaction-event-aggregation-v1": "d7e30d7d-65a6-4e28-ad21-0026343ebcf7",
    "m11-transaction-scoring-inference-v1": "3482989b-ab1a-4d67-acfd-3486b5c5f084",
    "m11-sqlite-region-aggregation-v1": "ff7de736-778a-4748-ba18-37f9e20fb102",
    "m11-numerical-integration-v1": "ce1ccc42-deab-4cf3-9bd6-eb238b74726f",
    "concurrent-shard-aggregation-v1": "71c8b976-bbde-4961-9716-c53526b83cab",
}

HIGHER_IS_BETTER = {
    "function_throughput_per_second",
    "process_throughput_per_second",
    "accuracy",
}


def _json(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        parsed = json.loads(value)
    else:
        parsed = value
    if not isinstance(parsed, dict):
        raise TypeError("expected a JSON object in the persisted database")
    return cast(dict[str, Any], parsed)


def _stable_seed(session_id: str, candidate_ref: str, metric: str) -> int:
    digest = hashlib.sha256(f"{session_id}|{candidate_ref}|{metric}".encode()).digest()
    return int.from_bytes(digest[:4], "big")


def _candidate_label(candidate: dict[str, Any]) -> str:
    ref = str(candidate["implementation_ref"])
    configuration = candidate.get("configuration", {})
    return (
        ref
        if not configuration
        else f"{ref}[{json.dumps(configuration, sort_keys=True)}]"
    )


def analyze(config_path: Path, output_path: Path, *, resamples: int) -> None:
    config_bytes = config_path.read_bytes()
    config = tomllib.loads(config_bytes.decode("utf-8"))
    database_path = Path(str(config["database_path"]))
    approval_pins = {
        str(item["id"]): str(item["sha256"])
        for item in config.get("approved_manifests", [])
    }
    session_ids = list(FINAL_SESSIONS.values())
    placeholders = ",".join("?" for _ in session_ids)

    database_digest = hashlib.sha256(database_path.read_bytes()).hexdigest()
    connection = duckdb.connect(str(database_path), read_only=True)
    try:
        session_rows = connection.execute(
            f"""
            SELECT CAST(session_id AS VARCHAR), CAST(workload_id AS VARCHAR),
                   CAST(payload AS VARCHAR)
            FROM sessions
            WHERE CAST(session_id AS VARCHAR) IN ({placeholders})
            """,
            session_ids,
        ).fetchall()
        if len(session_rows) != len(FINAL_SESSIONS):
            found = {str(row[0]) for row in session_rows}
            raise RuntimeError(
                f"missing M11 sessions in host DB: {set(session_ids) - found}"
            )

        session_metadata: dict[str, dict[str, Any]] = {}
        for session_id, workload_uuid, payload in session_rows:
            session = _json(payload)
            workload_row = connection.execute(
                "SELECT CAST(payload AS VARCHAR) FROM workloads WHERE workload_id = ?",
                [workload_uuid],
            ).fetchone()
            if workload_row is None:
                raise RuntimeError(f"missing workload for session {session_id}")
            workload = _json(workload_row[0])
            workload_id = str(workload["manifest_ref"])
            if FINAL_SESSIONS.get(workload_id) != str(session_id):
                raise RuntimeError(f"session/workload identity mismatch: {session_id}")
            if approval_pins.get(workload_id) != str(workload["content_hash"]):
                raise RuntimeError(f"approved fingerprint mismatch for {workload_id}")
            session_metadata[str(session_id)] = {
                "workload_id": workload_id,
                "workload_uuid": str(workload_uuid),
                "session": session,
                "workload": workload,
            }

        rows = connection.execute(
            f"""
            SELECT CAST(e.session_id AS VARCHAR), CAST(e.experiment_id AS VARCHAR),
                   CAST(e.candidate_id AS VARCHAR), e.phase, e.status,
                   r.correctness, CAST(c.payload AS VARCHAR), m.metric,
                   CAST(m.payload AS VARCHAR)
            FROM experiments e
            JOIN results r USING (experiment_id)
            JOIN candidates c USING (candidate_id)
            LEFT JOIN measurements m USING (experiment_id)
            WHERE CAST(e.session_id AS VARCHAR) IN ({placeholders})
              AND e.phase = 'benchmark'
              AND e.status = 'completed'
            ORDER BY e.session_id, e.candidate_id, m.metric, m.sample_index
            """,
            session_ids,
        ).fetchall()
    finally:
        connection.close()

    if hashlib.sha256(database_path.read_bytes()).hexdigest() != database_digest:
        raise RuntimeError("host database changed during read-only analysis")

    case_values: dict[tuple[str, str, str, str], list[float]] = defaultdict(list)
    case_samples: dict[tuple[str, str, str, str], int] = defaultdict(int)
    experiments: dict[tuple[str, str], dict[str, Any]] = {}
    raw_measurements: list[dict[str, Any]] = []
    candidate_metadata: dict[tuple[str, str], dict[str, Any]] = {}
    measurement_units: dict[tuple[str, str], set[str]] = defaultdict(set)
    for (
        session_id,
        experiment_id,
        candidate_id,
        phase,
        execution_status,
        correctness,
        candidate_payload,
        metric,
        measurement_payload,
    ) in rows:
        session_id = str(session_id)
        experiment_id = str(experiment_id)
        candidate_id = str(candidate_id)
        candidate = _json(candidate_payload)
        implementation_ref = str(candidate["implementation_ref"])
        candidate_metadata[(session_id, candidate_id)] = candidate
        experiments[(session_id, experiment_id)] = {
            "candidate_id": candidate_id,
            "implementation_ref": implementation_ref,
            "phase": str(phase),
            "execution_status": str(execution_status),
            "correctness": str(correctness),
        }
        if correctness != "passed" or metric is None or measurement_payload is None:
            continue
        measurement = _json(measurement_payload)
        pair_id = str(measurement.get("pair_id") or measurement.get("input_id"))
        if pair_id in {"", "None"}:
            raise RuntimeError(f"missing independent pair ID in {experiment_id}")
        value = float(measurement["value"])
        metric_name = str(metric)
        measurement_units[(session_id, metric_name)].add(str(measurement["unit"]))
        key = (session_id, candidate_id, metric_name, pair_id)
        case_values[key].append(value)
        case_samples[key] += 1
        raw_measurements.append(
            {
                "session_id": session_id,
                "experiment_id": experiment_id,
                "candidate_id": candidate_id,
                "implementation_ref": implementation_ref,
                "candidate_label": _candidate_label(candidate),
                "configuration": candidate.get("configuration", {}),
                "metric": metric_name,
                "unit": str(measurement["unit"]),
                "value": value,
                "sample_index": int(measurement["sample_index"]),
                "input_id": measurement.get("input_id"),
                "pair_id": pair_id,
                "measurement_scope": str(measurement["measurement_scope"]),
            }
        )

    pair_means = {key: statistics.fmean(values) for key, values in case_values.items()}
    session_reports: dict[str, dict[str, Any]] = {}
    analysis_rows: list[dict[str, Any]] = []
    paired_case_rows: list[dict[str, Any]] = []
    for session_id, meta in session_metadata.items():
        workload_id = str(meta["workload_id"])
        baseline_id = str(meta["session"]["baseline_id"])
        baseline = candidate_metadata.get((session_id, baseline_id))
        if baseline is None:
            raise RuntimeError(f"baseline candidate missing for {workload_id}")
        baseline_ref = str(baseline["implementation_ref"])
        candidate_ids = {
            candidate_id: candidate
            for (
                candidate_session,
                candidate_id,
            ), candidate in candidate_metadata.items()
            if candidate_session == session_id
        }
        metric_names = sorted(
            {
                metric
                for row_session, _candidate, metric, _pair in pair_means
                if row_session == session_id
            }
        )
        run: dict[str, Any] = {
            "session_id": session_id,
            "workload_id": workload_id,
            "manifest_sha256": str(meta["workload"]["content_hash"]),
            "baseline_ref": baseline_ref,
            "experiment_count": len(
                {
                    experiment_id
                    for row_session, experiment_id in experiments
                    if row_session == session_id
                }
            ),
            "candidates": [
                {
                    "candidate_id": candidate_id,
                    "label": _candidate_label(candidate),
                    "implementation_ref": candidate["implementation_ref"],
                    "configuration": candidate.get("configuration", {}),
                }
                for candidate_id, candidate in sorted(candidate_ids.items())
            ],
            "comparisons": {},
        }
        # Results table status is retained per experiment, including candidates
        # with failed correctness that therefore have no numeric samples.
        session_experiments = [
            {
                "experiment_id": experiment_id,
                **details,
            }
            for (row_session, experiment_id), details in experiments.items()
            if row_session == session_id
        ]
        run["experiments"] = session_experiments

        for metric in metric_names:
            baseline_pairs = {
                pair: value
                for (
                    row_session,
                    candidate_id,
                    row_metric,
                    pair,
                ), value in pair_means.items()
                if row_session == session_id
                and candidate_id == baseline_id
                and row_metric == metric
            }
            for candidate_id, candidate in candidate_ids.items():
                if candidate_id == baseline_id:
                    continue
                ref = str(candidate["implementation_ref"])
                candidate_pairs = {
                    pair: value
                    for (
                        row_session,
                        row_candidate,
                        row_metric,
                        pair,
                    ), value in pair_means.items()
                    if row_session == session_id
                    and row_candidate == candidate_id
                    and row_metric == metric
                }
                matched = sorted(candidate_pairs.keys() & baseline_pairs.keys())
                if not matched:
                    continue
                if len(measurement_units[(session_id, metric)]) != 1:
                    raise RuntimeError(
                        f"metric unit mismatch for {workload_id}/{metric}"
                    )
                label = _candidate_label(candidate)
                direction = "higher" if metric in HIGHER_IS_BETTER else "lower"
                comparison = compare_relative_paired(
                    {pair: candidate_pairs[pair] for pair in matched},
                    {pair: baseline_pairs[pair] for pair in matched},
                    metric=metric,
                    unit=next(iter(measurement_units[(session_id, metric)])),
                    beneficial_direction=direction,
                    resamples=resamples,
                    seed=_stable_seed(session_id, ref, metric),
                    block_by_pair={pair: pair for pair in matched},
                )
                interval = comparison.interval
                if (
                    metric.endswith("latency_ms")
                    and interval is not None
                    and interval.upper > 100.000000001
                ):
                    raise RuntimeError(
                        f"latency improvement interval exceeds 100% for {workload_id}/{ref}/{metric}"
                    )
                effect = {
                    "beneficial_direction": direction,
                    "improvement_pct": comparison.improvement_pct,
                    "ci95_pct": (
                        [interval.lower, interval.upper]
                        if interval is not None
                        else None
                    ),
                    "paired_case_count": comparison.paired_count,
                    "independent_blocks": comparison.independent_blocks,
                    "interval_method": interval.method
                    if interval is not None
                    else None,
                    "warnings": list(comparison.warnings),
                }
                run["comparisons"].setdefault(label, {})[metric] = effect
                for pair in matched:
                    paired_case_rows.append(
                        {
                            "session_id": session_id,
                            "workload_id": workload_id,
                            "candidate_ref": ref,
                            "candidate_label": label,
                            "configuration": candidate.get("configuration", {}),
                            "baseline_ref": baseline_ref,
                            "metric": metric,
                            "pair_id": pair,
                            "candidate_mean": candidate_pairs[pair],
                            "baseline_mean": baseline_pairs[pair],
                            "candidate_samples": case_samples[
                                (session_id, candidate_id, metric, pair)
                            ],
                            "baseline_samples": case_samples[
                                (session_id, baseline_id, metric, pair)
                            ],
                        }
                    )
                analysis_rows.append(
                    {
                        "session_id": session_id,
                        "workload_id": workload_id,
                        "candidate_ref": ref,
                        "candidate_label": label,
                        "configuration": candidate.get("configuration", {}),
                        "baseline_ref": baseline_ref,
                        "metric": metric,
                        **effect,
                    }
                )
        session_reports[workload_id] = run

    output_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path = output_path.with_name("m11-readonly-raw-measurements.json")
    raw_report = {
        "schema_version": 1,
        "source": "host-owned DuckDB opened read-only",
        "database_sha256_before_and_after": database_digest,
        "approval_config_sha256": hashlib.sha256(config_bytes).hexdigest(),
        "sessions": FINAL_SESSIONS,
        "measurement_count": len(raw_measurements),
        "measurements": raw_measurements,
    }
    raw_path.write_text(
        json.dumps(raw_report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    report = {
        "schema_version": 1,
        "status": "recomputed_from_raw_paired_observations",
        "original_analysis_preserved": "statistical-analysis.json",
        "prior_correction_preserved": "m11-relative-analysis-correction.json",
        "raw_observations_file": raw_path.name,
        "source_database_sha256": database_digest,
        "approval_config_sha256": hashlib.sha256(config_bytes).hexdigest(),
        "database_access": "read_only; database SHA-256 unchanged before/after",
        "session_count": len(session_reports),
        "experiment_count": sum(
            int(run["experiment_count"]) for run in session_reports.values()
        ),
        "raw_measurement_count": len(raw_measurements),
        "paired_case_effect_count": len(paired_case_rows),
        "resamples": resamples,
        "confidence_level": 0.95,
        "estimator": "Seeded percentile bootstrap of paired ratio of means; input-case pair IDs are resampled as independent blocks jointly for candidate and baseline. Repetitions are averaged within case before the block bootstrap.",
        "latency_bound_check": "No lower-is-better latency 95% interval may exceed the algebraic 100% improvement bound; endpoints are not clipped.",
        "limitations": [
            "Intervals reflect independent input-case blocks, not repeated timing samples. Some workloads have only two or three independent cases per size/workload, so intervals can be coarse and do not establish broad generalization.",
            "Existing M11 aggregation, correctness, Pareto and holdout evidence is unchanged; this report repairs baseline-relative uncertainty using retained raw measurements.",
        ],
        "sessions": session_reports,
        "effects": analysis_rows,
        "paired_case_means": paired_case_rows,
    }
    output_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resamples", type=int, default=10_000)
    args = parser.parse_args()
    if args.resamples < 1:
        parser.error("--resamples must be positive")
    analyze(args.config, args.output, resamples=args.resamples)


if __name__ == "__main__":
    main()
