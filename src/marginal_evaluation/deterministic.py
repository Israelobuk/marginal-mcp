"""Deterministic Condition C search over trusted, finite strategies.

Only built-in Python functions in this module are eligible strategies. The
adapter reads hash-checked optimization data, never imports task files, and
does not execute candidate artifacts or provider/agent code.
"""

from __future__ import annotations

import hashlib
import inspect
import math
import time
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from marginal_evaluation.provenance import canonical_fingerprint
from marginal_evaluation.scoring import (
    EvaluationScoringResult,
    load_evaluator_data,
    score_observation,
)
from marginal_evaluation.v1 import (
    ComputationalCategory,
    ConditionArm,
    EvaluationDataRef,
    EvaluationManifest,
    EvaluationResult,
    EvaluationTask,
    ExperimentalCondition,
    IndependentScore,
    Trial,
    TrialStatus,
)

_RUBRIC_VERSION = "condition-c-objectives-v1"
_REPETITIONS_PER_CASE = 3
_TASK_DATA_DIRS = {
    ComputationalCategory.ALGORITHMS: "algorithms",
    ComputationalCategory.ML_INFERENCE: "ml_inference",
    ComputationalCategory.DATABASES: "databases",
    ComputationalCategory.NUMERICAL: "numerical_computation",
    ComputationalCategory.CONCURRENCY: "concurrent_workloads",
    ComputationalCategory.DATA_PROCESSING: "data_processing",
}


@dataclass(frozen=True, slots=True)
class ApprovedCandidate:
    """A named, module-owned callable included in a finite approved set."""

    candidate_id: str
    category: ComputationalCategory
    behavior: Callable[[Mapping[str, Any]], Any]


@dataclass(frozen=True, slots=True)
class _CandidateRun:
    candidate: ApprovedCandidate
    status: TrialStatus
    started_at: datetime
    duration_seconds: float
    metrics: Mapping[str, float]
    correctness_outcomes: tuple[bool, ...]
    failure_reason: str | None


def _range_scan(data: Mapping[str, Any]) -> Any:
    values = data["values"]
    return [
        sum(1 for value in values if low <= value <= high)
        for low, high in data["ranges"]
    ]


def _range_sorted(data: Mapping[str, Any]) -> Any:
    values = sorted(data["values"])
    return [
        bisect_right(values, high) - bisect_left(values, low)
        for low, high in data["ranges"]
    ]


def _classifier_loop(data: Mapping[str, Any]) -> Any:
    weights, bias = data["weights"], data["bias"]
    return [
        int(sum(w * x for w, x in zip(weights, row)) + bias >= 0.0)
        for row in data["rows"]
    ]


def _classifier_prepared(data: Mapping[str, Any]) -> Any:
    weights, bias = tuple(data["weights"]), data["bias"]
    return [
        int(math.fsum(w * x for w, x in zip(weights, row)) + bias >= 0.0)
        for row in data["rows"]
    ]


def _database_scan(data: Mapping[str, Any]) -> Any:
    rows = data["rows"]
    return [
        [region, sum(amount for row_region, amount in rows if row_region == region)]
        for region in data["regions"]
    ]


def _database_group(data: Mapping[str, Any]) -> Any:
    totals: dict[str, int] = defaultdict(int)
    for region, amount in data["rows"]:
        totals[region] += amount
    return [[region, totals[region]] for region in data["regions"]]


def _dot_sum(data: Mapping[str, Any]) -> Any:
    return sum(left * right for left, right in zip(data["left"], data["right"]))


def _dot_fsum(data: Mapping[str, Any]) -> Any:
    return math.fsum(left * right for left, right in zip(data["left"], data["right"]))


def _shards_serial(data: Mapping[str, Any]) -> Any:
    return [sum(shard) for shard in data["shards"]]


