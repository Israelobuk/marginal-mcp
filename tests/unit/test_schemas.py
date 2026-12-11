"""Contract tests for the immutable domain models."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from marginal.schemas import (
    AggregateMetric,
    BenchmarkResult,
    Candidate,
    Constraint,
    ConstraintOperator,
    CorrectnessStatus,
    Direction,
    Experiment,
    ExperimentBudget,
    ExperimentStatus,
    Measurement,
    Objective,
    OptimizationSession,
    Recommendation,
    SelectionPolicy,
    SessionStatus,
    ValidationStatus,
    Workload,
)
from marginal.server import _SessionBudget

HASH = "a" * 64
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def test_mcp_session_budget_accepts_finite_json_numbers() -> None:
    assert (
        _SessionBudget.model_validate(
            {"max_trials": 3, "max_runtime_seconds": 90}
        ).max_runtime_seconds
        == 90.0
    )
    assert (
        _SessionBudget.model_validate(
            {"max_trials": 3, "max_runtime_seconds": 90.5}
        ).max_runtime_seconds
        == 90.5
    )


@pytest.mark.parametrize(
    "value", [True, "90", float("nan"), float("inf"), float("-inf"), 10**1000]
)
def test_mcp_session_budget_rejects_non_json_or_nonfinite_numbers(
    value: object,
) -> None:
    with pytest.raises(ValidationError):
        _SessionBudget.model_validate({"max_trials": 3, "max_runtime_seconds": value})


def test_session_checks_metric_uniqueness_and_units() -> None:
    with pytest.raises(ValidationError, match="unique"):
        OptimizationSession(
            id=uuid4(),
            name="x",
            workload_id=uuid4(),
            objectives=[Objective(metric="latency", direction="minimize", unit="ms")]
            * 2,
            budget=ExperimentBudget(max_trials=2, max_runtime_seconds=10),
            status="created",
        )
    with pytest.raises(ValidationError, match="unit"):
        OptimizationSession(
            id=uuid4(),
            name="x",
            workload_id=uuid4(),
            objectives=[Objective(metric="latency", direction="minimize", unit="ms")],
            constraints=[
                Constraint(metric="latency", unit="seconds", operator="<=", bound=1)
            ],
            budget=ExperimentBudget(max_trials=2, max_runtime_seconds=10),
            status="created",
        )


def test_session_selection_metrics_must_be_declared_objectives() -> None:
    with pytest.raises(ValidationError, match="metrics"):
        OptimizationSession(
            id=uuid4(),
            name="x",
            workload_id=uuid4(),
            objectives=[Objective(metric="latency", direction="minimize", unit="ms")],
            budget=ExperimentBudget(max_trials=2, max_runtime_seconds=10),
            status="created",
            selection_policy={"type": "lexicographic", "metrics": ["quality"]},
        )


def test_session_allows_consistent_two_sided_constraints() -> None:
    model = OptimizationSession(
        id=uuid4(),
        name="x",
        workload_id=uuid4(),
        objectives=(Objective(metric="latency", direction="minimize", unit="ms"),),
        budget=ExperimentBudget(max_trials=2, max_runtime_seconds=10),
        status=SessionStatus.CREATED,
        constraints=[
            Constraint(metric="latency", unit="ms", operator="<=", bound=20),
            Constraint(metric="latency", unit="ms", operator=">=", bound=1),
        ],
    )
    assert len(model.constraints) == 2
    with pytest.raises(ValidationError, match="contradictory"):
        OptimizationSession(
            id=uuid4(),
            name="x",
            workload_id=uuid4(),
            objectives=(Objective(metric="latency", direction="minimize", unit="ms"),),
            budget=ExperimentBudget(max_trials=2, max_runtime_seconds=10),
            status=SessionStatus.CREATED,
            constraints=[
                Constraint(metric="latency", unit="ms", operator="<=", bound=1),
                Constraint(metric="latency", unit="ms", operator=">=", bound=2),
            ],
        )


def test_configuration_is_strict_json_finite_and_deeply_immutable() -> None:
    source = {"nested": {"items": [1, 2]}, "rate": 0.5}
    candidate = Candidate(
        id=uuid4(),
        session_id=uuid4(),
        implementation_ref="native",
        language="python",
        configuration=source,
        content_hash=HASH,
    )
    source["nested"]["items"].append(3)
    assert candidate.configuration["nested"]["items"] == (1, 2)
    with pytest.raises(TypeError):
        candidate.configuration["nested"]["rate"] = 4  # type: ignore[index]
    with pytest.raises(ValidationError, match="finite"):
        Candidate(
            id=uuid4(),
            session_id=uuid4(),
            implementation_ref="x",
            language="python",
            configuration={"bad": float("nan")},
            content_hash=HASH,
        )
    with pytest.raises(ValidationError, match="JSON-compatible"):
        Candidate(
            id=uuid4(),
            session_id=uuid4(),
            implementation_ref="x",
            language="python",
            configuration={"bad": object()},
            content_hash=HASH,
        )


def test_hash_uuid_and_unknown_field_validation() -> None:
    base = {
        "id": str(uuid4()),
        "manifest_ref": "algorithms/sort",
        "content_hash": HASH,
        "warmups": 0,
        "repetitions": 1,
    }
    workload = Workload.model_validate(base)
    assert isinstance(workload.id, UUID)
    for invalid in ("xyz", "0" * 63, "g" * 64):
        with pytest.raises(ValidationError):
            Workload.model_validate({**base, "content_hash": invalid})
    with pytest.raises(ValidationError, match="extra"):
        Workload.model_validate({**base, "unrecognized": True})


@pytest.mark.parametrize(
    "timestamp", ["2026-01-01T00:00:00", "2026-01-01T01:00:00+01:00"]
)
def test_experiment_requires_explicit_utc(timestamp: str) -> None:
    payload = experiment_data(status="running", started_at=timestamp)
    with pytest.raises(ValidationError, match="UTC"):
        Experiment.model_validate(payload)


def experiment_data(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "id": uuid4(),
        "candidate_id": uuid4(),
        "workload_id": uuid4(),
        "environment": {
            "os": "Windows",
            "hardware": {"cpu": "test"},
            "runtime": {"python": "3.12"},
            "dependency_hash": HASH,
            "thread_limits": {"omp": 1},
            "measurement_scope": "worker",
            "instrumentation_version": "1",
        },
        "seed": 0,
        "phase": "benchmark",
        "split": "validation",
        "status": "pending",
    }
    payload.update(overrides)
    return payload


def test_experiment_state_timestamp_consistency() -> None:
    with pytest.raises(ValidationError, match="running experiments"):
        Experiment.model_validate(experiment_data(status="running"))
    with pytest.raises(ValidationError, match="terminal experiments"):
        Experiment.model_validate(experiment_data(status="completed", started_at=NOW))
    with pytest.raises(ValidationError, match="precede"):
        Experiment.model_validate(
            experiment_data(
                status="failed",
                started_at=NOW,
                finished_at=NOW - timedelta(seconds=1),
            )
        )
    result = Experiment.model_validate(
        experiment_data(
            status="completed",
            started_at=NOW,
            finished_at=NOW,
        )
    )
    assert result.finished_at == NOW


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_nonfinite_measurements_and_aggregates_are_rejected(value: float) -> None:
    with pytest.raises(ValidationError):
        Measurement(
            experiment_id=uuid4(),
            metric="latency",
            value=value,
            unit="ms",
            sample_index=0,
            measurement_scope="worker",
        )
    with pytest.raises(ValidationError):
        AggregateMetric(
            metric="latency", unit="ms", estimate=value, sample_count=1, method="mean"
        )
    with pytest.raises(ValidationError):
        Constraint(metric="latency", unit="ms", operator="<=", bound=value)


def test_aggregate_interval_and_confidence_must_be_consistent() -> None:
    with pytest.raises(ValidationError, match="both lower and upper"):
        AggregateMetric(
            metric="latency",
            unit="ms",
            estimate=2,
            sample_count=10,
            lower_bound=1,
            method="bootstrap",
        )
    with pytest.raises(ValidationError, match="confidence level"):
        AggregateMetric(
            metric="latency",
            unit="ms",
            estimate=2,
            sample_count=10,
            lower_bound=1,
            upper_bound=3,
            method="bootstrap",
        )
    with pytest.raises(ValidationError, match="lower bound"):
        AggregateMetric(
            metric="latency",
            unit="ms",
            estimate=2,
            sample_count=10,
            lower_bound=3,
            upper_bound=1,
            confidence_level=0.95,
            method="bootstrap",
        )


def test_result_and_recommendation_enforce_unique_and_selected_frontier() -> None:
    exp_id = uuid4()
    metric = AggregateMetric(
        metric="latency", unit="ms", estimate=1, sample_count=2, method="median"
    )
    with pytest.raises(ValidationError, match="unique"):
        BenchmarkResult(
            experiment_id=exp_id, correctness="passed", metrics=[metric, metric]
        )
    with pytest.raises(ValidationError, match="frontier"):
        Recommendation(
            session_id=uuid4(),
            frontier=[uuid4()],
            selected_candidate_id=uuid4(),
            rationale="selected candidate is absent",
            validation_status=ValidationStatus.PENDING,
        )
    candidate_id = uuid4()
    recommendation = Recommendation(
        session_id=uuid4(),
        frontier=[candidate_id],
        selected_candidate_id=candidate_id,
        evidence_experiment_ids=[exp_id],
        rationale="sole feasible candidate",
    )
    assert recommendation.selected_candidate_id == candidate_id


def test_models_accept_json_values_and_are_frozen() -> None:
    session = OptimizationSession.model_validate(
        {
            "id": str(uuid4()),
            "name": "demo",
            "workload_id": str(uuid4()),
            "objectives": [
                {"metric": "quality", "direction": "maximize", "unit": "ratio"}
            ],
            "constraints": [],
            "budget": {"max_trials": 2, "max_runtime_seconds": 20},
            "status": "created",
        }
    )
    assert session.status is SessionStatus.CREATED
    assert session.objectives[0].direction is Direction.MAXIMIZE
    assert session.model_dump(mode="json")["status"] == "created"
    with pytest.raises(ValidationError):
        session.status = SessionStatus.RUNNING  # type: ignore[misc]
    assert SelectionPolicy.model_validate(
        {"type": "lexicographic", "metrics": ["quality"]}
    )


def test_required_enum_names_are_public() -> None:
    assert ExperimentStatus.TIMEOUT.value == "timeout"
    assert CorrectnessStatus.UNKNOWN.value == "unknown"
    assert ConstraintOperator.GE.value == ">="
