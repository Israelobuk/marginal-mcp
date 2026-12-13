from __future__ import annotations

import pytest

from marginal.optimization.adaptive_experiment import (
    AdaptiveBudget,
    ArmEvidence,
    recommend_experiment,
)


def _budget(**changes: object) -> AdaptiveBudget:
    values: dict[str, object] = {
        "max_experiments": 20,
        "max_execution_seconds": 100.0,
        "max_wallclock_seconds": 600.0,
        "max_repetitions": 5,
    }
    values.update(changes)
    return AdaptiveBudget(**values)  # type: ignore[arg-type]


def _arm(
    candidate_id: str,
    *,
    baseline: bool = False,
    repetitions: int = 1,
    value: float | None = 10.0,
    standard_error: float | None = 0.0,
    feasible: float = 1.0,
    cost: tuple[float, ...] = (1.0,),
    correct: bool | None = True,
) -> ArmEvidence:
    return ArmEvidence(
        candidate_id,
        baseline,
        repetitions,
        correct,
        value,
        standard_error,
        (("memory", feasible, 0.1),),
        cost,
    )


def test_adaptive_policy_establishes_baseline_and_covers_untested_candidates() -> None:
    baseline = _arm(
        "base", baseline=True, repetitions=0, value=None, correct=None, cost=()
    )
    other = _arm("candidate", repetitions=0, value=None, correct=None, cost=())
    decision = recommend_experiment(
        (other, baseline),
        objective_direction="minimize",
        constraint_limits=(),
        budget=_budget(),
        used_experiments=0,
        used_execution_seconds=0.0,
        elapsed_wallclock_seconds=0.0,
        fallback_cost_seconds=2.0,
        seed=11,
    )
    assert (decision.candidate_id, decision.action) == ("base", "explore")

    decision = recommend_experiment(
        (other, _arm("base", baseline=True)),
        objective_direction="minimize",
        constraint_limits=(),
        budget=_budget(),
        used_experiments=1,
        used_execution_seconds=1.0,
        elapsed_wallclock_seconds=1.0,
        fallback_cost_seconds=2.0,
        seed=11,
    )
    assert (decision.candidate_id, decision.action) == ("candidate", "explore")


def test_cost_aware_policy_prefers_more_improvement_per_second() -> None:
    arms = (
        _arm("base", baseline=True, value=10.0, standard_error=0.1),
        _arm("expensive", value=5.0, standard_error=1.0, cost=(20.0,)),
        _arm("cheap", value=6.0, standard_error=0.9, cost=(1.0,)),
    )
    decision = recommend_experiment(
        arms,
        objective_direction="minimize",
        constraint_limits=(),
        budget=_budget(),
        used_experiments=3,
        used_execution_seconds=22.0,
        elapsed_wallclock_seconds=22.0,
        fallback_cost_seconds=3.0,
        seed=7,
    )
    assert decision.candidate_id == "cheap"
    assert decision.action == "repeat"
    assert decision.acquisition_score is not None and decision.acquisition_score > 0
    assert decision.confidence_level == 0.95
    assert decision.objective_confidence_interval_width is not None
    assert decision.objective_confidence_interval_width > 0
    assert decision.probability_meaningful_improvement is not None


def test_adaptive_policy_rejects_incorrect_candidates_and_respects_constraints() -> (
    None
):
    arms = (
        _arm("base", baseline=True, value=10.0, standard_error=0.0),
        _arm("incorrect", value=1.0, standard_error=0.0, correct=False),
        _arm("infeasible", value=2.0, standard_error=0.0, feasible=8.0),
    )
    decision = recommend_experiment(
        arms,
        objective_direction="minimize",
        constraint_limits=(("memory", "<=", 5.0),),
        budget=_budget(),
        used_experiments=5,
        used_execution_seconds=5.0,
        elapsed_wallclock_seconds=5.0,
        fallback_cost_seconds=1.0,
    )
    assert decision.action == "stop"
    assert decision.candidate_id is None


@pytest.mark.parametrize(
    ("used", "runtime", "wallclock", "reason"),
    [
        (20, 0.0, 0.0, "count"),
        (0, 100.0, 0.0, "execution-time"),
        (0, 0.0, 600.0, "wall-clock"),
    ],
)
def test_adaptive_policy_stops_at_each_budget_limit(
    used, runtime, wallclock, reason
) -> None:
    decision = recommend_experiment(
        (_arm("base", baseline=True, repetitions=0, value=None),),
        objective_direction="minimize",
        constraint_limits=(),
        budget=_budget(),
        used_experiments=used,
        used_execution_seconds=runtime,
        elapsed_wallclock_seconds=wallclock,
        fallback_cost_seconds=1.0,
    )
    assert decision.candidate_id is None
    assert reason in decision.rationale.lower()


