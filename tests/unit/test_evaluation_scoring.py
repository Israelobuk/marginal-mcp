from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from marginal_evaluation.scoring import (
    agent_visible_export,
    load_evaluator_data,
    score_observation,
)
from marginal_evaluation.v1 import (
    ComputationalCategory,
    ConstraintOperator,
    Difficulty,
    EvaluationBudget,
    EvaluationDataRef,
    EvaluationTask,
    HardConstraint,
    MetricDirection,
    ObjectiveMetric,
    TaskProvenance,
)

HASH = "a" * 64
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _task() -> EvaluationTask:
    budget = EvaluationBudget(
        max_trials=2,
        max_runtime_seconds=60.0,
        max_tokens_per_trial=1_000,
        max_total_tokens=2_000,
        max_cost_usd=1.0,
    )
    return EvaluationTask(
        task_id=uuid4(),
        computational_category=ComputationalCategory.ALGORITHMS,
        title="Test task",
        prompt="Optimize this implementation.",
        initial_implementation="def solve(x): return x",
        permitted_modifications=("src/app.py",),
        objective_metrics=(
            ObjectiveMetric(
                name="latency", direction=MetricDirection.MINIMIZE, unit="ms"
            ),
            ObjectiveMetric(
                name="quality", direction=MetricDirection.MAXIMIZE, unit="score"
            ),
            ObjectiveMetric(
                name="missing", direction=MetricDirection.MAXIMIZE, unit="score"
            ),
        ),
        correctness_requirements=("Return the expected result.",),
        hard_constraints=(
            HardConstraint(
                metric="latency", operator=ConstraintOperator.LE, bound=20.0, unit="ms"
            ),
            HardConstraint(
                metric="quality",
                operator=ConstraintOperator.GE,
                bound=0.8,
                unit="score",
            ),
            HardConstraint(
                metric="missing",
                operator=ConstraintOperator.GE,
                bound=0.0,
                unit="score",
            ),
        ),
        budget=budget,
        optimization_dataset_ref=EvaluationDataRef(
            path="data/opt.json", sha256=HASH, score_policy="hidden-v1"
        ),
        independent_holdout_ref=EvaluationDataRef(
            path="private/holdout.json", sha256=HASH, score_policy="hidden-v1"
        ),
        final_evaluation_ref=EvaluationDataRef(
            path="private/final.json", sha256=HASH, score_policy="hidden-v1"
        ),
        environment_fingerprint=HASH,
        difficulty=Difficulty.EASY,
        seed=1,
        provenance=TaskProvenance(
            task_fingerprint=HASH,
            manifest_fingerprint=HASH,
            source_revision="abc123",
            captured_at=NOW,
        ),
    )


def _ref(path: str, content: bytes) -> EvaluationDataRef:
    return EvaluationDataRef(
        path=path, sha256=hashlib.sha256(content).hexdigest(), score_policy="test-v1"
    )


def test_secure_evaluator_file_loading_checks_hash_and_parses_json(
    tmp_path: Path,
) -> None:
    content = b'{"cases": [1, 2]}'
    path = tmp_path / "private" / "cases.json"
    path.parent.mkdir()
    path.write_bytes(content)

    assert load_evaluator_data(tmp_path, _ref("private/cases.json", content)) == {
        "cases": [1, 2]
    }
    with pytest.raises(ValueError, match="SHA-256"):
        load_evaluator_data(tmp_path, _ref("private/cases.json", b"different"))


def test_evaluator_data_rejects_missing_invalid_json_and_size_overflow(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError, match="does not exist"):
        load_evaluator_data(tmp_path, _ref("missing.json", b"{}"))

    path = tmp_path / "bad.json"
    path.write_bytes(b"not json")
    with pytest.raises(ValueError, match="valid UTF-8 JSON"):
        load_evaluator_data(tmp_path, _ref("bad.json", b"not json"))
    with pytest.raises(ValueError, match="size limit"):
        load_evaluator_data(tmp_path, _ref("bad.json", b"not json"), max_bytes=2)


def test_evaluator_data_rejects_symlink_escape(tmp_path: Path) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside.json"
    outside.write_text("{}", encoding="utf-8")
    link = tmp_path / "escape.json"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is not available")
    try:
        with pytest.raises(ValueError, match="symlink or junction"):
            load_evaluator_data(tmp_path, _ref("escape.json", b"{}"))
    finally:
        outside.unlink(missing_ok=True)


def test_agent_visible_export_omits_all_evaluator_references() -> None:
    exported = agent_visible_export(_task())

    assert "optimization_dataset_ref" not in exported
    assert "independent_holdout_ref" not in exported
    assert "final_evaluation_ref" not in exported
    serialized = str(exported)
    assert "private/holdout.json" not in serialized
    assert "hidden-v1" not in serialized


def test_scoring_calculates_directional_improvement_constraints_and_correctness() -> (
    None
):
    result = score_observation(
        _task(),
        {"latency": 8.0, "quality": 0.9},
        baseline_metrics={"latency": 10.0, "quality": 0.7},
        correctness_outcomes=(True, True, False),
    )

    assert result.objective_improvements["latency"] == 2.0
    assert result.objective_improvements["quality"] == pytest.approx(0.2)
    assert result.objective_improvements["missing"] is None
    assert result.constraints[0].passed is True
    assert result.constraints[1].passed is True
    assert result.constraints[2].passed is None
    assert result.correctness_ratio == pytest.approx(2 / 3)
    assert result.correctness_passed is False
    assert result.overall_feasible is False
    assert (
        "objective missing: independent observation is missing"
        in result.unavailable_reasons
    )
    assert any("constraint missing" in reason for reason in result.unavailable_reasons)


def test_scoring_marks_missing_baseline_or_correctness_as_unavailable() -> None:
    result = score_observation(_task(), {"latency": 5.0, "quality": 0.9})

    assert result.objective_improvements["latency"] is None
    assert (
        result.objective_unavailable_reasons["latency"]
        == "baseline observations were not supplied"
    )
    assert result.correctness_ratio is None
    assert result.correctness_passed is None
    assert result.overall_feasible is None
    assert any(
        "correctness outcomes were not supplied" in reason
        for reason in result.unavailable_reasons
    )


def test_scoring_rejects_non_finite_metrics_and_non_boolean_correctness() -> None:
    with pytest.raises(ValueError, match="finite numbers"):
        score_observation(_task(), {"latency": float("nan")})
    with pytest.raises(TypeError, match="booleans"):
        score_observation(_task(), {}, correctness_outcomes=(True, 1))  # type: ignore[arg-type]
