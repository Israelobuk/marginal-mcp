"""Independent scoring helpers that never execute candidate implementations."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from marginal_evaluation.conditions import agent_visible_payload
from marginal_evaluation.v1 import (
    ConstraintOperator,
    EvaluationDataRef,
    EvaluationTask,
    HardConstraint,
    MetricDirection,
)

DataSplit = Literal["optimization", "holdout", "final"]


@dataclass(frozen=True, slots=True)
class ConstraintResult:
    metric: str
    operator: ConstraintOperator
    bound: float
    observed_value: float | None
    passed: bool | None
    unavailable_reason: str | None = None


@dataclass(frozen=True, slots=True)
class EvaluationScoringResult:
    """Scores from independent observations supplied by a trusted evaluator."""

    objective_improvements: Mapping[str, float | None]
    objective_unavailable_reasons: Mapping[str, str]
    constraints: tuple[ConstraintResult, ...]
    correctness_ratio: float | None
    correctness_passed: bool | None
    overall_feasible: bool | None
    unavailable_reasons: tuple[str, ...]


def load_evaluator_data(
    evaluator_root: str | Path,
    reference: EvaluationDataRef,
    *,
    max_bytes: int = 10_000_000,
) -> Any:
    """Read one evaluator-owned JSON file after path, symlink, and hash checks.

    This function returns data only to its trusted caller. Agent-facing exports
    should use :func:`agent_visible_export`, which omits every evaluator data
    reference and never includes loaded dataset content.
    """

    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
        raise ValueError("max_bytes must be a positive integer")
    root = Path(evaluator_root).absolute()
    if _is_link(root):
        raise ValueError("evaluator root must not be a symlink or junction")
    resolved_root = root.resolve(strict=True)
    if not resolved_root.is_dir():
        raise ValueError("evaluator root must be a directory")

    # The EvaluationDataRef contract already restricts this to a relative POSIX path.
    relative_parts = reference.path.split("/")
    current = resolved_root
    for part in relative_parts:
        current = current / part
        if _is_link(current):
            raise ValueError(
                "evaluator data path must not traverse a symlink or junction"
            )
    try:
        target = current.resolve(strict=True)
    except FileNotFoundError as exc:
        raise ValueError("evaluator data file does not exist") from exc
    if not target.is_relative_to(resolved_root):
        raise ValueError("evaluator data path escapes evaluator root")
    if not target.is_file():
        raise ValueError("evaluator data reference must resolve to a regular file")
    if target.stat().st_size > max_bytes:
        raise ValueError("evaluator data file exceeds the configured size limit")

    content = target.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    expected = reference.sha256.removeprefix("sha256:").lower()
    if digest != expected:
        raise ValueError("evaluator data file SHA-256 does not match its reference")
    try:
        return json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("evaluator data file must contain valid UTF-8 JSON") from exc


def agent_visible_export(task: EvaluationTask) -> dict[str, Any]:
    """Return task context without evaluator-owned paths, hashes, or policies."""
    return agent_visible_payload(task)


def score_observation(
    task: EvaluationTask,
    observed_metrics: Mapping[str, float],
    *,
    baseline_metrics: Mapping[str, float] | None = None,
    correctness_outcomes: Sequence[bool] | None = None,
) -> EvaluationScoringResult:
    """Score evaluator-measured metrics, constraints, and correctness.

    Positive objective improvements always mean better performance, regardless
    of whether the metric is minimized or maximized. Inputs are observations
    already produced by an independent evaluator; this code never imports,
    invokes, or inspects a candidate implementation.
    """

    _validate_metrics(observed_metrics, "observed_metrics")
    if baseline_metrics is not None:
        _validate_metrics(baseline_metrics, "baseline_metrics")
    if correctness_outcomes is not None and any(
        not isinstance(outcome, bool) for outcome in correctness_outcomes
    ):
        raise TypeError("correctness_outcomes must contain only booleans")

    improvements: dict[str, float | None] = {}
    objective_reasons: dict[str, str] = {}
    for objective in task.objective_metrics:
        candidate_value = observed_metrics.get(objective.name)
        baseline_value = (
            baseline_metrics.get(objective.name)
            if baseline_metrics is not None
            else None
        )
        if candidate_value is None:
            improvements[objective.name] = None
            objective_reasons[objective.name] = "independent observation is missing"
        elif baseline_value is None:
            improvements[objective.name] = None
            objective_reasons[objective.name] = (
                "baseline observation is missing"
                if baseline_metrics is not None
                else "baseline observations were not supplied"
            )
        else:
            raw_difference = candidate_value - baseline_value
            improvements[objective.name] = (
                -raw_difference
                if objective.direction == MetricDirection.MINIMIZE
                else raw_difference
            )

    constraints = tuple(
        _score_constraint(constraint, observed_metrics)
        for constraint in task.hard_constraints
    )
    if correctness_outcomes:
        correctness_ratio: float | None = sum(correctness_outcomes) / len(
            correctness_outcomes
        )
        correctness_passed: bool | None = all(correctness_outcomes)
    elif correctness_outcomes == ():
        correctness_ratio = None
        correctness_passed = None
    else:
        correctness_ratio = None
        correctness_passed = None

    unavailable: list[str] = []
    unavailable.extend(
        f"objective {metric}: {reason}" for metric, reason in objective_reasons.items()
    )
    unavailable.extend(
        f"constraint {item.metric}: {item.unavailable_reason}"
        for item in constraints
        if item.unavailable_reason is not None
    )
    if correctness_ratio is None:
        unavailable.append("correctness outcomes were not supplied")
    if any(item.passed is False for item in constraints) or correctness_passed is False:
        feasible: bool | None = False
    elif any(item.passed is None for item in constraints) or correctness_passed is None:
        feasible = None
    else:
        feasible = True

    return EvaluationScoringResult(
        objective_improvements=improvements,
        objective_unavailable_reasons=objective_reasons,
        constraints=constraints,
        correctness_ratio=correctness_ratio,
        correctness_passed=correctness_passed,
        overall_feasible=feasible,
        unavailable_reasons=tuple(unavailable),
    )


def _score_constraint(
    constraint: HardConstraint, observed_metrics: Mapping[str, float]
) -> ConstraintResult:
    value = observed_metrics.get(constraint.metric)
    if value is None:
        return ConstraintResult(
            constraint.metric,
            constraint.operator,
            constraint.bound,
            None,
            None,
            "independent observation is missing",
        )
    if constraint.operator == ConstraintOperator.LE:
        passed = value <= constraint.bound
    else:
        passed = value >= constraint.bound
    return ConstraintResult(
        constraint.metric,
        constraint.operator,
        constraint.bound,
        value,
        passed,
    )


def _validate_metrics(metrics: Mapping[str, float], name: str) -> None:
    for metric, value in metrics.items():
        if not isinstance(metric, str) or not metric:
            raise ValueError(f"{name} metric names must be non-empty strings")
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise ValueError(f"{name} values must be finite numbers")


def _is_link(path: Path) -> bool:
    is_junction = getattr(path, "is_junction", None)
    return path.is_symlink() or bool(is_junction and is_junction())