def _shards_threaded(data: Mapping[str, Any]) -> Any:
    shards = data["shards"]
    with ThreadPoolExecutor(max_workers=min(4, max(1, len(shards)))) as pool:
        return list(pool.map(sum, shards))


def _events_scan(data: Mapping[str, Any]) -> Any:
    totals: dict[str, int] = {}
    for row in data["records"]:
        if row["active"] and row["kind"] == data["kind"]:
            group = row["group"]
            totals[group] = totals.get(group, 0) + row["value"]
    return [[group, totals[group]] for group in sorted(totals)]


def _events_group(data: Mapping[str, Any]) -> Any:
    totals: dict[str, int] = defaultdict(int)
    kind = data["kind"]
    for row in data["records"]:
        if row["active"] and row["kind"] == kind:
            totals[row["group"]] += row["value"]
    return [[group, amount] for group, amount in sorted(totals.items())]


APPROVED_CANDIDATES: tuple[ApprovedCandidate, ...] = (
    ApprovedCandidate("algorithms.scan", ComputationalCategory.ALGORITHMS, _range_scan),
    ApprovedCandidate(
        "algorithms.sorted", ComputationalCategory.ALGORITHMS, _range_sorted
    ),
    ApprovedCandidate(
        "ml_inference.loop", ComputationalCategory.ML_INFERENCE, _classifier_loop
    ),
    ApprovedCandidate(
        "ml_inference.fsum", ComputationalCategory.ML_INFERENCE, _classifier_prepared
    ),
    ApprovedCandidate(
        "databases.scan", ComputationalCategory.DATABASES, _database_scan
    ),
    ApprovedCandidate(
        "databases.group", ComputationalCategory.DATABASES, _database_group
    ),
    ApprovedCandidate("numerical.sum", ComputationalCategory.NUMERICAL, _dot_sum),
    ApprovedCandidate("numerical.fsum", ComputationalCategory.NUMERICAL, _dot_fsum),
    ApprovedCandidate(
        "concurrency.serial", ComputationalCategory.CONCURRENCY, _shards_serial
    ),
    ApprovedCandidate(
        "concurrency.threaded", ComputationalCategory.CONCURRENCY, _shards_threaded
    ),
    ApprovedCandidate(
        "data_processing.scan", ComputationalCategory.DATA_PROCESSING, _events_scan
    ),
    ApprovedCandidate(
        "data_processing.group", ComputationalCategory.DATA_PROCESSING, _events_group
    ),
)
_CANDIDATES_BY_ID = {
    candidate.candidate_id: candidate for candidate in APPROVED_CANDIDATES
}
_CANDIDATES_BY_CATEGORY: dict[ComputationalCategory, tuple[ApprovedCandidate, ...]] = {
    category: tuple(
        candidate for candidate in APPROVED_CANDIDATES if candidate.category == category
    )
    for category in ComputationalCategory
}


def strategy_fingerprint(candidate_ids: Sequence[str] | None = None) -> str:
    """Fingerprint approved callable sources and the selected finite candidate set."""

    selected = (
        tuple(candidate_ids)
        if candidate_ids is not None
        else tuple(candidate.candidate_id for candidate in APPROVED_CANDIDATES)
    )
    if not selected or len(selected) != len(set(selected)):
        raise ValueError("candidate ids must be a non-empty unique sequence")
    payload: list[dict[str, str]] = []
    for candidate_id in selected:
        candidate = _CANDIDATES_BY_ID.get(candidate_id)
        if candidate is None:
            raise ValueError(f"candidate {candidate_id!r} is not in the approved set")
        source = inspect.getsource(candidate.behavior)
        payload.append(
            {
                "candidate_id": candidate.candidate_id,
                "category": candidate.category.value,
                "behavior_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
            }
        )
    module_fingerprint = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    return canonical_fingerprint(
        {
            "adapter": "condition-c-v2",
            "implementation_sha256": module_fingerprint,
            "measurement_protocol": {
                "repetitions_per_case": _REPETITIONS_PER_CASE,
                "wall_timer": "perf_counter_ns",
                "cpu_timer": "process_time_ns",
                "reference": "first trusted candidate in category order",
            },
            "candidates": payload,
        }
    )


