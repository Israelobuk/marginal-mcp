"""Serial repeated benchmarks with correctness gating and retained failure records."""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from marginal.benchmark.evaluator import ExactEvaluator
from marginal.benchmark.python_adapter import PythonAdapter
from marginal.benchmark.workload import WorkloadCase, load_workload
from marginal.core.approval import ApprovedSnapshot
from marginal.errors import DomainError, ErrorCode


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


@dataclass(frozen=True, slots=True)
class BenchmarkResult:
    status: Literal["completed", "failed", "timeout", "cancelled"]
    correctness: Literal["passed", "failed", "unknown"]
    samples: tuple[Sample, ...]
    warnings: tuple[str, ...]
    startup_seconds: float
    setup_seconds: float
    teardown_seconds: float


def run_benchmark(
    snapshot: ApprovedSnapshot,
    *,
    split: str = "optimization",
    repetitions: int | None = None,
    seed: int | None = None,
    deadline: float,
    cancelled: Callable[[], bool] = lambda: False,
) -> BenchmarkResult:
    workload = load_workload(snapshot, split, repetitions=repetitions, seed=seed)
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
    evaluator = ExactEvaluator()
    adapter = PythonAdapter(snapshot, workload.entrypoint, deadline, cancelled)
    started = time.monotonic()
    try:
        adapter_start = time.monotonic()
        adapter.__enter__()
        startup = time.monotonic() - adapter_start
        for index, (case, warmup, block) in enumerate(cases):
            if cancelled():
                raise DomainError(ErrorCode.CANCELLED, "Benchmark cancelled")
            if time.monotonic() >= deadline:
                raise DomainError(ErrorCode.TIMEOUT, "Benchmark deadline exceeded")
            sample_start = time.perf_counter_ns()
            try:
                invocation = adapter.invoke(case.input_value)
                evaluated = evaluator.evaluate(case.expected, invocation.output)
                sample = Sample(
                    index,
                    case.case_id,
                    case.case_id,
                    case.case_id,
                    block,
                    warmup,
                    "completed",
                    evaluated.correct,
                    invocation.output,
                    invocation.function_latency_ns,
                    invocation.process_latency_ns,
                    invocation.cpu_seconds,
                    invocation.peak_rss_bytes,
                    time.perf_counter_ns() - sample_start,
                    None,
                    evaluated.reason,
                )
                if not evaluated.correct:
                    correctness_state = "failed"
            except DomainError as exc:
                code = exc.code.value
                status = (
                    "timeout"
                    if exc.code is ErrorCode.TIMEOUT
                    else ("cancelled" if exc.code is ErrorCode.CANCELLED else "failed")
                )
                correctness_state = "failed"
                sample = Sample(
                    index,
                    case.case_id,
                    case.case_id,
                    case.case_id,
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
        status = (
            "timeout"
            if exc.code is ErrorCode.TIMEOUT
            else ("cancelled" if exc.code is ErrorCode.CANCELLED else "failed")
        )
        correctness_state = "failed"
        warnings.append(str(exc))
    finally:
        if adapter._worker is not None:
            close_started = time.monotonic()
            adapter.__exit__(None, None, None)
            teardown = time.monotonic() - close_started
        else:
            adapter._remove_stage()
        _ = started
    return BenchmarkResult(
        status,
        correctness_state,
        tuple(samples),
        tuple(warnings),
        startup,
        setup,
        teardown,
    )
