"""Immutable, JSON-safe domain contracts for Marginal."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    field_validator,
    model_validator,
)


class SessionStatus(StrEnum):
    CREATED = "created"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ExperimentStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


class CorrectnessStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    UNKNOWN = "unknown"


class ValidationStatus(StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    FAILED = "failed"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class Direction(StrEnum):
    MINIMIZE = "minimize"
    MAXIMIZE = "maximize"


class ConstraintOperator(StrEnum):
    LE = "<="
    GE = ">="


class FrozenDict(dict[str, Any]):
    """A JSON-serializable dict that rejects all normal mutations."""

    def _immutable(self, *args: Any, **kwargs: Any) -> None:
        raise TypeError("domain model mappings are immutable")

    __setitem__ = _immutable
    __delitem__ = _immutable
    clear = _immutable
    pop = _immutable
    popitem = _immutable  # type: ignore[assignment]
    setdefault = _immutable
    update = _immutable
    __ior__ = _immutable  # type: ignore[assignment]


def _freeze_json(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("JSON numbers must be finite")
        return value
    if isinstance(value, Mapping):
        if any(not isinstance(key, str) for key in value):
            raise ValueError("JSON object keys must be strings")
        return FrozenDict({key: _freeze_json(item) for key, item in value.items()})
    if isinstance(value, (tuple, list)):
        return tuple(_freeze_json(item) for item in value)
    raise ValueError(f"value of type {type(value).__name__} is not JSON-compatible")


class DomainModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, validate_assignment=True)

    @model_validator(mode="after")
    def freeze_nested_values(self) -> DomainModel:
        json_fields = {
            "measurement_specs",
            "configuration",
            "hardware",
            "runtime",
            "thread_limits",
            "attempt_metadata",
        }
        for name in json_fields.intersection(self.__dict__):
            value = self.__dict__[name]
            if value is not None:
                object.__setattr__(self, name, _freeze_json(value))
        return self


_HASH_RE = re.compile(r"^(?:sha256:)?[0-9a-fA-F]{64}$")


def _hash(value: str) -> str:
    if not _HASH_RE.fullmatch(value):
        raise ValueError("content hash must be a 64-character SHA-256 hex digest")
    return value.lower().removeprefix("sha256:")


def _unit(value: str) -> str:
    if not value.strip():
        raise ValueError("unit must not be empty")
    return value


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must include a UTC timezone")
    if value.utcoffset() != timedelta(0):
        raise ValueError("timestamp must be expressed in UTC")
    return value.astimezone(UTC)


class Objective(DomainModel):
    metric: str = Field(min_length=1)
    direction: Direction
    unit: str

    _validate_unit = field_validator("unit")(_unit)


class Constraint(DomainModel):
    metric: str = Field(min_length=1)
    unit: str
    operator: ConstraintOperator
    bound: StrictFloat

    _validate_unit = field_validator("unit")(_unit)

    @field_validator("bound")
    @classmethod
    def finite_bound(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("constraint bound must be finite")
        return value


class ExperimentBudget(DomainModel):
    max_trials: int = Field(gt=0, strict=True)
    max_runtime_seconds: StrictFloat = Field(gt=0)

    @field_validator("max_runtime_seconds")
    @classmethod
    def finite_runtime(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("runtime budget must be finite")
        return value


class SelectionPolicy(DomainModel):
    type: Literal["lexicographic"]
    metrics: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_metrics(self) -> SelectionPolicy:
        if len(set(self.metrics)) != len(self.metrics):
            raise ValueError("selection policy metrics must be unique")
        return self


class Workload(DomainModel):
    id: UUID
    manifest_ref: str = Field(min_length=1)
    content_hash: str
    warmups: int = Field(ge=0, strict=True)
    repetitions: int = Field(gt=0, strict=True)
    dataset_ref: str | None = None
    split: str | None = None
    evaluation_ref: str | None = None
    measurement_specs: dict[str, Any] = Field(default_factory=dict)

    _validate_hash = field_validator("content_hash")(_hash)


class OptimizationSession(DomainModel):
    id: UUID
    name: str = Field(min_length=1)
    workload_id: UUID
    objectives: tuple[Objective, ...] = Field(min_length=1)
    constraints: tuple[Constraint, ...] = ()
    budget: ExperimentBudget
    status: SessionStatus
    baseline_id: UUID | None = None
    selection_policy: SelectionPolicy | None = None

    @model_validator(mode="after")
    def valid_metrics_and_selection(self) -> OptimizationSession:
        objective_units = {item.metric: item.unit for item in self.objectives}
        if len(objective_units) != len(self.objectives):
            raise ValueError("objective metrics must be unique")
        seen_constraints: set[tuple[str, ConstraintOperator]] = set()
        bounds: dict[str, dict[ConstraintOperator, float]] = {}
        units = dict(objective_units)
        for constraint in self.constraints:
            if (
                constraint.metric in units
                and units[constraint.metric] != constraint.unit
            ):
                raise ValueError(
                    "constraint unit must match the objective unit for its metric"
                )
            units[constraint.metric] = constraint.unit
            key = (constraint.metric, constraint.operator)
            if key in seen_constraints:
                raise ValueError("constraint metric/operator pairs must be unique")
            seen_constraints.add(key)
            bounds.setdefault(constraint.metric, {})[constraint.operator] = (
                constraint.bound
            )
        for operators in bounds.values():
            upper, lower = (
                operators.get(ConstraintOperator.LE),
                operators.get(ConstraintOperator.GE),
            )
            if upper is not None and lower is not None and lower > upper:
                raise ValueError("constraint bounds are contradictory")
        if self.selection_policy is not None and any(
            item not in objective_units for item in self.selection_policy.metrics
        ):
            raise ValueError("selection policy metrics must name session objectives")
        return self


class Candidate(DomainModel):
    id: UUID
    session_id: UUID
    implementation_ref: str = Field(min_length=1)
    language: str = Field(min_length=1)
    configuration: dict[str, Any] = Field(default_factory=dict)
    content_hash: str

    _validate_hash = field_validator("content_hash")(_hash)


class EnvironmentFingerprint(DomainModel):
    os: str = Field(min_length=1)
    hardware: dict[str, Any]
    runtime: dict[str, Any]
    dependency_hash: str
    thread_limits: dict[str, int] = Field(default_factory=dict)
    measurement_scope: str = Field(min_length=1)
    instrumentation_version: str = Field(min_length=1)

    _validate_hash = field_validator("dependency_hash")(_hash)


class Experiment(DomainModel):
    id: UUID
    candidate_id: UUID
    workload_id: UUID
    environment: EnvironmentFingerprint
    seed: int = Field(ge=0, strict=True)
    phase: Literal["benchmark", "validation"]
    split: str = Field(min_length=1)
    status: ExperimentStatus
    started_at: datetime | None = None
    finished_at: datetime | None = None
    attempt_metadata: dict[str, Any] = Field(default_factory=dict)

    _utc_started = field_validator("started_at")(_utc)
    _utc_finished = field_validator("finished_at")(_utc)

    @model_validator(mode="after")
    def valid_times(self) -> Experiment:
        if self.status == ExperimentStatus.PENDING and (
            self.started_at or self.finished_at
        ):
            raise ValueError("pending experiments cannot have execution timestamps")
        if self.status == ExperimentStatus.RUNNING and (
            self.started_at is None or self.finished_at is not None
        ):
            raise ValueError(
                "running experiments require start time and no finish time"
            )
        if self.status in {
            ExperimentStatus.COMPLETED,
            ExperimentStatus.FAILED,
            ExperimentStatus.TIMEOUT,
            ExperimentStatus.CANCELLED,
        }:
            if self.started_at is None or self.finished_at is None:
                raise ValueError(
                    "terminal experiments require start and finish timestamps"
                )
            if self.finished_at < self.started_at:
                raise ValueError("experiment finish time cannot precede start time")
        return self


class Measurement(DomainModel):
    experiment_id: UUID
    metric: str = Field(min_length=1)
    value: StrictFloat
    unit: str
    sample_index: int = Field(ge=0, strict=True)
    input_id: str | None = None
    pair_id: str | None = None
    measurement_scope: str = Field(min_length=1)

    _validate_unit = field_validator("unit")(_unit)

    @field_validator("value")
    @classmethod
    def finite_value(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("measurement value must be finite")
        return value


class AggregateMetric(DomainModel):
    metric: str = Field(min_length=1)
    unit: str
    measurement_scope: str = "unspecified"
    estimate: StrictFloat
    sample_count: int = Field(gt=0, strict=True)
    expected_sample_count: int | None = Field(default=None, gt=0, strict=True)
    lower_bound: StrictFloat | None = None
    upper_bound: StrictFloat | None = None
    confidence_level: StrictFloat | None = None
    method: str = Field(min_length=1)
    warnings: tuple[str, ...] = ()

    _validate_unit = field_validator("unit")(_unit)

    @field_validator("estimate", "lower_bound", "upper_bound")
    @classmethod
    def finite_values(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("aggregate values must be finite")
        return value

    @field_validator("measurement_scope")
    @classmethod
    def valid_scope(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("measurement scope must not be empty")
        return value

    @field_validator("confidence_level")
    @classmethod
    def valid_confidence(cls, value: float | None) -> float | None:
        if value is not None and (not math.isfinite(value) or not 0 < value < 1):
            raise ValueError("confidence level must be between zero and one")
        return value

    @model_validator(mode="after")
    def valid_interval(self) -> AggregateMetric:
        if (
            self.expected_sample_count is not None
            and self.sample_count > self.expected_sample_count
        ):
            raise ValueError("sample_count cannot exceed expected_sample_count")
        if (self.lower_bound is None) != (self.upper_bound is None):
            raise ValueError("interval requires both lower and upper bounds")
        if self.lower_bound is not None and self.upper_bound is not None:
            if self.lower_bound > self.upper_bound:
                raise ValueError("lower bound cannot exceed upper bound")
            if self.confidence_level is None:
                raise ValueError(
                    "confidence level is required when interval is present"
                )
        elif self.confidence_level is not None:
            raise ValueError("confidence level requires an interval")
        return self


class BenchmarkResult(DomainModel):
    experiment_id: UUID
    correctness: CorrectnessStatus
    metrics: tuple[AggregateMetric, ...] = ()
    warnings: tuple[str, ...] = ()

    @model_validator(mode="after")
    def unique_metrics(self) -> BenchmarkResult:
        if len({metric.metric for metric in self.metrics}) != len(self.metrics):
            raise ValueError("result metric names must be unique")
        return self


class Recommendation(DomainModel):
    session_id: UUID
    frontier: tuple[UUID, ...]
    selected_candidate_id: UUID | None = None
    evidence_experiment_ids: tuple[UUID, ...] = ()
    rationale: str = Field(min_length=1)
    warnings: tuple[str, ...] = ()
    validation_status: ValidationStatus = ValidationStatus.PENDING

    @model_validator(mode="after")
    def valid_selection(self) -> Recommendation:
        if len(set(self.frontier)) != len(self.frontier):
            raise ValueError("frontier candidate IDs must be unique")
        if (
            self.selected_candidate_id is not None
            and self.selected_candidate_id not in self.frontier
        ):
            raise ValueError("selected candidate must be on the frontier")
        if len(set(self.evidence_experiment_ids)) != len(self.evidence_experiment_ids):
            raise ValueError("evidence experiment IDs must be unique")
        return self
