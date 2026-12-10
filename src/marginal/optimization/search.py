"""Deterministic MVP next-experiment scheduling without predictions."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from marginal.optimization.constraints import classify_constraints
from marginal.schemas import (
    AggregateMetric,
    BenchmarkResult,
    Candidate,
    Experiment,
    ExperimentStatus,
    OptimizationSession,
)


@dataclass(frozen=True)
class ExperimentSuggestion:
    candidate_id: UUID | None
    rationale: str


def suggest_next_experiment(
    session: OptimizationSession,
    candidates: Sequence[Candidate],
    experiments: Sequence[Experiment],
    results: Mapping[UUID, BenchmarkResult],
    *,
    remaining_trials: int,
    remaining_runtime_seconds: float | None = None,
    trial_runtime_seconds: float | None = None,
    exact_metrics: Collection[str] = (),
) -> ExperimentSuggestion:
    """Choose baseline, then untested candidates, then uncertain candidates.

    The caller supplies remaining budget. If a runtime reservation is requested,
    the full per-trial allowance must fit; no runtime or quality predictions occur.
    """
    if remaining_trials < 0:
        raise ValueError("remaining_trials cannot be negative")
    if remaining_runtime_seconds is not None and remaining_runtime_seconds < 0:
        raise ValueError("remaining_runtime_seconds cannot be negative")
    if trial_runtime_seconds is not None and trial_runtime_seconds <= 0:
        raise ValueError("trial_runtime_seconds must be positive")
    if remaining_trials == 0:
        return ExperimentSuggestion(None, "Trial budget is exhausted.")
    if (
        remaining_runtime_seconds is not None
        and trial_runtime_seconds is not None
        and remaining_runtime_seconds < trial_runtime_seconds
    ):
        return ExperimentSuggestion(
            None, "Remaining runtime cannot support one full trial allowance."
        )

    by_id = {candidate.id: candidate for candidate in candidates}
    if len(by_id) != len(candidates):
        raise ValueError("candidate IDs must be unique")
    if any(candidate.session_id != session.id for candidate in candidates):
        raise ValueError("all candidates must belong to the session")
    benchmarked: set[UUID] = set()
    evidence_by_candidate: dict[UUID, list[BenchmarkResult]] = {}
    for experiment in experiments:
        if (
            experiment.status is ExperimentStatus.COMPLETED
            and experiment.phase == "benchmark"
            and experiment.workload_id == session.workload_id
            and experiment.candidate_id in by_id
            and experiment.id in results
        ):
            benchmarked.add(experiment.candidate_id)
            evidence_by_candidate.setdefault(experiment.candidate_id, []).append(
                results[experiment.id]
            )

    if (
        session.baseline_id is not None
        and session.baseline_id in by_id
        and session.baseline_id not in benchmarked
    ):
        return ExperimentSuggestion(
            session.baseline_id, "Evaluate the session baseline first."
        )

    untested = sorted(
        (candidate.id for candidate in candidates if candidate.id not in benchmarked),
        key=str,
    )
    if untested:
        return ExperimentSuggestion(
            untested[0],
            "Evaluate the next approved untested candidate by stable candidate ID order.",
        )

    uncertain: list[tuple[int, float, str, UUID]] = []
    for candidate_id, candidate_results in evidence_by_candidate.items():
        metrics: dict[str, AggregateMetric] = {}
        for result in candidate_results:
            metrics.update({metric.metric: metric for metric in result.metrics})
        assessment = classify_constraints(
            session.constraints, metrics, exact_metrics=exact_metrics
        )
        if not assessment or not any(
            item.status.value == "indeterminate" for item in assessment
        ):
            continue
        # Prioritize how many constraint checks can benefit from another sample,
        # followed by closeness of a point estimate to a threshold, then stable ID.
        uncertain_checks = [
            item for item in assessment if item.status.value == "indeterminate"
        ]
        distance = min(
            (
                abs(metrics[item.metric].estimate - constraint.bound)
                for item in uncertain_checks
                for constraint in session.constraints
                if constraint.metric == item.metric and item.metric in metrics
            ),
            default=float("inf"),
        )
        uncertain.append(
            (-len(uncertain_checks), distance, str(candidate_id), candidate_id)
        )
    if uncertain:
        uncertain.sort()
        return ExperimentSuggestion(
            uncertain[0][3],
            "Repeat the most constraint-uncertain candidate near an unresolved boundary; this is evidence gathering, not a prediction.",
        )
    return ExperimentSuggestion(
        None,
        "All candidates have completed evidence and no unresolved constraint boundary can be targeted.",
    )
