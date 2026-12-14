"""Exact finite-set Pareto frontier over compatible measured objectives."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from marginal.schemas import (
    BenchmarkResult,
    Candidate,
    CorrectnessStatus,
    Direction,
    Objective,
)


@dataclass(frozen=True, slots=True)
class ExcludedCandidate:
    candidate_id: UUID
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ParetoResult:
    frontier: tuple[Candidate, ...]
    excluded: tuple[ExcludedCandidate, ...]


def pareto_frontier(
    candidates: Sequence[Candidate],
    objectives: Sequence[Objective],
    results: Mapping[UUID, BenchmarkResult],
) -> ParetoResult:
    """Return point-estimate frontier and exclusions in deterministic ID order.

    The algorithm compares every eligible pair across every objective (O(n²m)).
    Tied points are retained. Objective directions are handled independently and
    units are checked exactly; this is an estimated, not statistically proven,
    frontier.
    """
    if not objectives:
        raise ValueError("at least one objective is required")
    ids = [candidate.id for candidate in candidates]
    if len(ids) != len(set(ids)):
        raise ValueError("candidate IDs must be unique")

    eligible: list[tuple[Candidate, tuple[float, ...]]] = []
    excluded: list[ExcludedCandidate] = []
    for candidate in candidates:
        result = results.get(candidate.id)
        reasons: list[str] = []
        if result is None:
            reasons.append("benchmark result is missing")
        elif result.correctness != CorrectnessStatus.PASSED:
            reasons.append(f"correctness is {result.correctness.value}")

        metric_map = (
            {}
            if result is None
            else {metric.metric: metric for metric in result.metrics}
        )
        values: list[float] = []
        if not reasons:
            for objective in objectives:
                metric = metric_map.get(objective.metric)
                if metric is None:
                    reasons.append(f"objective metric {objective.metric!r} is missing")
                elif metric.unit != objective.unit:
                    reasons.append(
                        f"objective metric {objective.metric!r} has incompatible unit "
                        f"{metric.unit!r}; expected {objective.unit!r}"
                    )
                elif (
                    metric.expected_sample_count is not None
                    and metric.sample_count != metric.expected_sample_count
                ):
                    reasons.append(
                        f"objective metric {objective.metric!r} has incomplete "
                        f"evidence ({metric.sample_count} of "
                        f"{metric.expected_sample_count} expected samples)"
                    )
                else:
                    value = metric.estimate
                    values.append(
                        value if objective.direction == Direction.MINIMIZE else -value
                    )
        if reasons:
            excluded.append(ExcludedCandidate(candidate.id, tuple(reasons)))
        else:
            eligible.append((candidate, tuple(values)))

    frontier: list[Candidate] = []
    for index, (candidate, point) in enumerate(eligible):
        dominated = False
        for other_index, (_, other) in enumerate(eligible):
            if index == other_index:
                continue
            if all(a <= b for a, b in zip(other, point, strict=True)) and any(
                a < b for a, b in zip(other, point, strict=True)
            ):
                dominated = True
                break
        if not dominated:
            frontier.append(candidate)
    frontier.sort(key=lambda item: str(item.id))
    excluded.sort(key=lambda item: str(item.candidate_id))
    return ParetoResult(tuple(frontier), tuple(excluded))
