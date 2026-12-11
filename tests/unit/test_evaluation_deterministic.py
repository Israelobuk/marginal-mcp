from __future__ import annotations

from pathlib import Path

import pytest

from marginal_evaluation.deterministic import (
    APPROVED_CANDIDATES,
    run_condition_c,
    strategy_fingerprint,
)
from marginal_evaluation.v1 import (
    AgentConfiguration,
    ConditionArm,
    EvaluationBudget,
    EvaluationManifest,
    ExperimentalCondition,
    TrialStatus,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
TASK_ROOT = REPO_ROOT / "evaluation" / "tasks"


def _manifest() -> EvaluationManifest:
    return EvaluationManifest.model_validate_json(
        (TASK_ROOT / "evaluation-manifest.json").read_text(encoding="utf-8")
    )


def _condition(
    *, max_trials: int = 12, fingerprint: str | None = None
) -> ExperimentalCondition:
    return ExperimentalCondition(
        condition_id="condition-c",
        arm=ConditionArm.C,
        label="Deterministic reference search",
        matched_pair_key="condition-c-v1",
        budget=EvaluationBudget(
            max_trials=max_trials,
            max_runtime_seconds=30.0,
            max_tokens_per_trial=2500,
            max_total_tokens=30_000,
            max_cost_usd=6.0,
        ),
        agent=AgentConfiguration(
            configuration_id="condition-c-v1",
            display_name="Built-in deterministic search",
            agent_kind="deterministic_baseline",
            implementation_fingerprint=fingerprint or strategy_fingerprint(),
        ),
    )


def test_condition_c_evaluates_only_fixed_candidates_on_optimization_data() -> None:
    manifest = _manifest()

    results = run_condition_c(manifest, _condition(), TASK_ROOT)

    assert len(results) == 6
    assert sum(len(result.trials) for result in results) == len(APPROVED_CANDIDATES)
    assert all(result.arm == ConditionArm.C for result in results)
    assert all(
        trial.status in {TrialStatus.COMPLETED, TrialStatus.FAILED}
        for result in results
        for trial in result.trials
    )
    assert all(
        trial.input_tokens == trial.output_tokens == 0
        for result in results
        for trial in result.trials
    )
    assert all(trial.cost_usd == 0.0 for result in results for trial in result.trials)
    assert all(
        "local function-call observations" in score.rationale
        for result in results
        for score in result.scores
    )
    assert any(
        trial.status == TrialStatus.FAILED
        for result in results
        for trial in result.trials
    ) == any(
        "optimization data unavailable" in score.rationale
        for result in results
        for score in result.scores
    )
    for result in results:
        task = next(item for item in manifest.tasks if item.task_id == result.task_id)
        required_metric_names = {metric.name for metric in task.objective_metrics} | {
            constraint.metric for constraint in task.hard_constraints
        }
        for trial, score in zip(result.trials, result.scores, strict=True):
            assert score.passed == (trial.status == TrialStatus.COMPLETED)
            if trial.status == TrialStatus.COMPLETED:
                assert required_metric_names <= score.metric_values.keys()
                assert not score.unavailable_metrics
            else:
                assert score.unavailable_metrics
        if all(trial.status == TrialStatus.COMPLETED for trial in result.trials):
            for constraint in task.hard_constraints:
                for score in result.scores:
                    observed = score.metric_values[constraint.metric]
                    assert score.passed == (
                        observed <= constraint.bound
                        if constraint.operator.value == "<="
                        else observed >= constraint.bound
                    )
        if all(trial.status == TrialStatus.COMPLETED for trial in result.trials):
            first = result.scores[0]
            assert first.baseline_metric_values == first.metric_values
            if len(result.scores) > 1:
                assert result.scores[1].baseline_metric_values == first.metric_values
            assert "latency_ms" in first.metric_values


def test_condition_c_rejects_non_approved_code_and_fingerprint_mismatch() -> None:
    manifest = _manifest()
    with pytest.raises(ValueError, match="not in the approved set"):
        run_condition_c(
            manifest, _condition(), TASK_ROOT, candidate_ids=("arbitrary.py",)
        )
    with pytest.raises(ValueError, match="fingerprint"):
        run_condition_c(manifest, _condition(fingerprint="a" * 64), TASK_ROOT)


def test_condition_c_enforces_task_and_condition_budgets() -> None:
    manifest = _manifest()
    task = manifest.tasks[0]
    with pytest.raises(ValueError, match="condition trial budget"):
        run_condition_c(manifest, _condition(max_trials=11), TASK_ROOT)
    with pytest.raises(ValueError, match="task trial budget"):
        constrained = task.model_copy(
            update={"budget": task.budget.model_copy(update={"max_trials": 1})}
        )
        reduced = manifest.model_copy(update={"tasks": (constrained,)})
        run_condition_c(reduced, _condition(max_trials=12), TASK_ROOT)


def test_unavailable_evaluator_data_is_preserved_as_failed_evidence(
    tmp_path: Path,
) -> None:
    manifest = _manifest()
    task = manifest.tasks[0]

    (tmp_path / "algorithms" / "optimization").mkdir(parents=True)
    result = run_condition_c(
        manifest, _condition(), tmp_path, task_ids=(task.task_id,)
    )[0]

    assert len(result.trials) == 2
    assert all(trial.status == TrialStatus.FAILED for trial in result.trials)
    assert all(not score.passed for score in result.scores)
    assert all(
        "optimization data unavailable" in score.rationale for score in result.scores
    )
    assert all(
        {"correctness_ratio", "latency_ms"}.issubset(score.unavailable_metrics)
        for score in result.scores
    )


def test_candidate_set_fingerprint_is_order_sensitive_and_approved_only() -> None:
    ids = tuple(candidate.candidate_id for candidate in APPROVED_CANDIDATES[:2])
    assert strategy_fingerprint(ids) != strategy_fingerprint(tuple(reversed(ids)))
    with pytest.raises(ValueError, match="approved set"):
        strategy_fingerprint(("not-registered",))
