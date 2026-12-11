"""Focused validation tests for the independent evaluation contract package."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from marginal_evaluation.v1 import (
    AgentConfiguration,
    AgentTrace,
    ComputationalCategory,
    ConditionArm,
    Difficulty,
    EvaluationBudget,
    EvaluationDataRef,
    EvaluationManifest,
    EvaluationReport,
    EvaluationTask,
    ExperimentalCondition,
    HardConstraint,
    IndependentScore,
    MetricDirection,
    MetricValue,
    ObjectiveMetric,
    TaskFile,
    TaskProvenance,
    TaskType,
    TraceEvent,
    Trial,
    TrialStatus,
)

HASH = "a" * 64
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _budget() -> EvaluationBudget:
    return EvaluationBudget(
        max_trials=3,
        max_runtime_seconds=600.0,
        max_tokens_per_trial=100_000,
        max_total_tokens=300_000,
        max_cost_usd=10.0,
    )


def _condition(arm: ConditionArm) -> ExperimentalCondition:
    baseline = arm == ConditionArm.C
    return ExperimentalCondition(
        condition_id=f"condition-{arm.value.lower()}",
        arm=arm,
        label=f"Condition {arm.value}",
        matched_pair_key="matched-v1",
        budget=_budget(),
        agent=AgentConfiguration(
            configuration_id=f"agent-{arm.value.lower()}",
            display_name=f"Agent {arm.value}",
            agent_kind="deterministic_baseline" if baseline else "model_agent",
            model_name=None if baseline else "test-model",
            system_prompt_fingerprint=None if baseline else HASH,
            implementation_fingerprint=HASH if baseline else None,
        ),
    )


def _task() -> EvaluationTask:
    return EvaluationTask(
        task_id=uuid4(),
        computational_category=ComputationalCategory.ALGORITHMS,
        task_type=TaskType.BUG_FIX,
        title="Fix the reported defect",
        prompt="Correct the defect and preserve existing behavior.",
        initial_implementation="def solve(values): return sorted(values)",
        permitted_modifications=("src/app.py",),
        objective_metrics=(
            ObjectiveMetric(
                name="latency", direction=MetricDirection.MINIMIZE, unit="ms"
            ),
        ),
        correctness_requirements=("Return values in ascending order.",),
        hard_constraints=(
            HardConstraint(metric="latency", operator="<=", bound=100.0, unit="ms"),
        ),
        budget=_budget(),
        optimization_dataset_ref=EvaluationDataRef(
            path="datasets/optimization.jsonl",
            sha256=HASH,
            score_policy="hidden-tests-v1",
        ),
        independent_holdout_ref=EvaluationDataRef(
            path="evaluator/holdout.jsonl", sha256=HASH, score_policy="hidden-tests-v1"
        ),
        final_evaluation_ref=EvaluationDataRef(
            path="evaluator/final.jsonl", sha256=HASH, score_policy="hidden-tests-v1"
        ),
        environment_fingerprint=HASH,
        difficulty=Difficulty.MEDIUM,
        seed=42,
        files=(TaskFile(path="src/app.py", sha256=HASH),),
        provenance=TaskProvenance(
            task_fingerprint=HASH,
            manifest_fingerprint=HASH,
            source_revision="abc123",
            captured_at=NOW,
        ),
    )


def test_task_contract_accepts_a_bounded_versioned_manifest() -> None:
    task = _task()
    manifest = EvaluationManifest(
        manifest_id=uuid4(),
        name="smoke",
        tasks=(task,),
        manifest_fingerprint=HASH,
        created_at=NOW,
    )

    assert task.contract_version == "1.0"
    assert task.computational_category == ComputationalCategory.ALGORITHMS
    assert manifest.tasks[0].task_id == task.task_id


@pytest.mark.parametrize(
    "path",
    [
        "../secret.txt",
        "src/../../secret",
        "/etc/passwd",
        "C:/secret.txt",
        "src\\secret.py",
    ],
)
def test_task_file_rejects_path_traversal_and_absolute_paths(path: str) -> None:
    with pytest.raises(ValidationError):
        TaskFile(path=path, sha256=HASH)


def test_models_reject_unknown_fields_and_unsupported_contract_versions() -> None:
    with pytest.raises(ValidationError):
        TaskFile(path="input.txt", sha256=HASH, unexpected="value")
    with pytest.raises(ValidationError):
        EvaluationTask(
            **{
                **_task().model_dump(),
                "contract_version": "99.0",
            }
        )


@pytest.mark.parametrize(
    "overrides",
    [
        {"max_trials": 0},
        {"max_runtime_seconds": float("inf")},
        {"max_tokens_per_trial": 1, "max_total_tokens": 0},
        {"max_cost_usd": -1.0},
    ],
)
def test_budget_rejects_invalid_or_unbounded_values(
    overrides: dict[str, object],
) -> None:
    values: dict[str, object] = {
        "max_trials": 3,
        "max_runtime_seconds": 600.0,
        "max_tokens_per_trial": 100_000,
        "max_total_tokens": 300_000,
        "max_cost_usd": 10.0,
    }
    values.update(overrides)
    with pytest.raises(ValidationError):
        EvaluationBudget(**values)


def test_trace_rejects_secret_like_fields_and_values() -> None:
    with pytest.raises(ValidationError, match="secret-like"):
        TraceEvent(
            sequence=0,
            event_type="message",
            timestamp=NOW,
            content="safe",
            metadata={"api_key": "not safe to log"},
        )
    with pytest.raises(ValidationError, match="secret-like"):
        TraceEvent(
            sequence=0,
            event_type="message",
            timestamp=NOW,
            content="credential was sk-12345678901234567890",
        )


def test_report_requires_all_three_arms_and_matched_a_b_conditions() -> None:
    conditions = (
        _condition(ConditionArm.A),
        _condition(ConditionArm.B),
        _condition(ConditionArm.C),
    )
    with pytest.raises(ValidationError, match="exactly conditions A, B, and C"):
        EvaluationReport(
            report_id=uuid4(),
            manifest_fingerprint=HASH,
            conditions=conditions[:2],
            results=(),
            generated_at=NOW,
            report_fingerprint=HASH,
        )

    mismatched = (
        conditions[0],
        conditions[1].model_copy(update={"matched_pair_key": "other"}),
        conditions[2],
    )
    with pytest.raises(ValidationError, match="share the matched pair key"):
        EvaluationReport(
            report_id=uuid4(),
            manifest_fingerprint=HASH,
            conditions=mismatched,
            results=(),
            generated_at=NOW,
            report_fingerprint=HASH,
        )


def test_trace_requires_unique_increasing_sequence_numbers() -> None:
    event = TraceEvent(
        sequence=0,
        event_type="status",
        timestamp=NOW,
        content="started",
    )
    with pytest.raises(ValidationError, match="unique and increasing"):
        AgentTrace(
            trace_id=uuid4(),
            trial_id=uuid4(),
            events=(event, event),
            trace_fingerprint=HASH,
        )


def test_model_agent_requires_model_and_system_prompt_fingerprint() -> None:
    with pytest.raises(ValidationError, match="system prompt fingerprint"):
        AgentConfiguration(
            configuration_id="model-a",
            display_name="Model A",
            agent_kind="model_agent",
            model_name="test-model",
        )
    with pytest.raises(ValidationError, match="model name"):
        AgentConfiguration(
            configuration_id="model-a",
            display_name="Model A",
            agent_kind="model_agent",
            system_prompt_fingerprint=HASH,
        )


def test_trial_requires_value_or_explicit_unavailable_reason_for_usage() -> None:
    values = {
        "trial_id": uuid4(),
        "task_id": uuid4(),
        "task_fingerprint": HASH,
        "manifest_fingerprint": HASH,
        "condition_id": "condition-a",
        "arm": ConditionArm.A,
        "seed": 1,
        "status": TrialStatus.COMPLETED,
        "started_at": NOW,
        "duration_seconds": 1.0,
        "provenance_fingerprint": HASH,
        "input_tokens": 10,
        "output_tokens": None,
        "output_tokens_unavailable_reason": "Codex did not report reliable output token usage",
        "cost_usd": None,
        "cost_unavailable_reason": "Provider billing telemetry is unavailable",
    }
    trial = Trial(**values)
    assert trial.input_tokens == 10
    assert trial.output_tokens is None
    assert trial.output_tokens_unavailable_reason
    assert trial.cost_usd is None

    values.pop("output_tokens_unavailable_reason")
    with pytest.raises(ValidationError, match="unavailable reason"):
        Trial(**values)


def test_independent_score_retains_structured_metrics_and_rejects_nonfinite_values() -> (
    None
):
    score = IndependentScore(
        score_id=uuid4(),
        trial_id=uuid4(),
        evaluator_id="condition-c",
        rubric_version="condition-c-v1",
        score=1.0,
        passed=True,
        blinded=True,
        rationale="Local deterministic strategy scored independently.",
        metric_values={"latency_ms": 0.25, "correctness_ratio": 1.0},
        baseline_metric_values={"latency_ms": 0.5},
        objective_improvements={"latency_ms": 0.25},
        unavailable_metrics={
            "provider_cost_usd": "not applicable to deterministic code"
        },
        scored_at=NOW,
    )

    assert score.metric_values["latency_ms"] == 0.25
    assert score.baseline_metric_values["latency_ms"] == 0.5
    assert score.objective_improvements["latency_ms"] == 0.25
    assert score.unavailable_metrics["provider_cost_usd"]
    with pytest.raises(ValidationError, match="finite"):
        IndependentScore(
            score_id=uuid4(),
            trial_id=uuid4(),
            evaluator_id="condition-c",
            rubric_version="condition-c-v1",
            score=1.0,
            passed=True,
            blinded=True,
            rationale="Invalid metric fixture.",
            metric_values={"latency_ms": float("nan")},
            scored_at=NOW,
        )


def test_missing_statistics_require_an_explicit_reason() -> None:
    with pytest.raises(
        ValidationError, match="provide exactly one of value or unavailable_reason"
    ):
        MetricValue()
    assert MetricValue(unavailable_reason="telemetry unavailable").value is None
