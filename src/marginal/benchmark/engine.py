"""Serial repeated benchmarks with correctness gating and retained failure records."""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

import numpy as np

from marginal.benchmark.adapter import Adapter
from marginal.benchmark.c_adapter import CAdapter
from marginal.benchmark.cpp_adapter import CppAdapter
from marginal.benchmark.evaluator import (
    DEFAULT_METRIC_REGISTRY,
    ExactEvaluator,
    MetricRegistry,
    create_evaluator,
)
from marginal.benchmark.python_adapter import PythonAdapter
from marginal.benchmark.rust_adapter import RustAdapter
from marginal.benchmark.workload import WorkloadCase, load_workload
from marginal.core.approval import ApprovedSnapshot
from marginal.errors import DomainError, ErrorCode
from marginal.schemas import (
    AggregateMetric,
    CorrectnessStatus,
    Measurement,
)
from marginal.schemas import (
    BenchmarkResult as DomainBenchmarkResult,
)
from marginal.statistics.confidence import bootstrap_interval
from marginal.statistics.distributions import DistributionSummary, summarize


@dataclass(frozen=True, slots=True)
class Sample:
    sample_index: int
    case_id: str
    input_id: str
    pair_id: str
    block_id: int
    warmup: bool
    status: Literal["completed", "failed", "timeout", "cancelled"]
    correctness: bool | None
    output: Any
    function_latency_ns: int | None
    process_latency_ns: int | None
    cpu_seconds: float | None
    peak_rss_bytes: int | None
    elapsed_ns: int
    error_code: str | None
    error_message: str | None
    work_units: float | None = None


@dataclass(frozen=True, slots=True)
class BenchmarkResult:
    status: Literal["completed", "failed", "timeout", "cancelled"]
    correctness: Literal["passed", "failed", "unknown"]
    samples: tuple[Sample, ...]
    warnings: tuple[str, ...]
    startup_seconds: float
    setup_seconds: float
    teardown_seconds: float
    quality_metrics: tuple[tuple[str, float, str, int], ...] = ()
    throughput_unit: str | None = None
    throughput_metrics: tuple[str, ...] = ()
    build_seconds: float | None = None
    build_provenance: dict[str, Any] | None = None
    error_code: str | None = None


AdapterFactory = Callable[[ApprovedSnapshot, str, float, Callable[[], bool]], Adapter]


def _create_execution_adapter(
    snapshot: ApprovedSnapshot,
    execution: dict[str, Any],
    entrypoint: str,
    deadline: float,
    cancelled: Callable[[], bool],
) -> Adapter:
    language = execution.get("language", "python")
    if language == "c":
        return CAdapter(snapshot, execution, deadline, cancelled)
    if language == "rust":
        return RustAdapter(snapshot, execution, deadline, cancelled)
    if language == "cpp":
        return CppAdapter(snapshot, execution, deadline, cancelled)
    if language == "python":
        return PythonAdapter(snapshot, entrypoint, deadline, cancelled)
    raise DomainError(
        ErrorCode.UNSUPPORTED_PLATFORM,
        "Requested execution language is unsupported",
    )