def candidates_for_task(task: EvaluationTask) -> tuple[ApprovedCandidate, ...]:
    """Return the task category's complete fixed candidate set."""

    candidates = _CANDIDATES_BY_CATEGORY[task.computational_category]
    if len(candidates) > task.budget.max_trials:
        raise ValueError(
            "approved Condition C candidate set exceeds the task trial budget"
        )
    return candidates


def run_condition_c(
    manifest: EvaluationManifest,
    condition: ExperimentalCondition,
    evaluator_root: str | Path,
    *,
    task_ids: Sequence[UUID] | None = None,
    candidate_ids: Sequence[str] | None = None,
) -> tuple[EvaluationResult, ...]:
    """Search the approved finite set and return auditable Condition C evidence.

    Only the hash-checked optimization split is loaded. Holdout/final data and
    source files are never opened. Declared objectives are measured over fixed
    per-case repeats with wall and process CPU clocks; unmeasured values remain
    explicitly unavailable.
    """

    if (
        condition.arm != ConditionArm.C
        or condition.agent.agent_kind != "deterministic_baseline"
    ):
        raise ValueError("deterministic adapter requires Condition C")
    selected_ids = (
        tuple(candidate_ids)
        if candidate_ids is not None
        else tuple(candidate.candidate_id for candidate in APPROVED_CANDIDATES)
    )
    fingerprint = strategy_fingerprint(selected_ids)
    if condition.agent.implementation_fingerprint != fingerprint:
        raise ValueError(
            "Condition C implementation fingerprint does not match the approved strategy"
        )
    requested = set(task_ids) if task_ids is not None else None
    unknown = (
        requested - {task.task_id for task in manifest.tasks}
        if requested is not None
        else set()
    )
    if unknown:
        raise ValueError("requested task ids are not part of this evaluation manifest")
    selected_category_set = {
        _CANDIDATES_BY_ID[candidate_id].category for candidate_id in selected_ids
    }
    for category in selected_category_set:
        reference_id = _CANDIDATES_BY_CATEGORY[category][0].candidate_id
        if reference_id not in selected_ids:
            raise ValueError(
                f"approved candidate set must include reference {reference_id!r}"
            )
    planned_count = sum(
        1
        for task in manifest.tasks
        if requested is None or task.task_id in requested
        for candidate_id in selected_ids
        if _CANDIDATES_BY_ID[candidate_id].category == task.computational_category
    )
    if planned_count > condition.budget.max_trials:
        raise ValueError("approved Condition C plan exceeds the condition trial budget")
    results: list[EvaluationResult] = []
    for task in manifest.tasks:
        if requested is not None and task.task_id not in requested:
            continue
        candidates = tuple(
            _CANDIDATES_BY_ID[candidate_id]
            for candidate_id in selected_ids
            if _CANDIDATES_BY_ID[candidate_id].category == task.computational_category
        )
        if not candidates:
            continue
        if len(candidates) > task.budget.max_trials:
            raise ValueError("approved candidate set exceeds the task trial budget")
        results.append(
            _evaluate_task(
                manifest, condition, task, candidates, evaluator_root, fingerprint
            )
        )
    return tuple(results)


