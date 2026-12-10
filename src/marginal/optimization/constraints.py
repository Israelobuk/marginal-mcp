"""Conservative feasibility classification for measured constraints."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from marginal.schemas import (
    AggregateMetric,
    Constraint,
    ConstraintOperator,
    CorrectnessStatus,
)


class ConstraintStatus(StrEnum):
    FEASIBLE = "feasible"
    INFEASIBLE = "infeasible"
    INDETERMINATE = "indeterminate"


@dataclass(frozen=True, slots=True)
class ConstraintAssessment:
    metric: str
    operator: ConstraintOperator
    bound: float
    unit: str
    status: ConstraintStatus
    reason: str


def classify_constraints(
    constraints: Sequence[Constraint],
    metrics: Mapping[str, AggregateMetric],
    *,
    exact_metrics: Collection[str] = (),
    correctness: CorrectnessStatus | None = None,
) -> tuple[ConstraintAssessment, ...]:
    """Classify each constraint, requiring interval evidence unless explicitly exact.

    A mismatch in units, absent metric, or missing interval yields indeterminate.
    A failed correctness result makes all constraints infeasible; unknown correctness
    makes them indeterminate. ``exact_metrics`` is an explicit caller assertion that
    point values for those metric names are deterministic.
    """
    outcomes: list[ConstraintAssessment] = []
    for constraint in constraints:
        metric = metrics.get(constraint.metric)
        status = ConstraintStatus.INDETERMINATE
        reason = "required metric is missing"

        if correctness == CorrectnessStatus.FAILED:
            status, reason = ConstraintStatus.INFEASIBLE, "correctness check failed"
        elif correctness == CorrectnessStatus.UNKNOWN:
            status, reason = ConstraintStatus.INDETERMINATE, "correctness is unknown"
        elif metric is not None and metric.unit != constraint.unit:
            status, reason = (
                ConstraintStatus.INDETERMINATE,
                (
                    f"incompatible units: expected {constraint.unit!r}, got {metric.unit!r}"
                ),
            )
        elif (
            metric is not None
            and metric.lower_bound is not None
            and metric.upper_bound is not None
        ):
            if constraint.operator == ConstraintOperator.LE:
                if metric.upper_bound <= constraint.bound:
                    status, reason = (
                        ConstraintStatus.FEASIBLE,
                        "interval is within upper bound",
                    )
                elif metric.lower_bound > constraint.bound:
                    status, reason = (
                        ConstraintStatus.INFEASIBLE,
                        "interval exceeds upper bound",
                    )
                else:
                    status, reason = (
                        ConstraintStatus.INDETERMINATE,
                        "interval overlaps upper bound",
                    )
            else:
                if metric.lower_bound >= constraint.bound:
                    status, reason = (
                        ConstraintStatus.FEASIBLE,
                        "interval is within lower bound",
                    )
                elif metric.upper_bound < constraint.bound:
                    status, reason = (
                        ConstraintStatus.INFEASIBLE,
                        "interval is below lower bound",
                    )
                else:
                    status, reason = (
                        ConstraintStatus.INDETERMINATE,
                        "interval overlaps lower bound",
                    )
        elif metric is not None and constraint.metric in exact_metrics:
            if constraint.operator == ConstraintOperator.LE:
                passed = metric.estimate <= constraint.bound
            else:
                passed = metric.estimate >= constraint.bound
            status = (
                ConstraintStatus.FEASIBLE if passed else ConstraintStatus.INFEASIBLE
            )
            reason = (
                "exact deterministic value satisfies bound"
                if passed
                else "exact deterministic value violates bound"
            )
        elif metric is not None:
            reason = "required uncertainty interval is missing"

        outcomes.append(
            ConstraintAssessment(
                metric=constraint.metric,
                operator=constraint.operator,
                bound=constraint.bound,
                unit=constraint.unit,
                status=status,
                reason=reason,
            )
        )
    return tuple(outcomes)
