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
    exploration_mode: Literal["full_coverage", "budgeted_subset"] = "full_coverage"
    exploration_candidate_limit: int | None = None
    minimum_practical_improvement: float = 0.0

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
        if self.exploration_mode == "budgeted_subset":
            if (
                self.exploration_candidate_limit is None
                or self.exploration_candidate_limit < 1
            ):
                raise ValueError(
                    "budgeted_subset requires a positive exploration_candidate_limit"
                )
        elif self.exploration_candidate_limit is not None:
            raise ValueError(
                "exploration_candidate_limit is only valid in budgeted_subset mode"
            )
        if (
            not math.isfinite(self.minimum_practical_improvement)
            or self.minimum_practical_improvement < 0
        ):
            raise ValueError(
                "minimum practical improvement must be finite and non-negative"
            )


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
    confidence_level: float | None = None
    objective_confidence_interval_width: float | None = None
    probability_meaningful_improvement: float | None = None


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
            budget.minimum_confidence,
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
    if sum(arm.baseline for arm in arms) != 1:
        raise ValueError("exactly one baseline candidate is required")
    if len({name for name, _, _ in constraint_limits}) != len(constraint_limits):
        raise ValueError("constraint limits must have unique metric names")
    if any(not math.isfinite(bound) for _, _, bound in constraint_limits):
        raise ValueError("constraint limits must be finite")
    for arm in arms:
        if arm.objective_estimate is not None and not math.isfinite(
            arm.objective_estimate
        ):
            raise ValueError("objective estimates must be finite")
        if arm.objective_standard_error is not None and (
            not math.isfinite(arm.objective_standard_error)
            or arm.objective_standard_error < 0
        ):
            raise ValueError("objective standard error must be finite and non-negative")
        if any(
            not math.isfinite(cost) or cost <= 0 for cost in arm.measured_cost_seconds
        ):
            raise ValueError("measured costs must be finite and positive")
        constraint_names = [name for name, _, _ in arm.constraint_observations]
        if len(set(constraint_names)) != len(constraint_names):
            raise ValueError("constraint observations must have unique metric names")
        for _, value, standard_error in arm.constraint_observations:
            if not math.isfinite(value) or (
                standard_error is not None
                and (not math.isfinite(standard_error) or standard_error < 0)
            ):
                raise ValueError(
                    "constraint observations and uncertainty must be finite"
                )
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
    elif pending and (
        budget.exploration_mode == "full_coverage"
        or sum(arm.repetitions > 0 for arm in arms)
        < (budget.exploration_candidate_limit or 0)
    ):
        ordered_pending = sorted(
            (
                arm
                for arm in pending
                if _estimate_cost(arm, fallback_cost_seconds) <= remaining_runtime
            ),
            key=lambda arm: (
                _estimate_cost(arm, fallback_cost_seconds),
                arm.candidate_id,
            ),
        )
        if not ordered_pending:
            return decision_stop(
                "No untested candidate has an estimated cost within the remaining execution budget."
            )
        chooser = random.Random(seed + used_experiments)
        chosen = ordered_pending[chooser.randrange(len(ordered_pending))]
        action = "explore"
        reason = (
            "Explore a budget-affordable untested candidate; remaining candidates stay untested."
            if budget.exploration_mode == "budgeted_subset"
            else "Cover an untested approved candidate before allocating repeats."
        )
    else:
        measured = [
            arm
            for arm in arms
            if arm.correctness_passed is not False
            and arm.objective_estimate is not None
        ]
        eligible = [
            arm
            for arm in measured
            if arm.repetitions < budget.max_repetitions
            and _estimate_cost(arm, fallback_cost_seconds) <= remaining_runtime
        ]
        if not eligible:
            return decision_stop(
                "No correct, measured candidate can receive an affordable repetition."
            )
        uncertainty_missing = [
            arm for arm in eligible if arm.objective_standard_error is None
        ]
        if uncertainty_missing:

            def oriented_estimate(arm: ArmEvidence) -> float:
                assert arm.objective_estimate is not None
                return (
                    arm.objective_estimate
                    if objective_direction == "minimize"
                    else -arm.objective_estimate
                )

            chosen_unknown = min(
                uncertainty_missing,
                key=lambda arm: (
                    oriented_estimate(arm),
                    _estimate_cost(arm, fallback_cost_seconds),
                    arm.candidate_id,
                ),
            )
            return AdaptiveDecision(
                chosen_unknown.candidate_id,
                "repeat",
                "Objective uncertainty is unavailable; collect another independent run before estimating acquisition or claiming precision.",
                _estimate_cost(chosen_unknown, fallback_cost_seconds),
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
                budget.minimum_confidence,
            )
        valid_estimates = [
            arm.objective_estimate
            for arm in measured
            if arm.objective_estimate is not None
        ]
        oriented = [
            value if objective_direction == "minimize" else -value
            for value in valid_estimates
        ]
        incumbent = min(oriented)
        incumbent_arms = [
            arm
            for arm in measured
            if arm.objective_estimate is not None
            and (
                arm.objective_estimate
                if objective_direction == "minimize"
                else -arm.objective_estimate
            )
            == incumbent
        ]
        incumbent_se = max(
            (arm.objective_standard_error or 0.0 for arm in incumbent_arms),
            default=0.0,
        )
        scored: list[tuple[float, ArmEvidence, float, float, float]] = []
        normal = NormalDist()
        family_size = max(1, len(arms) * budget.max_repetitions)
        alpha = (1.0 - budget.minimum_confidence) / family_size
        critical = normal.inv_cdf(1.0 - alpha / 2.0)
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
            possible_improvement = improvement + critical * math.hypot(
                sigma, incumbent_se
            )
            if sigma > 0:
                z = improvement / sigma
                expected = max(
                    0.0,
                    improvement * normal.cdf(z)
                    + sigma * math.exp(-0.5 * z * z) / math.sqrt(2 * math.pi),
                )
            else:
                expected = max(0.0, improvement)
            if possible_improvement <= budget.minimum_practical_improvement:
                expected = 0.0
            probability = 1.0 if arm.correctness_passed is True else 0.5
            observed_constraints = {
                name: (value, standard_error)
                for name, value, standard_error in arm.constraint_observations
            }
            for name, operator, bound in constraint_limits:
                observed = observed_constraints.get(name)
                if observed is None:
                    probability = 0.0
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
        assert chosen.objective_estimate is not None
        chosen_mean = (
            chosen.objective_estimate
            if objective_direction == "minimize"
            else -chosen.objective_estimate
        )
        chosen_improvement = incumbent - chosen_mean
        chosen_sigma = uncertainty
        contrast_sigma = math.hypot(chosen_sigma, incumbent_se)
        return AdaptiveDecision(
            chosen.candidate_id,
            "repeat",
            "Highest confidence-adjusted expected improvement per estimated second among correct, affordable measured candidates; feasibility probability and uncertainty are included.",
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
            budget.minimum_confidence,
            2.0 * critical * contrast_sigma,
            (
                normal.cdf(
                    (chosen_improvement - budget.minimum_practical_improvement)
                    / contrast_sigma
                )
                if contrast_sigma > 0
                else float(chosen_improvement > budget.minimum_practical_improvement)
            ),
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
        budget.minimum_confidence,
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