def _evaluate_task(
    manifest: EvaluationManifest,
    condition: ExperimentalCondition,
    task: EvaluationTask,
    candidates: tuple[ApprovedCandidate, ...],
    evaluator_root: str | Path,
    strategy_hash: str,
) -> EvaluationResult:
    try:
        source_ref = task.optimization_dataset_ref
        evaluator_ref = EvaluationDataRef(
            path=(f"{_TASK_DATA_DIRS[task.computational_category]}/{source_ref.path}"),
            sha256=source_ref.sha256,
            score_policy=source_ref.score_policy,
        )
        cases = load_evaluator_data(evaluator_root, evaluator_ref)
        if not isinstance(cases, list) or not cases:
            raise ValueError("optimization data must be a non-empty case list")
        if any(
            not isinstance(case, dict) or "input" not in case or "expected" not in case
            for case in cases
        ):
            raise ValueError(
                "optimization cases must contain input and expected values"
            )
        data_error: str | None = None
    except (OSError, ValueError) as exc:
        cases = []
        data_error = f"optimization data unavailable: {type(exc).__name__}: {exc}"[:500]
    runs = tuple(
        _measure_candidate(candidate, cases, task, condition, data_error)
        for candidate in candidates
    )
    reference_candidate_id = _CANDIDATES_BY_CATEGORY[task.computational_category][
        0
    ].candidate_id
    reference_run = next(
        (run for run in runs if run.candidate.candidate_id == reference_candidate_id),
        None,
    )
    reference_metrics = reference_run.metrics if reference_run is not None else None

    trials: list[Trial] = []
    scores: list[IndependentScore] = []
    for run in runs:
        candidate = run.candidate
        trial_id = uuid4()
        trial_seed = task.seed
        baseline_metrics = reference_metrics if reference_metrics is not None else None
        scored = score_observation(
            task,
            run.metrics,
            baseline_metrics=baseline_metrics,
            correctness_outcomes=run.correctness_outcomes,
        )
        unavailable_metrics = _unavailable_metrics(scored)
        objective_improvements = {
            name: value
            for name, value in scored.objective_improvements.items()
            if value is not None
        }
        score_value = (
            scored.correctness_ratio if scored.correctness_ratio is not None else 0.0
        )
        reference_note = (
            f"Reference values use {reference_candidate_id}. "
            if reference_metrics is not None
            else f"Reference candidate {reference_candidate_id} is absent or unavailable. "
        )
        rationale = (
            f"Approved trusted strategy {candidate.candidate_id}; fixed protocol: "
            f"{_REPETITIONS_PER_CASE} repetitions per optimization case, no warmup. "
            f"Metrics are local function-call observations and do not establish an "
            f"advantage over A/B agent or Marginal trials. {reference_note}"
            + (
                f" Evaluation failure preserved: {run.failure_reason}"
                if run.failure_reason
                else ""
            )
        )[:4000]
        provenance = canonical_fingerprint(
            {
                "adapter": "condition-c-v2",
                "strategy_fingerprint": strategy_hash,
                "candidate_id": candidate.candidate_id,
                "manifest_fingerprint": manifest.manifest_fingerprint,
                "task_fingerprint": task.provenance.task_fingerprint,
                "dataset_sha256": task.optimization_dataset_ref.sha256,
                "seed": trial_seed,
                "repetitions_per_case": _REPETITIONS_PER_CASE,
                "status": run.status.value,
                "metrics": dict(run.metrics),
                "failure_reason": run.failure_reason,
            }
        )
        trials.append(
            Trial(
                trial_id=trial_id,
                task_id=task.task_id,
                task_fingerprint=task.provenance.task_fingerprint,
                manifest_fingerprint=manifest.manifest_fingerprint,
                condition_id=condition.condition_id,
                arm=ConditionArm.C,
                seed=trial_seed,
                status=run.status,
                started_at=run.started_at,
                duration_seconds=run.duration_seconds,
                input_tokens=0,
                output_tokens=0,
                cost_usd=0.0,
                artifact_ids=(),
                provenance_fingerprint=provenance,
            )
        )
        scores.append(
            IndependentScore(
                score_id=uuid4(),
                trial_id=trial_id,
                evaluator_id=f"marginal.condition-c:{candidate.candidate_id}",
                rubric_version=_RUBRIC_VERSION,
                score=score_value,
                passed=scored.overall_feasible is True,
                blinded=True,
                rationale=rationale,
                metric_values=dict(run.metrics),
                baseline_metric_values=dict(baseline_metrics or {}),
                objective_improvements=objective_improvements,
                unavailable_metrics=unavailable_metrics,
                scored_at=datetime.now(UTC),
            )
        )
    return EvaluationResult(
        result_id=uuid4(),
        task_id=task.task_id,
        task_fingerprint=task.provenance.task_fingerprint,
        manifest_fingerprint=manifest.manifest_fingerprint,
        condition_id=condition.condition_id,
        arm=ConditionArm.C,
        trials=tuple(trials),
        scores=tuple(scores),
    )