def to_domain_result(
    experiment_id: UUID,
    result: BenchmarkResult,
    *,
    confidence_level: float = 0.95,
    resamples: int = 2_000,
    seed: int = 0,
) -> tuple[DomainBenchmarkResult, tuple[Measurement, ...]]:
    """Convert real successful worker samples into typed immutable evidence.

    Warmups are correctness checked by the runner but excluded from measurement
    distributions. Failures remain visible as warning counts. Metrics retain
    their scopes, units, input/pair IDs, and are never conflated across boundaries.
    """
    measurements: list[Measurement] = []
    metric_definitions = {
        "function_latency_ms": (1e-6, "ms", "worker"),
        "process_latency_ms": (1e-6, "ms", "process"),
        "cpu_seconds": (1.0, "s", "worker_process_tree"),
        "peak_rss_bytes": (1.0, "bytes", "worker_process_tree"),
    }
    failed = sum(
        sample.status != "completed" or sample.correctness is False
        for sample in result.samples
        if not sample.warmup
    )
    for sample in result.samples:
        if (
            sample.warmup
            or result.correctness != "passed"
            or sample.status != "completed"
            or sample.correctness is not True
        ):
            continue
        raw_values = {
            "function_latency_ms": sample.function_latency_ns,
            "process_latency_ms": sample.process_latency_ns,
            "cpu_seconds": sample.cpu_seconds,
            "peak_rss_bytes": sample.peak_rss_bytes,
        }
        if sample.work_units is not None and result.throughput_unit is not None:
            throughput_unit = f"{result.throughput_unit}/s"
            for metric in result.throughput_metrics:
                latency_ns = (
                    sample.function_latency_ns
                    if metric == "function_throughput_per_second"
                    else sample.process_latency_ns
                )
                if latency_ns is not None and latency_ns > 0:
                    value = sample.work_units / (latency_ns / 1e9)
                    measurements.append(
                        Measurement(
                            experiment_id=experiment_id,
                            metric=metric,
                            value=float(value),
                            unit=throughput_unit,
                            sample_index=sample.sample_index,
                            input_id=sample.input_id,
                            pair_id=sample.pair_id,
                            measurement_scope=(
                                "worker"
                                if metric == "function_throughput_per_second"
                                else "process"
                            ),
                        )
                    )
        for metric, raw in raw_values.items():
            if raw is None:
                continue
            scale, unit, scope = metric_definitions[metric]
            measurements.append(
                Measurement(
                    experiment_id=experiment_id,
                    metric=metric,
                    value=float(raw * scale),
                    unit=unit,
                    sample_index=sample.sample_index,
                    input_id=sample.input_id,
                    pair_id=sample.pair_id,
                    measurement_scope=scope,
                )
            )

    for metric, value, unit, sample_index in result.quality_metrics:
        measurements.append(
            Measurement(
                experiment_id=experiment_id,
                metric=metric,
                value=value,
                unit=unit,
                sample_index=sample_index,
                pair_id=f"quality-block-{sample_index}",
                measurement_scope="workload_quality",
            )
        )

    total_attempts = sum(not sample.warmup for sample in result.samples)
    summaries: list[DistributionSummary] = []
    groups = sorted({(m.metric, m.unit, m.measurement_scope) for m in measurements})
    for metric, unit, scope in groups:
        group = [
            measurement
            for measurement in measurements
            if (measurement.metric, measurement.unit, measurement.measurement_scope)
            == (metric, unit, scope)
        ]
        summaries.extend(
            summarize(
                group,
                failed_attempts=int(failed),
                total_attempts=total_attempts,
                independent_groups=(
                    measurement.pair_id
                    or measurement.input_id
                    or str(measurement.sample_index)
                    for measurement in group
                ),
            )
        )
    aggregates: list[AggregateMetric] = []
    for summary in summaries:
        assert summary.median is not None
        group = [
            measurement
            for measurement in measurements
            if measurement.metric == summary.metric
            and measurement.measurement_scope == summary.measurement_scope
        ]
        interval = None
        if len(group) >= 2:
            interval = bootstrap_interval(
                [measurement.value for measurement in group],
                statistic=lambda values: float(np.median(values)),
                confidence_level=confidence_level,
                resamples=resamples,
                seed=seed,
                block_ids=[
                    measurement.pair_id
                    or measurement.input_id
                    or str(measurement.sample_index)
                    for measurement in group
                ],
            )
        aggregates.append(
            AggregateMetric(
                metric=summary.metric,
                unit=summary.unit,
                measurement_scope=summary.measurement_scope,
                estimate=float(summary.median),
                sample_count=summary.sample_count,
                expected_sample_count=(
                    len(
                        {
                            sample.block_id
                            for sample in result.samples
                            if not sample.warmup
                            and sample.status == "completed"
                            and sample.correctness is True
                        }
                    )
                    if summary.measurement_scope == "workload_quality"
                    else total_attempts
                ),
                lower_bound=interval.lower if interval else None,
                upper_bound=interval.upper if interval else None,
                confidence_level=interval.confidence_level if interval else None,
                method=interval.method if interval else "sample median",
                warnings=summary.warnings + (interval.warnings if interval else ()),
            )
        )
    correctness = (
        CorrectnessStatus.FAILED
        if result.correctness == "failed"
        else CorrectnessStatus.PASSED
        if result.correctness == "passed"
        else CorrectnessStatus.UNKNOWN
    )
    domain_warnings = list(result.warnings)
    if failed:
        domain_warnings.append(
            f"{int(failed)} failed or incorrect attempt(s) excluded from metric evidence"
        )
    domain_result = DomainBenchmarkResult(
        experiment_id=experiment_id,
        correctness=correctness,
        metrics=tuple(aggregates),
        warnings=tuple(domain_warnings),
    )
    return domain_result, tuple(measurements)


