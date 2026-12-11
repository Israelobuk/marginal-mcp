"""Resolve workload settings only from verified manifest and dataset bytes."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from typing import Any

from marginal.benchmark.evaluator import (
    DEFAULT_METRIC_REGISTRY,
    MetricRegistry,
    QualityEvaluator,
    create_evaluator,
)
from marginal.core.approval import ApprovedSnapshot
from marginal.errors import DomainError, ErrorCode


@dataclass(frozen=True, slots=True)
class WorkloadCase:
    case_id: str
    input_value: Any
    expected: Any
    pair_id: str


@dataclass(frozen=True, slots=True)
class Workload:
    entrypoint: str
    splits: dict[str, tuple[WorkloadCase, ...]]
    warmups: int
    repetitions: int
    max_repetitions: int
    seed: int
    evaluator: dict[str, Any]
    metrics: dict[str, str]
    cases: tuple[WorkloadCase, ...]


def load_workload(
    snapshot: ApprovedSnapshot,
    split: str,
    *,
    repetitions: int | None = None,
    seed: int | None = None,
    metric_registry: MetricRegistry = DEFAULT_METRIC_REGISTRY,
) -> Workload:
    try:
        manifest = json.loads(snapshot.manifest_bytes)
        if not isinstance(manifest, dict) or manifest["protocol_version"] != 1:
            raise ValueError("unsupported workload protocol")
        candidate_id = snapshot.candidate_id
        entrypoint = manifest["entrypoints"][candidate_id]
        if ":" not in entrypoint:
            entrypoint = (
                entrypoint.removesuffix(".py").replace("/", ".").replace("\\", ".")
                + ":execute"
            )
        _validate_entrypoint(entrypoint, snapshot)
        records: dict[str, tuple[WorkloadCase, ...]] = {}
        for name, path in manifest["splits"].items():
            content = json.loads(snapshot.data_artifacts[path])
            if not isinstance(content, list):
                raise TypeError("dataset split must be a record list")
            cases = []
            seen: set[str] = set()
            for row in content:
                if not isinstance(row, dict) or set(row) != {"id", "input", "expected"}:
                    raise ValueError("dataset record fields are invalid")
                if not isinstance(row["id"], str) or not row["id"] or row["id"] in seen:
                    raise ValueError(
                        "dataset case IDs must be unique non-empty strings"
                    )
                seen.add(row["id"])
                cases.append(
                    WorkloadCase(row["id"], row["input"], row["expected"], row["id"])
                )
            if not cases:
                raise ValueError("dataset split cannot be empty")
            records[name] = tuple(cases)
        if split not in records:
            raise ValueError("requested split is not approved")
        warmups = _positive_int(manifest["warmups"], "warmups", allow_zero=True)
        maximum = _positive_int(manifest["max_repetitions"], "max_repetitions")
        if repetitions is not None:
            repetitions = _positive_int(repetitions, "repetitions")
            if repetitions > maximum:
                raise ValueError("requested repetitions exceed manifest maximum")
        else:
            repetitions = _positive_int(manifest["repetitions"], "repetitions")
        allowed_seeds = manifest.get("allowed_seeds", [manifest["seed"]])
        if not isinstance(allowed_seeds, list) or not allowed_seeds:
            raise ValueError("allowed seeds must be a non-empty list")
        allowed_seeds = [
            _positive_int(value, "allowed seed", allow_zero=True)
            for value in allowed_seeds
        ]
        requested_seed = manifest["seed"] if seed is None else seed
        requested_seed = _positive_int(requested_seed, "seed", allow_zero=True)
        if requested_seed not in allowed_seeds:
            raise DomainError(ErrorCode.NOT_APPROVED, "Seed override is not approved")
        split_cases = records[split]
        shuffled_cases = list(split_cases)
        random.Random(requested_seed).shuffle(shuffled_cases)
        selected_cases = tuple(
            WorkloadCase(
                case_id=f"{case.case_id}-sample-{index}",
                input_value=case.input_value,
                expected=case.expected,
                pair_id=case.case_id,
            )
            for index, case in enumerate(
                shuffled_cases[index % len(shuffled_cases)]
                for index in range(repetitions)
            )
        )
        evaluator = manifest["evaluator"]
        metrics = manifest["metrics"]
        allowed_measurement_metrics = {
            "function_latency_ms": "ms",
            "process_latency_ms": "ms",
            "peak_rss_bytes": "bytes",
            "cpu_seconds": "s",
        }
        if (
            not isinstance(evaluator, dict)
            or not isinstance(metrics, dict)
            or not metrics
        ):
            raise ValueError("unsupported evaluator or missing metrics")
        implementation = create_evaluator(evaluator, registry=metric_registry)
        evaluator_metrics: tuple[str, ...] = ()
        if isinstance(implementation, QualityEvaluator):
            evaluator_metrics = implementation.metric_names
            for metric in evaluator_metrics:
                if (
                    metric not in metrics
                    or implementation.registry.unit(metric) != metrics[metric]
                ):
                    raise ValueError(
                        "evaluator metrics must be declared with matching units"
                    )
        for metric, unit in metrics.items():
            if metric in allowed_measurement_metrics:
                if allowed_measurement_metrics[metric] != unit:
                    raise ValueError("metric unit is incompatible")
            elif metric not in evaluator_metrics:
                raise ValueError("manifest metric is unsupported by the evaluator")
        return Workload(
            manifest["entrypoints"][candidate_id],
            records,
            warmups,
            repetitions,
            maximum,
            requested_seed,
            evaluator,
            dict(metrics),
            selected_cases,
        )
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise DomainError(
            ErrorCode.INVALID_ARGUMENT, "Approved workload manifest is invalid"
        ) from exc


def _validate_entrypoint(value: object, snapshot: ApprovedSnapshot) -> None:
    if not isinstance(value, str) or ":" not in value:
        raise ValueError("entrypoint must be a module:function reference")
    module, function = value.split(":", maxsplit=1)
    path = module.replace(".", "/") + ".py"
    if path not in snapshot.artifacts or not function.isidentifier():
        raise ValueError("entrypoint is not in the approved candidate snapshot")


def _positive_int(value: object, name: str, *, allow_zero: bool = False) -> int:
    minimum = 0 if allow_zero else 1
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{name} is invalid")
    return value