def _measure_candidate(
    candidate: ApprovedCandidate,
    cases: list[Any],
    task: EvaluationTask,
    condition: ExperimentalCondition,
    data_error: str | None,
) -> _CandidateRun:
    started_at = datetime.now(UTC)
    trial_start = time.perf_counter()
    trial_budget_seconds = min(
        task.budget.max_runtime_seconds, condition.budget.max_runtime_seconds
    )
    planned_calls = len(cases) * _REPETITIONS_PER_CASE
    outcomes: list[bool] = []
    call_wall_ns = 0
    call_cpu_ns = 0
    calls_started = 0
    successful_calls = 0
    failures = 0
    absolute_errors: list[float] = []
    failure_reason = data_error
    timed_out = False

    if data_error is None:
        stop = False
        for case in cases:
            for _ in range(_REPETITIONS_PER_CASE):
                if time.perf_counter() - trial_start >= trial_budget_seconds:
                    timed_out = True
                    failure_reason = (
                        "trusted deterministic evaluation exceeded its declared "
                        "per-trial runtime budget"
                    )
                    stop = True
                    break
                calls_started += 1
                wall_start = time.perf_counter_ns()
                cpu_start = time.process_time_ns()
                try:
                    observed = candidate.behavior(case["input"])
                except Exception as exc:  # noqa: BLE001 - retain strategy failures as evidence.
                    call_wall_ns += max(0, time.perf_counter_ns() - wall_start)
                    call_cpu_ns += max(0, time.process_time_ns() - cpu_start)
                    failures += 1
                    outcomes.append(False)
                    failure_reason = (
                        f"trusted strategy failed: {type(exc).__name__}: {exc}"[:500]
                    )
                    continue
                call_wall_ns += max(0, time.perf_counter_ns() - wall_start)
                call_cpu_ns += max(0, time.process_time_ns() - cpu_start)
                matches = _equivalent(
                    observed,
                    case["expected"],
                    numerical=task.computational_category
                    == ComputationalCategory.NUMERICAL,
                )
                outcomes.append(matches)
                successful_calls += 1
                if task.computational_category == ComputationalCategory.NUMERICAL:
                    error = _absolute_error(observed, case["expected"])
                    if error is not None:
                        absolute_errors.append(error)
            if stop:
                break

    unattempted = planned_calls - calls_started
    if unattempted:
        outcomes.extend(False for _ in range(unattempted))
        failures += unattempted
    duration_seconds = max(0.0, time.perf_counter() - trial_start)
    if data_error is not None:
        status = TrialStatus.FAILED
    elif timed_out or duration_seconds > trial_budget_seconds:
        status = TrialStatus.TIMED_OUT
    elif failures > 0:
        status = TrialStatus.FAILED
    else:
        status = TrialStatus.COMPLETED
    metrics = _measured_metrics(
        task,
        outcomes=outcomes,
        planned_calls=planned_calls,
        calls_started=calls_started,
        successful_calls=successful_calls,
        failures=failures,
        call_wall_ns=call_wall_ns,
        call_cpu_ns=call_cpu_ns,
        absolute_errors=absolute_errors,
    )
    if data_error is not None:
        failure_reason = data_error
    return _CandidateRun(
        candidate=candidate,
        status=status,
        started_at=started_at,
        duration_seconds=duration_seconds,
        metrics=metrics,
        correctness_outcomes=tuple(outcomes),
        failure_reason=failure_reason,
    )