def run_benchmark(
    snapshot: ApprovedSnapshot,
    *,
    split: str = "optimization",
    repetitions: int | None = None,
    seed: int | None = None,
    deadline: float,
    cancelled: Callable[[], bool] = lambda: False,
    adapter_factory: AdapterFactory | None = None,
    metric_registry: MetricRegistry = DEFAULT_METRIC_REGISTRY,
) -> BenchmarkResult:
    workload = load_workload(
        snapshot,
        split,
        repetitions=repetitions,
        seed=seed,
        metric_registry=metric_registry,
    )
    run_count = repetitions if repetitions is not None else workload.repetitions
    if run_count < 1 or run_count > workload.max_repetitions:
        raise DomainError(
            ErrorCode.INVALID_ARGUMENT,
            "Repetition count is outside the approved budget",
        )
    selected = list(workload.splits[split])
    measured_cases = list(workload.cases)
    if repetitions is not None and repetitions < len(workload.splits[split]):
        measured_cases = list(workload.splits[split])
    elif repetitions is not None and repetitions > workload.repetitions:
        measured_cases = list(workload.cases)
    random.Random(workload.seed if seed is None else seed).shuffle(measured_cases)
    cases: list[tuple[WorkloadCase, bool, int]] = [
        (case, True, index % len(selected))
        for index, case in enumerate(
            [selected[index % len(selected)] for index in range(workload.warmups)]
        )
    ]
    cases.extend((case, False, block) for block, case in enumerate(measured_cases))
    samples: list[Sample] = []
    warnings: list[str] = []
    status: Literal["completed", "failed", "timeout", "cancelled"] = "completed"
    correctness_state: Literal["passed", "failed", "unknown"] = "passed"
    startup = setup = teardown = 0.0
    evaluator = create_evaluator(workload.evaluator, registry=metric_registry)
    exact_evaluator = isinstance(evaluator, ExactEvaluator)
    quality_values: list[tuple[Any, Any]] = []
    adapter_entered = False
    build_seconds: float | None = None
    build_provenance: dict[str, Any] | None = None
    terminal_error_code: str | None = None
    if adapter_factory is not None:
        adapter = adapter_factory(snapshot, workload.entrypoint, deadline, cancelled)
    else:
        adapter = _create_execution_adapter(
            snapshot,
            workload.execution,
            workload.entrypoint,
            deadline,
            cancelled,
        )
    started = time.monotonic()
    try:
        adapter_start = time.monotonic()
        adapter.__enter__()
        adapter_entered = True
        startup = time.monotonic() - adapter_start
        candidate_build_seconds = getattr(adapter, "build_seconds", None)
        if isinstance(candidate_build_seconds, (float, int)) and not isinstance(
            candidate_build_seconds, bool
        ):
            build_seconds = float(candidate_build_seconds)
        candidate_build_provenance = getattr(adapter, "build_provenance", None)
        if isinstance(candidate_build_provenance, dict):
            build_provenance = candidate_build_provenance
        for index, (case, warmup, block) in enumerate(cases):
            if cancelled():
                raise DomainError(ErrorCode.CANCELLED, "Benchmark cancelled")
            if time.monotonic() >= deadline:
                raise DomainError(ErrorCode.TIMEOUT, "Benchmark deadline exceeded")
            sample_start = time.perf_counter_ns()
            try:
                invocation = adapter.invoke(case.input_value)
                if exact_evaluator:
                    evaluated = evaluator.evaluate(case.expected, invocation.output)
                    sample_correct = evaluated.correct
                    reason = evaluated.reason
                else:
                    sample_correct = True
                    reason = None
                    if not warmup:
                        quality_values.append((case.expected, invocation.output))
                sample = Sample(
                    index,
                    case.case_id,
                    case.case_id,
                    case.pair_id,
                    block,
                    warmup,
                    "completed",
                    sample_correct,
                    invocation.output,
                    invocation.function_latency_ns,
                    invocation.process_latency_ns,
                    invocation.cpu_seconds,
                    invocation.peak_rss_bytes,
                    time.perf_counter_ns() - sample_start,
                    None,
                    reason,
                    case.work_units,
                )
                if not sample_correct:
                    correctness_state = "failed"
            except DomainError as exc:
                code = exc.code.value
                terminal_error_code = code
                status = (
                    "timeout"
                    if exc.code in {ErrorCode.TIMEOUT, ErrorCode.BUILD_TIMEOUT}
                    else ("cancelled" if exc.code is ErrorCode.CANCELLED else "failed")
                )
                correctness_state = "failed"
                sample = Sample(
                    index,
                    case.case_id,
                    case.case_id,
                    case.pair_id,
                    block,
                    warmup,
                    status,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    time.perf_counter_ns() - sample_start,
                    code,
                    str(exc),
                )
                samples.append(sample)
                break
            samples.append(sample)
    except DomainError as exc:
        terminal_error_code = exc.code.value
        candidate_build_seconds = getattr(adapter, "build_seconds", None)
        if isinstance(candidate_build_seconds, (float, int)) and not isinstance(
            candidate_build_seconds, bool
        ):
            build_seconds = float(candidate_build_seconds)
        candidate_build_provenance = getattr(adapter, "build_provenance", None)
        if isinstance(candidate_build_provenance, dict):
            build_provenance = candidate_build_provenance
        status = (
            "timeout"
            if exc.code in {ErrorCode.TIMEOUT, ErrorCode.BUILD_TIMEOUT}
            else ("cancelled" if exc.code is ErrorCode.CANCELLED else "failed")
        )
        correctness_state = "failed"
        warnings.append(str(exc))
    finally:
        if adapter_entered:
            close_started = time.monotonic()
            adapter.__exit__(None, None, None)
            teardown = time.monotonic() - close_started
        _ = started
    quality_metrics: list[tuple[str, float, str, int]] = []
    if status == "completed" and correctness_state == "passed" and not exact_evaluator:
        block_size = len(selected)
        if not block_size or len(quality_values) % block_size:
            correctness_state = "failed"
            warnings.append(
                "quality evaluation did not receive complete workload blocks"
            )
        else:
            for block_index, offset in enumerate(
                range(0, len(quality_values), block_size)
            ):
                group = quality_values[offset : offset + block_size]
                evaluated = evaluator.evaluate_many(
                    [expected for expected, _ in group],
                    [actual for _, actual in group],
                )
                if not evaluated.correct:
                    correctness_state = "failed"
                    warnings.append(evaluated.reason or "quality evaluation failed")
                    quality_metrics.clear()
                    break
                for metric, value in (evaluated.metrics or {}).items():
                    unit = (evaluated.metric_units or {}).get(metric)
                    if unit is None:
                        correctness_state = "failed"
                        warnings.append(f"quality metric {metric} has no unit")
                        quality_metrics.clear()
                        break
                    quality_metrics.append((metric, value, unit, block_index))
                if correctness_state == "failed":
                    break
    return BenchmarkResult(
        status,
        correctness_state,
        tuple(samples),
        tuple(warnings),
        startup,
        setup,
        teardown,
        tuple(quality_metrics),
        workload.throughput_unit,
        tuple(
            metric
            for metric in (
                "function_throughput_per_second",
                "process_throughput_per_second",
            )
            if metric in workload.metrics
        ),
        build_seconds,
        build_provenance,
        terminal_error_code,
    )
