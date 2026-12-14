from __future__ import annotations

from uuid import UUID

from marginal.optimization import (
    ConstraintStatus,
    classify_constraints,
    marginal_delta,
    pareto_frontier,
)
from marginal.schemas import (
    AggregateMetric,
    BenchmarkResult,
    Candidate,
    Constraint,
    ConstraintOperator,
    CorrectnessStatus,
    Direction,
    Objective,
)


def aggregate(
    metric: str,
    value: float,
    unit: str = "ms",
    *,
    interval: tuple[float, float] | None = None,
    sample_count: int = 10,
    expected_sample_count: int | None = None,
) -> AggregateMetric:
    lower, upper = interval if interval is not None else (None, None)
    data = {
        "metric": metric,
        "unit": unit,
        "estimate": value,
        "sample_count": sample_count,
        "expected_sample_count": expected_sample_count,
        "lower_bound": lower,
        "upper_bound": upper,
        "confidence_level": 0.95 if interval is not None else None,
        "method": "test",
    }
    return AggregateMetric(**data)


def candidate(number: int) -> Candidate:
    candidate_id = UUID(int=number)
    return Candidate(
        id=candidate_id,
        session_id=UUID(int=100),
        implementation_ref=f"candidate-{number}",
        language="python",
        content_hash=f"{number:064x}",
    )


def result(
    number: int,
    *metrics: AggregateMetric,
    correctness: CorrectnessStatus = CorrectnessStatus.PASSED,
) -> BenchmarkResult:
    return BenchmarkResult(
        experiment_id=UUID(int=number + 200), correctness=correctness, metrics=metrics
    )


def test_constraints_use_conservative_intervals_for_both_directions() -> None:
    constraints = (
        Constraint(
            metric="latency", unit="ms", operator=ConstraintOperator.LE, bound=10.0
        ),
        Constraint(
            metric="quality", unit="score", operator=ConstraintOperator.GE, bound=0.9
        ),
    )
    assessments = classify_constraints(
        constraints,
        {
            "latency": aggregate("latency", 8, interval=(7, 9)),
            "quality": aggregate("quality", 0.92, "score", interval=(0.91, 0.95)),
        },
    )
    assert [item.status for item in assessments] == [ConstraintStatus.FEASIBLE] * 2


def test_interval_overlap_and_missing_interval_are_indeterminate() -> None:
    constraint = Constraint(
        metric="latency", unit="ms", operator=ConstraintOperator.LE, bound=10.0
    )
    overlapping = classify_constraints(
        (constraint,), {"latency": aggregate("latency", 9, interval=(8, 11))}
    )[0]
    missing = classify_constraints((constraint,), {"latency": aggregate("latency", 1)})[
        0
    ]
    absent = classify_constraints((constraint,), {})[0]
    assert overlapping.status == ConstraintStatus.INDETERMINATE
    assert missing.status == ConstraintStatus.INDETERMINATE
    assert absent.status == ConstraintStatus.INDETERMINATE


def test_infeasible_and_exact_deterministic_metrics() -> None:
    upper = Constraint(
        metric="latency", unit="ms", operator=ConstraintOperator.LE, bound=10.0
    )
    lower = Constraint(
        metric="quality", unit="score", operator=ConstraintOperator.GE, bound=0.9
    )
    outcomes = classify_constraints(
        (upper, lower),
        {
            "latency": aggregate("latency", 13, interval=(11, 14)),
            "quality": aggregate("quality", 0.92, "score"),
        },
        exact_metrics={"quality"},
    )
    assert outcomes[0].status == ConstraintStatus.INFEASIBLE
    assert outcomes[1].status == ConstraintStatus.FEASIBLE


