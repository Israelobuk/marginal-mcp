"""Resolve workload settings only from verified manifest and dataset bytes."""

from __future__ import annotations

import json
import math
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
    work_units: float | None = None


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
    throughput_unit: str | None
    cases: tuple[WorkloadCase, ...]
    execution: dict[str, Any]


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
        executions = manifest.get("execution", {})
        if not isinstance(executions, dict):
            raise TypeError("execution map is invalid")
        execution = executions.get(candidate_id, {"language": "python"})
        if not isinstance(execution, dict):
            raise TypeError("execution specification is invalid")
        language = execution.get("language", "python")
        if language == "python":
            entrypoint = manifest["entrypoints"][candidate_id]
            module, separator, function = entrypoint.partition(":")
            if not separator:
                function = "execute"
            entrypoint = (
                module.removesuffix(".py").replace("/", ".").replace("\\", ".")
                + f":{function}"
            )
            _validate_entrypoint(entrypoint, snapshot)
        elif language == "c":
            entrypoint = execution.get("source")
            if not isinstance(entrypoint, str):
                raise ValueError("C source is missing")
            _validate_c_source(entrypoint, snapshot)
            for field in ("compiler", "compiler_version", "flags"):
                if field not in execution:
                    raise ValueError(f"C execution specification requires {field}")
        elif language == "rust":
            entrypoint = execution.get("source")
            if not isinstance(entrypoint, str):
                raise ValueError("Rust source is missing")
            _validate_rust_source(entrypoint, snapshot)
            for field in (
                "compiler",
                "compiler_path",
                "compiler_version",
                "compiler_sha256",
                "target_triple",
                "flags",
            ):
                if field not in execution:
                    raise ValueError(f"Rust execution specification requires {field}")
        elif language == "cpp":
            entrypoint = execution.get("source")
            if not isinstance(entrypoint, str):
                raise ValueError("C++ source is missing")
            _validate_cpp_source(entrypoint, snapshot)
            for field in (
                "compiler",
                "compiler_path",
                "compiler_version",
                "compiler_sha256",
                "target_triple",
                "flags",
            ):
                if field not in execution:
                    raise ValueError(f"C++ execution specification requires {field}")
        else:
            raise ValueError("execution language is unsupported")
        throughput = manifest.get("throughput")
        throughput_unit: str | None = None
        if throughput is not None:
            if (
                not isinstance(throughput, dict)
                or set(throughput) != {"unit"}
                or not isinstance(throughput["unit"], str)
                or not throughput["unit"].strip()
                or "/" in throughput["unit"]
            ):
                raise ValueError("throughput unit is invalid")
            throughput_unit = throughput["unit"]
        records: dict[str, tuple[WorkloadCase, ...]] = {}
        for name, path in manifest["splits"].items():
            content = json.loads(snapshot.data_artifacts[path])
            if not isinstance(content, list):
                raise TypeError("dataset split must be a record list")
            cases = []
            seen: set[str] = set()
            for row in content:
                if not isinstance(row, dict) or set(row) not in (
                    {"id", "input", "expected"},
                    {"id", "input", "expected", "work_units"},
                ):
                    raise ValueError("dataset record fields are invalid")
                work_units = row.get("work_units")
                if work_units is not None and (
                    isinstance(work_units, bool)
                    or not isinstance(work_units, (int, float))
                    or not math.isfinite(work_units)
                    or work_units <= 0
                ):
                    raise ValueError("dataset work_units must be a positive number")
                if throughput_unit is not None and work_units is None:
                    raise ValueError("throughput workloads require work_units per case")
                if throughput_unit is None and work_units is not None:
                    raise ValueError("work_units require a declared throughput unit")
                if not isinstance(row["id"], str) or not row["id"] or row["id"] in seen:
                    raise ValueError(
                        "dataset case IDs must be unique non-empty strings"
                    )
                seen.add(row["id"])
                cases.append(
                    WorkloadCase(
                        row["id"],
                        row["input"],
                        row["expected"],
                        row["id"],
                        float(work_units) if work_units is not None else None,
                    )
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
                work_units=case.work_units,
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
            elif metric in {
                "function_throughput_per_second",
                "process_throughput_per_second",
            }:
                if throughput_unit is None or unit != f"{throughput_unit}/s":
                    raise ValueError("throughput metric requires a matching unit")
            elif metric not in evaluator_metrics:
                raise ValueError("manifest metric is unsupported by the evaluator")
        return Workload(
            entrypoint,
            records,
            warmups,
            repetitions,
            maximum,
            requested_seed,
            evaluator,
            dict(metrics),
            throughput_unit,
            selected_cases,
            dict(execution),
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


def _validate_c_source(value: str, snapshot: ApprovedSnapshot) -> None:
    path = value.replace("\\", "/")
    pure = path.split("/")
    if (
        not path.endswith(".c")
        or path.startswith("/")
        or any(part in {"", ".", ".."} for part in pure)
        or path not in snapshot.artifacts
    ):
        raise ValueError("C source is not in the approved candidate snapshot")


def _validate_rust_source(value: str, snapshot: ApprovedSnapshot) -> None:
    pure = value.split("/")
    if (
        not value.endswith(".rs")
        or value.startswith("/")
        or "\\" in value
        or any(part in {"", ".", ".."} for part in pure)
        or value not in snapshot.artifacts
    ):
        raise ValueError("Rust source is not in the approved candidate snapshot")


def _validate_cpp_source(value: str, snapshot: ApprovedSnapshot) -> None:
    pure = value.split("/")
    if (
        not value.endswith(".cpp")
        or value.startswith("/")
        or "\\" in value
        or any(part in {"", ".", ".."} for part in pure)
        or value not in snapshot.artifacts
    ):
        raise ValueError("C++ source is not in the approved candidate snapshot")


def _positive_int(value: object, name: str, *, allow_zero: bool = False) -> int:
    minimum = 0 if allow_zero else 1
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{name} is invalid")
    return value
