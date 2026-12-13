"""Explainable, cost-aware next-experiment selection for finite candidate sets."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from statistics import NormalDist
from typing import Literal


@dataclass(frozen=True, slots=True)
class AdaptiveBudget:
    """Limits for one adaptive session; elapsed-resource values are observations."""

    max_experiments: int
    max_execution_seconds: float
    max_wallclock_seconds: float
    max_repetitions: int
    minimum_confidence: float = 0.95
    minimum_expected_improvement_per_second: float = 0.0

    def __post_init__(self) -> None:
        if self.max_experiments < 1 or self.max_repetitions < 1:
            raise ValueError("experiment and repetition limits must be positive")
        for name in ("max_execution_seconds", "max_wallclock_seconds"):
            value = getattr(self, name)
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be finite and positive")
        if not 0 < self.minimum_confidence < 1:
            raise ValueError("minimum_confidence must be between zero and one")
        if (
            not math.isfinite(self.minimum_expected_improvement_per_second)
            or self.minimum_expected_improvement_per_second < 0
        ):
            raise ValueError("minimum expected improvement must be non-negative")


@dataclass(frozen=True, slots=True)
class ArmEvidence:
    """Summary of compatible optimization-split observations for one candidate."""

    candidate_id: str
    baseline: bool
    repetitions: int
    correctness_passed: bool | None
    objective_estimate: float | None
    objective_standard_error: float | None
    constraint_observations: tuple[tuple[str, float, float | None], ...]
    measured_cost_seconds: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class AdaptiveDecision:
    candidate_id: str | None
    action: Literal["explore", "repeat", "stop"]
    rationale: str
    estimated_cost_seconds: float | None
    expected_improvement: float | None
    uncertainty: float | None
    acquisition_score: float | None
    feasibility_probability: float | None
    used_experiments: int
    remaining_experiments: int
    used_execution_seconds: float
    remaining_execution_seconds: float
    used_wallclock_seconds: float
    remaining_wallclock_seconds: float
    seed: int


def recommend_experiment(
    arms: tuple[ArmEvidence, ...],
    *,
    objective_direction: Literal["minimize", "maximize"],
    constraint_limits: tuple[tuple[str, Literal["<=", ">="], float], ...],
    budget: AdaptiveBudget,
    used_experiments: int,
    used_execution_seconds: float,
    elapsed_wallclock_seconds: float,
    fallback_cost_seconds: float,
    seed: int = 0,
) -> AdaptiveDecision:
    """Recommend an approved finite candidate or a justified stopping decision.

    After initial coverage, this uses a normal expected-improvement-per-cost
    acquisition for one declared primary objective, multiplied by an estimated
    feasibility probability. Uncertainty comes from repeated independent
    experiment aggregates or their declared confidence intervals. It is a
    within-session policy, not a cross-workload predictor. Pareto analysis still
    uses all session objectives after measurements are collected.
    """
    if objective_direction not in {"minimize", "maximize"}:
        raise ValueError("objective direction must be minimize or maximize")
    if not arms:
        raise ValueError("at least one candidate is required")
    values = (used_execution_seconds, elapsed_wallclock_seconds, fallback_cost_seconds)
    if any(not math.isfinite(value) or value < 0 for value in values):
        raise ValueError(
            "budget consumption and cost estimates must be finite and non-negative"
        )
    if fallback_cost_seconds <= 0:
        raise ValueError("fallback cost estimate must be positive")
    if used_experiments < 0 or seed < 0:
        raise ValueError("experiment count and seed must be non-negative")
    remaining_count = max(0, budget.max_experiments - used_experiments)
    remaining_runtime = max(0.0, budget.max_execution_seconds - used_execution_seconds)

    def decision_stop(reason: str) -> AdaptiveDecision:
        return AdaptiveDecision(
            None,
            "stop",
            reason,
            None,
            None,
            None,
            None,
            None,
            used_experiments,
            remaining_count,
            used_execution_seconds,
            remaining_runtime,
            elapsed_wallclock_seconds,
            max(0.0, budget.max_wallclock_seconds - elapsed_wallclock_seconds),
            seed,
        )

    if remaining_count == 0:
        return decision_stop("Configured experiment-count limit is exhausted.")
    if remaining_runtime <= 0:
        return decision_stop("Configured cumulative execution-time limit is exhausted.")
    if elapsed_wallclock_seconds >= budget.max_wallclock_seconds:
        return decision_stop("Configured wall-clock optimization limit is exhausted.")

    by_id = {arm.candidate_id: arm for arm in arms}
    if len(by_id) != len(arms):
        raise ValueError("candidate IDs must be unique")
    if any(arm.repetitions < 0 for arm in arms):
        raise ValueError("repetition counts must be non-negative")
    pending = [arm for arm in arms if arm.repetitions == 0]
    baseline = next((arm for arm in arms if arm.baseline), None)
    if baseline is None:
        raise ValueError("exactly one baseline candidate is required")
    if sum(arm.baseline for arm in arms) != 1:
        raise ValueError("exactly one baseline candidate is required")

    if baseline.repetitions == 0:
        chosen = baseline
        action: Literal["explore", "repeat"] = "explore"
        reason = "Establish the declared baseline before adaptive comparisons."
    elif pending:
        ordered_pending = sorted(pending, key=lambda arm: arm.candidate_id)
        chooser = random.Random(seed + used_experiments)
        chosen = ordered_pending[chooser.randrange(len(ordered_pending))]
        action = "explore"
        reason = "Cover an unevaluated approved candidate before allocating repeats."
    else:
        eligible = [
            arm
            for arm in arms
            if arm.correctness_passed is not False
            and arm.repetitions < budget.max_repetitions
            and arm.objective_estimate is not None
        ]
        if not eligible:
            return decision_stop(
                "No correct, measured candidate can receive another repetition."
            )
        valid_estimates = [
            arm.objective_estimate
            for arm in eligible
            if arm.objective_estimate is not None
        ]
        oriented = [
            value if objective_direction == "minimize" else -value
            for value in valid_estimates
        ]
        incumbent = min(oriented)
        scored: list[tuple[float, ArmEvidence, float, float, float]] = []
        normal = NormalDist()
        for arm in eligible:
            assert arm.objective_estimate is not None
            mean = (
                arm.objective_estimate
                if objective_direction == "minimize"
                else -arm.objective_estimate
            )
            sigma = arm.objective_standard_error or 0.0
            if sigma < 0 or not math.isfinite(sigma):
                raise ValueError(
                    "objective standard error must be finite and non-negative"
                )
            improvement = incumbent - mean
            if sigma > 0:
                z = improvement / sigma
                expected = max(
                    0.0,
                    improvement * normal.cdf(z)
                    + sigma * math.exp(-0.5 * z * z) / math.sqrt(2 * math.pi),
                )
            else:
                expected = max(0.0, improvement)
            probability = 1.0 if arm.correctness_passed is True else 0.5
            observed_constraints = {
                name: (value, standard_error)
                for name, value, standard_error in arm.constraint_observations
            }
            for name, operator, bound in constraint_limits:
                observed = observed_constraints.get(name)
                if observed is None:
                    probability *= 0.5
                elif observed[1] is None or observed[1] <= 0:
                    feasible = (
                        observed[0] <= bound
                        if operator == "<="
                        else observed[0] >= bound
                    )
                    probability *= 1.0 if feasible else 0.0
                elif operator == "<=":
                    probability *= normal.cdf((bound - observed[0]) / observed[1])
                else:
                    probability *= 1.0 - normal.cdf((bound - observed[0]) / observed[1])
            cost = _estimate_cost(arm, fallback_cost_seconds)
            score = expected * probability / cost
            scored.append((score, arm, expected, sigma, probability))
        scored.sort(key=lambda item: (-item[0], item[1].candidate_id))
        score, chosen, expected, uncertainty, feasibility = scored[0]
        if score <= budget.minimum_expected_improvement_per_second:
            return decision_stop(
                "Best expected improvement per estimated second is at or below the configured stopping threshold."
            )
        if chosen.repetitions >= budget.max_repetitions:
            return decision_stop(
                "All eligible candidates reached the repetition limit."
            )
        return AdaptiveDecision(
            chosen.candidate_id,
            "repeat",
            "Highest expected improvement per estimated second among correct measured candidates; feasibility probability and uncertainty are included.",
            _estimate_cost(chosen, fallback_cost_seconds),
            expected,
            uncertainty,
            score,
            feasibility,
            used_experiments,
            remaining_count,
            used_execution_seconds,
            remaining_runtime,
            elapsed_wallclock_seconds,
            max(0.0, budget.max_wallclock_seconds - elapsed_wallclock_seconds),
            seed,
        )

    cost = _estimate_cost(chosen, fallback_cost_seconds)
    if cost > remaining_runtime:
        return decision_stop(
            "The estimated next-experiment cost exceeds remaining execution time."
        )
    return AdaptiveDecision(
        chosen.candidate_id,
        action,
        reason,
        cost,
        None,
        None,
        None,
        None,
        used_experiments,
        remaining_count,
        used_execution_seconds,
        remaining_runtime,
        elapsed_wallclock_seconds,
        max(0.0, budget.max_wallclock_seconds - elapsed_wallclock_seconds),
        seed,
    )


def _estimate_cost(arm: ArmEvidence, fallback: float) -> float:
    positive = sorted(
        cost for cost in arm.measured_cost_seconds if math.isfinite(cost) and cost > 0
    )
    if not positive:
        return fallback
    middle = len(positive) // 2
    return (
        positive[middle]
        if len(positive) % 2
        else (positive[middle - 1] + positive[middle]) / 2
    )