def test_constraints_require_compatible_units_and_pass_correctness() -> None:
    constraint = Constraint(
        metric="latency", unit="ms", operator=ConstraintOperator.LE, bound=10.0
    )
    metric = aggregate("latency", 2, "seconds", interval=(1, 3))
    assert (
        classify_constraints((constraint,), {"latency": metric})[0].status
        == ConstraintStatus.INDETERMINATE
    )
    assert (
        classify_constraints(
            (constraint,), {"latency": metric}, correctness=CorrectnessStatus.FAILED
        )[0].status
        == ConstraintStatus.INFEASIBLE
    )
    assert (
        classify_constraints(
            (constraint,), {"latency": metric}, correctness=CorrectnessStatus.UNKNOWN
        )[0].status
        == ConstraintStatus.INDETERMINATE
    )


def test_pareto_handles_mixed_directions_and_preserves_ties_deterministically() -> None:
    candidates = [candidate(3), candidate(1), candidate(2), candidate(4)]
    objectives = (
        Objective(metric="latency", unit="ms", direction=Direction.MINIMIZE),
        Objective(metric="quality", unit="score", direction=Direction.MAXIMIZE),
    )
    results = {
        UUID(int=1): result(
            1, aggregate("latency", 5), aggregate("quality", 0.9, "score")
        ),
        UUID(int=2): result(
            2, aggregate("latency", 4), aggregate("quality", 0.8, "score")
        ),
        UUID(int=3): result(
            3, aggregate("latency", 5), aggregate("quality", 0.9, "score")
        ),
        UUID(int=4): result(
            4, aggregate("latency", 7), aggregate("quality", 0.7, "score")
        ),
    }
    frontier = pareto_frontier(candidates, objectives, results)
    assert [item.id for item in frontier.frontier] == [
        UUID(int=1),
        UUID(int=2),
        UUID(int=3),
    ]
    assert frontier.excluded == ()


def test_pareto_excludes_missing_incompatible_and_incorrect_results_with_reasons() -> (
    None
):
    objectives = (Objective(metric="latency", unit="ms", direction=Direction.MINIMIZE),)
    candidates = [candidate(1), candidate(2), candidate(3), candidate(4), candidate(5)]
    results = {
        UUID(int=1): result(1, aggregate("latency", 1, "seconds")),
        UUID(int=2): result(2, correctness=CorrectnessStatus.FAILED),
        UUID(int=3): result(3),
        UUID(int=5): result(
            5,
            aggregate("latency", 2, sample_count=7, expected_sample_count=8),
        ),
    }
    frontier = pareto_frontier(candidates, objectives, results)
    assert frontier.frontier == ()
    by_id = {item.candidate_id: item.reasons for item in frontier.excluded}
    assert "incompatible unit" in by_id[UUID(int=1)][0]
    assert "correctness is failed" in by_id[UUID(int=2)][0]
    assert "missing" in by_id[UUID(int=3)][0]
    assert "result is missing" in by_id[UUID(int=4)][0]
    assert "incomplete evidence (7 of 8 expected samples)" in by_id[UUID(int=5)][0]


def test_pareto_single_and_empty_sets() -> None:
    objectives = (Objective(metric="latency", unit="ms", direction=Direction.MINIMIZE),)
    only = candidate(1)
    assert pareto_frontier([], objectives, {}).frontier == ()
    assert pareto_frontier(
        [only], objectives, {only.id: result(1, aggregate("latency", 1))}
    ).frontier == (only,)


def test_marginal_delta_includes_units_and_zero_denominator_is_undefined() -> None:
    delta = marginal_delta(
        baseline_quality=0.8,
        candidate_quality=0.9,
        quality_unit="score",
        baseline_resource=5,
        candidate_resource=7,
        resource_unit="ms",
    )
    assert abs(delta.quality_delta - 0.1) < 1e-12
    assert delta.resource_delta == 2
    assert delta.quality_per_resource is not None
    assert delta.ratio_unit == "score/ms"

    no_resource_change = marginal_delta(
        baseline_quality=0.8,
        candidate_quality=0.9,
        quality_unit="score",
        baseline_resource=5,
        candidate_resource=5,
        resource_unit="ms",
    )
    assert no_resource_change.quality_per_resource is None
    assert no_resource_change.ratio_unit is None