def _measured_metrics(
    task: EvaluationTask,
    *,
    outcomes: Sequence[bool],
    planned_calls: int,
    calls_started: int,
    successful_calls: int,
    failures: int,
    call_wall_ns: int,
    call_cpu_ns: int,
    absolute_errors: Sequence[float],
) -> dict[str, float]:
    requested = {metric.name for metric in task.objective_metrics}
    requested.update(constraint.metric for constraint in task.hard_constraints)
    metrics: dict[str, float] = {}
    accuracy = sum(outcomes) / len(outcomes) if outcomes else None
    for name in ("correctness_ratio", "accuracy"):
        if name in requested and accuracy is not None:
            metrics[name] = accuracy
    if "absolute_error" in requested and absolute_errors:
        metrics["absolute_error"] = max(absolute_errors)
    if call_wall_ns > 0 and calls_started > 0:
        runtime_seconds = call_wall_ns / 1_000_000_000
        if "latency_ms" in requested:
            metrics["latency_ms"] = runtime_seconds * 1000 / calls_started
        if "runtime_seconds" in requested:
            metrics["runtime_seconds"] = runtime_seconds
        if "throughput" in requested:
            metrics["throughput"] = successful_calls / runtime_seconds
    if "cpu_seconds" in requested and calls_started > 0:
        metrics["cpu_seconds"] = call_cpu_ns / 1_000_000_000
    if "failure_rate" in requested and planned_calls > 0:
        metrics["failure_rate"] = failures / planned_calls
    return metrics


def _unavailable_metrics(scoring: EvaluationScoringResult) -> dict[str, str]:
    unavailable = dict(scoring.objective_unavailable_reasons)
    unavailable.update(
        {
            constraint.metric: constraint.unavailable_reason
            for constraint in scoring.constraints
            if constraint.unavailable_reason is not None
        }
    )
    return unavailable


def _equivalent(actual: Any, expected: Any, *, numerical: bool = False) -> bool:
    if isinstance(expected, bool):
        return isinstance(actual, bool) and actual is expected
    if numerical and isinstance(expected, (int, float)):
        return (
            isinstance(actual, (int, float))
            and not isinstance(actual, bool)
            and math.isclose(float(actual), float(expected), rel_tol=0.0, abs_tol=1e-9)
        )
    if isinstance(expected, list):
        return (
            isinstance(actual, list)
            and len(actual) == len(expected)
            and all(
                _equivalent(left, right, numerical=numerical)
                for left, right in zip(actual, expected)
            )
        )
    if isinstance(expected, dict):
        return (
            isinstance(actual, dict)
            and actual.keys() == expected.keys()
            and all(
                _equivalent(actual[key], expected[key], numerical=numerical)
                for key in expected
            )
        )
    return type(actual) is type(expected) and actual == expected


def _absolute_error(actual: Any, expected: Any) -> float | None:
    if isinstance(expected, bool):
        return None
    if isinstance(expected, (int, float)):
        if (
            isinstance(actual, bool)
            or not isinstance(actual, (int, float))
            or not math.isfinite(float(actual))
            or not math.isfinite(float(expected))
        ):
            return None
        return abs(float(actual) - float(expected))
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return None
        errors = [_absolute_error(left, right) for left, right in zip(actual, expected)]
        measured = [error for error in errors if error is not None]
        return max(measured) if errors and len(measured) == len(errors) else None
    if isinstance(expected, dict):
        if not isinstance(actual, dict) or actual.keys() != expected.keys():
            return None
        errors = [_absolute_error(actual[key], expected[key]) for key in expected]
        measured = [error for error in errors if error is not None]
        return max(measured) if errors and len(measured) == len(errors) else None
    return None
