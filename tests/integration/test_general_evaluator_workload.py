from __future__ import annotations

import json
import time
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any, Self
from uuid import uuid4

from marginal.benchmark.adapter import InvocationResult
from marginal.benchmark.engine import run_benchmark, to_domain_result
from marginal.benchmark.evaluator import MetricRegistry
from marginal.benchmark.workload import load_workload
from marginal.core.approval import ApprovedSnapshot


class _ClassifierAdapter:
    def __init__(self, *_args: Any) -> None:
        pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def invoke(self, value: int) -> InvocationResult:
        prediction = 1 if value >= 2 else 0
        return InvocationResult(prediction, 10_000, 20_000, None, None)


class _IdentityAdapter(_ClassifierAdapter):
    def invoke(self, value: int) -> InvocationResult:
        return InvocationResult(value, 10_000, 20_000, None, None)


def _classification_snapshot() -> ApprovedSnapshot:
    rows = [
        {"id": f"case-{index}", "input": index, "expected": index // 2}
        for index in range(4)
    ]
    manifest: dict[str, Any] = {
        "protocol_version": 1,
        "workload_id": "classifier-v1",
        "candidates": {"threshold": [{"path": "candidate.py", "sha256": "0" * 64}]},
        "entrypoints": {"threshold": "candidate.py"},
        "splits": {"optimization": "optimization.json"},
        "warmups": 1,
        "repetitions": 8,
        "max_repetitions": 16,
        "seed": 7,
        "evaluator": {"type": "classification", "metrics": ["accuracy"]},
        "metrics": {"accuracy": "ratio", "function_latency_ms": "ms"},
    }
    return ApprovedSnapshot(
        workload_id="classifier-v1",
        candidate_id="threshold",
        configuration=MappingProxyType({}),
        manifest_hash="a" * 64,
        artifacts=MappingProxyType(
            {"candidate.py": b"def execute(x): return int(x >= 2)\n"}
        ),
        data=json.dumps(rows).encode(),
        data_artifacts=MappingProxyType(
            {"optimization.json": json.dumps(rows).encode()}
        ),
        dependencies=b"",
        dependency_artifacts=MappingProxyType({}),
        data_hash="b" * 64,
        dependency_hash="c" * 64,
        candidate_hash="d" * 64,
        manifest_bytes=json.dumps(manifest).encode(),
    )


def _host_custom_score(
    expected: Sequence[Any], actual: Sequence[Any], _options: Mapping[str, Any]
) -> float:
    matches = sum(
        1 for left, right in zip(expected, actual, strict=True) if left == right
    )
    return matches / len(expected)


def test_host_pinned_custom_metric_runs_through_benchmark_engine() -> None:
    registry = MetricRegistry()
    registry.register(
        "host_score", _host_custom_score, unit="ratio", host_approved=True
    )
    rows = [
        {"id": f"case-{index}", "input": index, "expected": index} for index in range(3)
    ]
    manifest = {
        "protocol_version": 1,
        "workload_id": "host-custom-v1",
        "candidates": {"candidate": {"path": "candidate.py", "sha256": "0" * 64}},
        "entrypoints": {"candidate": "candidate.py"},
        "splits": {"optimization": "optimization.json"},
        "warmups": 0,
        "repetitions": 3,
        "max_repetitions": 3,
        "seed": 7,
        "evaluator": {
            "type": "custom",
            "metrics": ["host_score"],
            "metric_pins": {"host_score": registry.implementation_sha256("host_score")},
        },
        "metrics": {"host_score": "ratio", "function_latency_ms": "ms"},
    }
    snapshot = ApprovedSnapshot(
        workload_id="host-custom-v1",
        candidate_id="candidate",
        configuration=MappingProxyType({}),
        manifest_hash="a" * 64,
        artifacts=MappingProxyType({"candidate.py": b"def execute(x): return x\\n"}),
        data=json.dumps(rows).encode(),
        data_artifacts=MappingProxyType(
            {"optimization.json": json.dumps(rows).encode()}
        ),
        dependencies=b"",
        dependency_artifacts=MappingProxyType({}),
        data_hash="b" * 64,
        dependency_hash="c" * 64,
        candidate_hash="d" * 64,
        manifest_bytes=json.dumps(manifest).encode(),
    )
    result = run_benchmark(
        snapshot,
        deadline=time.monotonic() + 10,
        adapter_factory=lambda *args: _IdentityAdapter(*args),
        metric_registry=registry,
    )

    assert result.status == "completed"
    assert result.correctness == "passed"
    assert result.quality_metrics == (("host_score", 1.0, "ratio", 0),)


def test_batch_quality_metric_flows_through_worker_and_domain_evidence() -> None:
    snapshot = _classification_snapshot()
    result = run_benchmark(
        snapshot,
        deadline=time.monotonic() + 10,
        adapter_factory=lambda *args: _ClassifierAdapter(*args),
    )

    assert result.status == "completed"
    assert result.correctness == "passed"
    assert result.quality_metrics == (
        ("accuracy", 1.0, "ratio", 0),
        ("accuracy", 1.0, "ratio", 1),
    )

    domain_result, measurements = to_domain_result(uuid4(), result, resamples=100)
    quality = next(
        metric for metric in domain_result.metrics if metric.metric == "accuracy"
    )
    assert quality.estimate == 1.0
    assert quality.sample_count == 2
    assert quality.unit == "ratio"
    assert any(measurement.metric == "accuracy" for measurement in measurements)


def test_declared_work_units_produce_persistable_scoped_throughput() -> None:
    rows = [
        {"id": "case-1", "input": 1, "expected": 1, "work_units": 10},
        {"id": "case-2", "input": 2, "expected": 2, "work_units": 20},
    ]
    manifest = {
        "protocol_version": 1,
        "workload_id": "throughput-v1",
        "candidates": {"candidate": {"path": "candidate.py", "sha256": "0" * 64}},
        "entrypoints": {"candidate": "candidate.py"},
        "splits": {"optimization": "optimization.json"},
        "warmups": 0,
        "repetitions": 2,
        "max_repetitions": 2,
        "seed": 7,
        "evaluator": {"type": "exact"},
        "throughput": {"unit": "items"},
        "metrics": {
            "function_latency_ms": "ms",
            "process_latency_ms": "ms",
            "function_throughput_per_second": "items/s",
            "process_throughput_per_second": "items/s",
        },
    }
    snapshot = ApprovedSnapshot(
        workload_id="throughput-v1",
        candidate_id="candidate",
        configuration=MappingProxyType({}),
        manifest_hash="a" * 64,
        artifacts=MappingProxyType({"candidate.py": b"def execute(x): return x\n"}),
        data=json.dumps(rows).encode(),
        data_artifacts=MappingProxyType(
            {"optimization.json": json.dumps(rows).encode()}
        ),
        dependencies=b"",
        dependency_artifacts=MappingProxyType({}),
        data_hash="b" * 64,
        dependency_hash="c" * 64,
        candidate_hash="d" * 64,
        manifest_bytes=json.dumps(manifest).encode(),
    )

    result = run_benchmark(
        snapshot,
        deadline=time.monotonic() + 10,
        adapter_factory=lambda *args: _IdentityAdapter(*args),
    )
    domain_result, measurements = to_domain_result(uuid4(), result, resamples=100)

    function_rates = [
        measurement.value
        for measurement in measurements
        if measurement.metric == "function_throughput_per_second"
    ]
    process_rates = [
        measurement.value
        for measurement in measurements
        if measurement.metric == "process_throughput_per_second"
    ]
    assert sorted(round(value) for value in function_rates) == [1_000_000, 2_000_000]
    assert sorted(round(value) for value in process_rates) == [500_000, 1_000_000]
    assert {
        (metric.metric, metric.unit, metric.measurement_scope)
        for metric in domain_result.metrics
    } >= {
        ("function_throughput_per_second", "items/s", "worker"),
        ("process_throughput_per_second", "items/s", "process"),
    }
    assert {
        measurement.pair_id
        for measurement in measurements
        if measurement.metric == "function_latency_ms"
    } == {"case-1", "case-2"}


def test_file_function_entrypoint_uses_approved_file_artifact() -> None:
    rows = [{"id": "case-1", "input": 1, "expected": 1}]
    manifest = {
        "protocol_version": 1,
        "workload_id": "file-function-v1",
        "candidates": {"candidate": [{"path": "candidate.py", "sha256": "0" * 64}]},
        "entrypoints": {"candidate": "candidate.py:execute"},
        "splits": {"optimization": "optimization.json"},
        "warmups": 0,
        "repetitions": 1,
        "max_repetitions": 1,
        "seed": 7,
        "evaluator": {"type": "exact"},
        "metrics": {"function_latency_ms": "ms"},
    }
    snapshot = ApprovedSnapshot(
        workload_id="file-function-v1",
        candidate_id="candidate",
        configuration=MappingProxyType({}),
        manifest_hash="a" * 64,
        artifacts=MappingProxyType({"candidate.py": b"def execute(x): return x\n"}),
        data=json.dumps(rows).encode(),
        data_artifacts=MappingProxyType(
            {"optimization.json": json.dumps(rows).encode()}
        ),
        dependencies=b"",
        dependency_artifacts=MappingProxyType({}),
        data_hash="b" * 64,
        dependency_hash="c" * 64,
        candidate_hash="d" * 64,
        manifest_bytes=json.dumps(manifest).encode(),
    )

    workload = load_workload(snapshot, "optimization")

    assert workload.entrypoint == "candidate:execute"
    assert len(workload.cases) == 1
