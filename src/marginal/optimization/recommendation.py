"""Evidence-backed constrained recommendations for an optimization session."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from marginal.optimization.constraints import classify_constraints
from marginal.optimization.pareto import pareto_frontier
from marginal.schemas import (
    AggregateMetric,
    BenchmarkResult,
    Candidate,
    Experiment,
    ExperimentStatus,
    OptimizationSession,
    Recommendation,
)


@dataclass(frozen=True)
class CandidateDisposition:
    """Reason a candidate was not included in the feasible frontier."""

    candidate_id: UUID
    status: str
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class RecommendationOutcome:
    """Recommendation plus excluded candidates needed by callers for reporting."""

    recommendation: Recommendation
    infeasible: tuple[CandidateDisposition, ...]
    indeterminate: tuple[CandidateDisposition, ...]


def build_recommendation(
    session: OptimizationSession,
    candidates: Sequence[Candidate],
    experiments: Sequence[Experiment],
    results: Mapping[UUID, BenchmarkResult],
    *,
    exact_metrics: Collection[str] = (),
) -> RecommendationOutcome:
    """Build a conservative estimated frontier from compatible completed evidence.

    Candidate results are merged only when all supplied evidence is from completed
    benchmark experiments on this session's workload. Multiple measurements for a
    metric are reduced by their median; uncertainty intervals are not fabricated.
    """
    candidates_by_id = {candidate.id: candidate for candidate in candidates}
    if len(candidates_by_id) != len(candidates):
        raise ValueError("candidate IDs must be unique")
    if any(candidate.session_id != session.id for candidate in candidates):
        raise ValueError("all candidates must belong to the session")

    experiment_by_id = {experiment.id: experiment for experiment in experiments}
    result_for_candidate: dict[UUID, BenchmarkResult] = {}
    evidence_ids: list[UUID] = []
    result_experiments: dict[UUID, UUID] = {}
    for experiment_id, result in results.items():
        experiment = experiment_by_id.get(experiment_id)
        if (
            experiment is None
            or experiment.status is not ExperimentStatus.COMPLETED
            or experiment.phase != "benchmark"
            or experiment.workload_id != session.workload_id
            or experiment.candidate_id not in candidates_by_id
            or result.experiment_id != experiment_id
        ):
            continue
        candidate_id = experiment.candidate_id
        previous_id = result_experiments.get(candidate_id)
        if previous_id is not None:
            # Keep the latest tuple order's result deterministic; evidence remains
            # visible and the caller can supply aggregated results for repeated runs.
            continue
        result_experiments[candidate_id] = experiment_id
        result_for_candidate[candidate_id] = result
        evidence_ids.append(experiment_id)

    metrics_by_candidate: dict[UUID, dict[str, AggregateMetric]] = {}
    infeasible: list[CandidateDisposition] = []
    indeterminate: list[CandidateDisposition] = []
    eligible: list[Candidate] = []
    for candidate in candidates:
        candidate_result = result_for_candidate.get(candidate.id)
        if candidate_result is None:
            indeterminate.append(
                CandidateDisposition(
                    candidate.id,
                    "indeterminate",
                    ("no compatible completed benchmark evidence",),
                )
            )
            continue
        if candidate_result.correctness.value != "passed":
            status = (
                "infeasible"
                if candidate_result.correctness.value == "failed"
                else "indeterminate"
            )
            disposition = CandidateDisposition(
                candidate.id,
                status,
                (f"correctness {candidate_result.correctness.value}",),
            )
            (infeasible if status == "infeasible" else indeterminate).append(
                disposition
            )
            continue
        metrics = {metric.metric: metric for metric in candidate_result.metrics}
        metrics_by_candidate[candidate.id] = metrics
        assessments = classify_constraints(
            session.constraints, metrics, exact_metrics=exact_metrics
        )
        rejected = tuple(
            f"{item.metric} {item.operator.value}: {item.reason}"
            for item in assessments
            if item.status != "feasible"
        )
        bad_statuses = {
            item.status for item in assessments if item.status != "feasible"
        }
        if "infeasible" in bad_statuses:
            infeasible.append(
                CandidateDisposition(candidate.id, "infeasible", rejected)
            )
        elif "indeterminate" in bad_statuses:
            indeterminate.append(
                CandidateDisposition(candidate.id, "indeterminate", rejected)
            )
        else:
            eligible.append(candidate)

    frontier_result = pareto_frontier(
        eligible, session.objectives, result_for_candidate
    )
    known_disposition_ids = {
        item.candidate_id for item in (*infeasible, *indeterminate)
    }
    for excluded in frontier_result.excluded:
        if excluded.candidate_id not in known_disposition_ids:
            indeterminate.append(
                CandidateDisposition(
                    excluded.candidate_id, "indeterminate", excluded.reasons
                )
            )
    frontier_candidates = tuple(frontier_result.frontier)
    frontier_ids = tuple(item.id for item in frontier_candidates)
    selected_id: UUID | None = None
    if len(frontier_ids) == 1:
        selected_id = frontier_ids[0]
        rationale = (
            "Selected the sole feasible non-dominated candidate in the evaluated set."
        )
    elif session.selection_policy is not None and frontier_candidates:
        policy = session.selection_policy
        selected = min(
            frontier_candidates,
            key=lambda candidate: (
                tuple(
                    metrics_by_candidate[candidate.id][metric].estimate
                    * (
                        1
                        if next(
                            obj.direction.value
                            for obj in session.objectives
                            if obj.metric == metric
                        )
                        == "minimize"
                        else -1
                    )
                    for metric in policy.metrics
                )
                + (str(candidate.id),)
            ),
        )
        selected_id = selected.id
        rationale = "Selected using the session's explicit lexicographic priority among feasible frontier candidates."
    elif frontier_candidates:
        rationale = "Several feasible candidates remain on the estimated Pareto frontier; no unique winner was selected."
    elif indeterminate:
        rationale = "No candidate is confirmed feasible; available evidence leaves feasibility indeterminate."
    else:
        rationale = "No evaluated candidate satisfies correctness, hard constraints, and objective evidence."

    warnings = [
        "Frontier is an estimate over evaluated candidates; independent validation is pending."
    ]
    if len(frontier_candidates) > 1 and selected_id is None:
        warnings.append(
            "Trade-offs remain; no unique winner is justified without explicit lexicographic priorities."
        )
    if not frontier_candidates and not indeterminate:
        warnings.append(
            "No feasible candidate was found; constraints were not relaxed."
        )
    recommendation = Recommendation(
        session_id=session.id,
        frontier=frontier_ids,
        selected_candidate_id=selected_id,
        evidence_experiment_ids=tuple(evidence_ids),
        rationale=rationale,
        warnings=tuple(warnings),
    )
    return RecommendationOutcome(
        recommendation, tuple(infeasible), tuple(indeterminate)
    )