def test_adaptive_budget_rejects_invalid_limits() -> None:
    with pytest.raises(ValueError, match="wallclock"):
        _budget(max_wallclock_seconds=float("inf"))


def test_budgeted_exploration_can_leave_approved_candidates_untested() -> None:
    budget = _budget(exploration_mode="budgeted_subset", exploration_candidate_limit=2)
    arms = (
        _arm("base", baseline=True, value=10.0),
        _arm("measured", repetitions=1, value=8.0),
        _arm("untested-a", repetitions=0, value=None, correct=None, cost=()),
        _arm("untested-b", repetitions=0, value=None, correct=None, cost=()),
    )
    decision = recommend_experiment(
        arms,
        objective_direction="minimize",
        constraint_limits=(),
        budget=budget,
        used_experiments=2,
        used_execution_seconds=2.0,
        elapsed_wallclock_seconds=2.0,
        fallback_cost_seconds=1.0,
        seed=8,
    )
    assert decision.action != "explore"
    assert "untested" not in decision.rationale.lower()


def test_exploration_skips_unaffordable_arm_for_cheaper_affordable_arm() -> None:
    arms = (
        _arm("base", baseline=True, value=10.0),
        _arm("expensive", repetitions=0, value=None, correct=None, cost=(12.0,)),
        _arm("affordable", repetitions=0, value=None, correct=None, cost=(2.0,)),
    )
    decision = recommend_experiment(
        arms,
        objective_direction="minimize",
        constraint_limits=(),
        budget=_budget(max_execution_seconds=5.0),
        used_experiments=1,
        used_execution_seconds=2.0,
        elapsed_wallclock_seconds=2.0,
        fallback_cost_seconds=1.0,
    )
    assert decision.candidate_id == "affordable"
    assert decision.estimated_cost_seconds == 2.0


def test_incumbent_remains_a_valid_candidate_after_repetition_limit() -> None:
    arms = (
        _arm("base", baseline=True, value=10.0, standard_error=0.0),
        _arm("best-exhausted", repetitions=5, value=1.0, standard_error=0.0),
        _arm("worse", repetitions=1, value=3.0, standard_error=2.0),
    )
    decision = recommend_experiment(
        arms,
        objective_direction="minimize",
        constraint_limits=(),
        budget=_budget(minimum_expected_improvement_per_second=0.2),
        used_experiments=7,
        used_execution_seconds=7.0,
        elapsed_wallclock_seconds=7.0,
        fallback_cost_seconds=1.0,
    )
    assert decision.action == "stop"


def test_invalid_constraint_uncertainty_is_rejected() -> None:
    arm = _arm("base", baseline=True)
    invalid = ArmEvidence(
        arm.candidate_id,
        arm.baseline,
        arm.repetitions,
        arm.correctness_passed,
        arm.objective_estimate,
        arm.objective_standard_error,
        (("memory", 1.0, float("nan")),),
        arm.measured_cost_seconds,
    )
    with pytest.raises(ValueError, match="constraint observations"):
        recommend_experiment(
            (invalid,),
            objective_direction="minimize",
            constraint_limits=(("memory", "<=", 5.0),),
            budget=_budget(),
            used_experiments=1,
            used_execution_seconds=1.0,
            elapsed_wallclock_seconds=1.0,
            fallback_cost_seconds=1.0,
        )


def test_missing_objective_uncertainty_requests_another_run() -> None:
    arms = (
        _arm("base", baseline=True, value=10.0, standard_error=None),
        _arm("candidate", value=9.0, standard_error=0.1),
    )
    decision = recommend_experiment(
        arms,
        objective_direction="minimize",
        constraint_limits=(),
        budget=_budget(),
        used_experiments=2,
        used_execution_seconds=2.0,
        elapsed_wallclock_seconds=2.0,
        fallback_cost_seconds=1.0,
    )
    assert decision.action == "repeat"
    assert decision.candidate_id == "base"
    assert decision.uncertainty is None
    assert "uncertainty is unavailable" in decision.rationale
