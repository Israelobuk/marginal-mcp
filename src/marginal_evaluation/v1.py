"""Strict version 1 contracts for controlled agent evaluations.

These models describe evaluation inputs and evidence only. They never execute
agents or workloads and have no dependency on an LLM provider.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    field_validator,
    model_validator,
)

CONTRACT_VERSION: Literal["1.0"] = "1.0"
_HASH_RE = re.compile(r"^(?:sha256:)?[0-9a-fA-F]{64}$")
_SECRET_KEY_RE = re.compile(
    r"(?:api[_-]?key|access[_-]?token|refresh[_-]?token|secret|password|passwd|authorization|cookie|private[_-]?key|credential)",
    re.IGNORECASE,
)
_SECRET_VALUE_RE = re.compile(
    r"(?:\bsk-[A-Za-z0-9_-]{16,}\b|\bgh[pousr]_[A-Za-z0-9]{20,}\b|\bAKIA[0-9A-Z]{16}\b)"
)


class ContractModel(BaseModel):
    """Base for immutable, closed-world contract records."""

    model_config = ConfigDict(extra="forbid", frozen=True, validate_assignment=True)


class ComputationalCategory(StrEnum):
    ALGORITHMS = "algorithms"
    ML_INFERENCE = "ml_inference"
    DATABASES = "databases"
    NUMERICAL = "numerical"
    CONCURRENCY = "concurrency"
    DATA_PROCESSING = "data_processing"


class TaskType(StrEnum):
    BUG_FIX = "bug_fix"
    FEATURE_IMPLEMENTATION = "feature_implementation"
    REFACTORING = "refactoring"
    TEST_GENERATION = "test_generation"
    PERFORMANCE_OPTIMIZATION = "performance_optimization"
    CODE_EXPLANATION = "code_explanation"


# Kept as a convenient name for the six top-level computational categories.
TaskCategory = ComputationalCategory


class Difficulty(StrEnum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"
    EXPERT = "expert"


class MetricDirection(StrEnum):
    MINIMIZE = "minimize"
    MAXIMIZE = "maximize"


class ConstraintOperator(StrEnum):
    LE = "<="
    GE = ">="


class ConditionArm(StrEnum):
    A = "A"
    B = "B"
    C = "C"  # deterministic baseline


class TrialStatus(StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"


def _hash(value: str | None) -> str | None:
    if value is None:
        return None
    if not _HASH_RE.fullmatch(value):
        raise ValueError("must be a 64-character SHA-256 digest")
    return value.lower().removeprefix("sha256:")


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError("timestamp must include UTC timezone")
    return value.astimezone(UTC)


def _safe_path(value: str) -> str:
    if not value or len(value) > 512 or "\\" in value or "\x00" in value:
        raise ValueError("task file path must be a short relative POSIX path")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in ("", ".", "..") for part in value.split("/")):
        raise ValueError("task file path must not be absolute or traverse directories")
    if re.match(r"^[A-Za-z]:", value):
        raise ValueError("task file path must not contain a drive prefix")
    return value


def _safe_json(value: Any, *, depth: int = 0, counter: list[int] | None = None) -> Any:
    if counter is None:
        counter = [0]
    counter[0] += 1
    if counter[0] > 4096 or depth > 8:
        raise ValueError("JSON metadata exceeds size or nesting limits")
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("JSON numbers must be finite")
        return value
    if isinstance(value, str):
        if len(value) > 20_000:
            raise ValueError("JSON string exceeds 20000 characters")
        if _SECRET_VALUE_RE.search(value):
            raise ValueError(
                "secret-like value is not permitted in evaluation metadata"
            )
        return value
    if isinstance(value, Mapping):
        if len(value) > 1024 or any(not isinstance(key, str) for key in value):
            raise ValueError("JSON object keys must be strings and objects are bounded")
        clean: dict[str, Any] = {}
        for key, item in value.items():
            if len(key) > 128 or _SECRET_KEY_RE.search(key):
                raise ValueError("secret-like or oversized field name is not permitted")
            clean[key] = _safe_json(item, depth=depth + 1, counter=counter)
        return clean
    if isinstance(value, (tuple, list)):
        if len(value) > 1024:
            raise ValueError("JSON arrays are bounded to 1024 items")
        return tuple(
            _safe_json(item, depth=depth + 1, counter=counter) for item in value
        )
    raise ValueError(f"unsupported JSON value type: {type(value).__name__}")


def _safe_mapping(value: dict[str, Any]) -> dict[str, Any]:
    clean = _safe_json(value)
    if not isinstance(clean, dict):
        raise TypeError("metadata must be a JSON object")
    return clean


class TaskFile(ContractModel):
    path: str
    sha256: str
    role: Literal["input", "context"] = "input"

    _path = field_validator("path")(_safe_path)
    _sha = field_validator("sha256")(_hash)


class TaskProvenance(ContractModel):
    task_fingerprint: str
    manifest_fingerprint: str
    source_revision: str = Field(min_length=1, max_length=128)
    dataset_fingerprint: str | None = None
    source_uri: str | None = Field(default=None, max_length=2048)
    captured_at: datetime

    _task_hash = field_validator("task_fingerprint")(_hash)
    _manifest_hash = field_validator("manifest_fingerprint")(_hash)
    _dataset_hash = field_validator("dataset_fingerprint")(_hash)
    _captured_utc = field_validator("captured_at")(_utc)


class ObjectiveMetric(ContractModel):
    name: str = Field(min_length=1, max_length=100)
    direction: MetricDirection
    unit: str = Field(min_length=1, max_length=50)


class HardConstraint(ContractModel):
    metric: str = Field(min_length=1, max_length=100)
    operator: ConstraintOperator
    bound: StrictFloat
    unit: str = Field(min_length=1, max_length=50)

    @field_validator("bound")
    @classmethod
    def finite_bound(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("constraint bound must be finite")
        return value


class EvaluationDataRef(ContractModel):
    """Evaluator-owned data reference, deliberately separate from task files."""

    path: str
    sha256: str
    score_policy: str = Field(min_length=1, max_length=200)

    _path = field_validator("path")(_safe_path)
    _sha = field_validator("sha256")(_hash)


class EvaluationTask(ContractModel):
    contract_version: Literal["1.0"] = CONTRACT_VERSION
    task_id: UUID
    computational_category: ComputationalCategory
    task_type: TaskType | None = None
    title: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=20_000)
    initial_implementation: str = Field(min_length=1, max_length=100_000)
    permitted_modifications: tuple[str, ...] = Field(min_length=1, max_length=100)
    objective_metrics: tuple[ObjectiveMetric, ...] = Field(min_length=1, max_length=20)
    correctness_requirements: tuple[str, ...] = Field(min_length=1, max_length=100)
    hard_constraints: tuple[HardConstraint, ...] = Field(default=(), max_length=100)
    budget: EvaluationBudget
    optimization_dataset_ref: EvaluationDataRef
    independent_holdout_ref: EvaluationDataRef
    final_evaluation_ref: EvaluationDataRef
    environment_fingerprint: str
    difficulty: Difficulty
    seed: StrictInt = Field(ge=0, le=2**32 - 1)
    files: tuple[TaskFile, ...] = Field(default=(), max_length=100)
    provenance: TaskProvenance
    metadata: dict[str, Any] = Field(default_factory=dict)

    _metadata = field_validator("metadata")(_safe_mapping)
    _environment_hash = field_validator("environment_fingerprint")(_hash)

    @field_validator("permitted_modifications")
    @classmethod
    def safe_modification_paths(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        paths = tuple(_safe_path(path) for path in value)
        if len(paths) != len(set(paths)):
            raise ValueError("permitted modification paths must be unique")
        return paths

    @field_validator("correctness_requirements")
    @classmethod
    def bounded_correctness_requirements(
        cls, value: tuple[str, ...]
    ) -> tuple[str, ...]:
        if any(not item.strip() or len(item) > 2000 for item in value):
            raise ValueError("correctness requirements must be non-empty and bounded")
        return value

    @model_validator(mode="after")
    def unique_task_paths(self) -> EvaluationTask:
        paths = [file.path for file in self.files]
        if len(paths) != len(set(paths)):
            raise ValueError("task file paths must be unique")
        metric_names = [metric.name for metric in self.objective_metrics]
        if len(metric_names) != len(set(metric_names)):
            raise ValueError("objective metric names must be unique")
        data_refs = (
            self.optimization_dataset_ref,
            self.independent_holdout_ref,
            self.final_evaluation_ref,
        )
        if len({ref.path for ref in data_refs}) != len(data_refs):
            raise ValueError(
                "optimization, holdout, and final data refs must be separate"
            )
        visible_paths = {file.path for file in self.files}
        if visible_paths.intersection(ref.path for ref in data_refs):
            raise ValueError(
                "evaluator-owned data refs must not be agent-visible task files"
            )
        return self


class EvaluationManifest(ContractModel):
    contract_version: Literal["1.0"] = CONTRACT_VERSION
    manifest_id: UUID
    name: str = Field(min_length=1, max_length=200)
    tasks: tuple[EvaluationTask, ...] = Field(min_length=1, max_length=1000)
    manifest_fingerprint: str
    created_at: datetime

    _hash = field_validator("manifest_fingerprint")(_hash)
    _created_utc = field_validator("created_at")(_utc)

    @model_validator(mode="after")
    def task_fingerprints_match_manifest(self) -> EvaluationManifest:
        if any(
            t.provenance.manifest_fingerprint != self.manifest_fingerprint
            for t in self.tasks
        ):
            raise ValueError(
                "every task provenance manifest fingerprint must match the manifest"
            )
        ids = [task.task_id for task in self.tasks]
        if len(ids) != len(set(ids)):
            raise ValueError("manifest task ids must be unique")
        return self


class EvaluationBudget(ContractModel):
    """A declared budget scoped by its parent.

    On EvaluationTask this is the aggregate cap for that task in one condition.
    On ExperimentalCondition it is the aggregate cap across the entire arm;
    max_runtime_seconds and max_tokens_per_trial always remain per trial.
    """

    max_trials: StrictInt = Field(gt=0, le=10_000)
    max_runtime_seconds: StrictFloat = Field(gt=0, le=604_800)
    max_tokens_per_trial: StrictInt = Field(gt=0, le=10_000_000)
    max_total_tokens: StrictInt = Field(gt=0, le=100_000_000)
    max_cost_usd: StrictFloat = Field(gt=0, le=100_000)

    @field_validator("max_runtime_seconds", "max_cost_usd")
    @classmethod
    def finite_budget_number(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("budget values must be finite")
        return value

    @model_validator(mode="after")
    def tokens_cover_trials(self) -> EvaluationBudget:
        if self.max_total_tokens < self.max_tokens_per_trial:
            raise ValueError("total token budget must cover at least one trial")
        return self


class AgentConfiguration(ContractModel):
    configuration_id: str = Field(min_length=1, max_length=100)
    display_name: str = Field(min_length=1, max_length=200)
    agent_kind: Literal["model_agent", "deterministic_baseline"]
    model_name: str | None = Field(default=None, max_length=200)
    system_prompt_fingerprint: str | None = None
    implementation_fingerprint: str | None = None
    settings: dict[str, Any] = Field(default_factory=dict)

    _system_hash = field_validator("system_prompt_fingerprint")(_hash)
    _implementation_hash = field_validator("implementation_fingerprint")(_hash)
    _settings = field_validator("settings")(_safe_mapping)

    @model_validator(mode="after")
    def baseline_is_deterministic(self) -> AgentConfiguration:
        if self.agent_kind == "model_agent":
            if not self.model_name:
                raise ValueError("model agent must declare a model name")
            if not self.system_prompt_fingerprint:
                raise ValueError(
                    "model agent must declare its system prompt fingerprint"
                )
        if (
            self.agent_kind == "deterministic_baseline"
            and not self.implementation_fingerprint
        ):
            raise ValueError(
                "deterministic baseline requires an implementation fingerprint"
            )
        return self


class ExperimentalCondition(ContractModel):
    condition_id: str = Field(min_length=1, max_length=100)
    arm: ConditionArm
    label: str = Field(min_length=1, max_length=200)
    agent: AgentConfiguration
    matched_pair_key: str = Field(min_length=1, max_length=200)
    budget: EvaluationBudget

    @model_validator(mode="after")
    def arm_c_is_baseline(self) -> ExperimentalCondition:
        if (self.arm == ConditionArm.C) != (
            self.agent.agent_kind == "deterministic_baseline"
        ):
            raise ValueError(
                "condition C must be deterministic; A and B must be model agents"
            )
        return self


class CandidateArtifact(ContractModel):
    artifact_id: UUID
    trial_id: UUID
    relative_path: str
    sha256: str
    media_type: str = Field(min_length=1, max_length=100)
    size_bytes: StrictInt = Field(ge=0, le=100_000_000)

    _path = field_validator("relative_path")(_safe_path)
    _hash = field_validator("sha256")(_hash)


class TraceEvent(ContractModel):
    sequence: StrictInt = Field(ge=0, le=1_000_000)
    event_type: Literal["message", "tool_call", "tool_result", "status", "error"]
    timestamp: datetime
    content: str = Field(max_length=20_000)
    metadata: dict[str, Any] = Field(default_factory=dict)

    _timestamp_utc = field_validator("timestamp")(_utc)
    _metadata = field_validator("metadata")(_safe_mapping)

    @field_validator("content")
    @classmethod
    def no_secret_values(cls, value: str) -> str:
        if _SECRET_VALUE_RE.search(value):
            raise ValueError("secret-like values are not permitted in traces")
        return value


class AgentTrace(ContractModel):
    trace_id: UUID
    trial_id: UUID
    events: tuple[TraceEvent, ...] = Field(max_length=10_000)
    trace_fingerprint: str

    _hash = field_validator("trace_fingerprint")(_hash)

    @model_validator(mode="after")
    def ordered_events(self) -> AgentTrace:
        sequences = [event.sequence for event in self.events]
        if sequences != sorted(set(sequences)):
            raise ValueError(
                "trace event sequence numbers must be unique and increasing"
            )
        return self


class Trial(ContractModel):
    trial_id: UUID
    task_id: UUID
    task_fingerprint: str
    manifest_fingerprint: str
    condition_id: str = Field(min_length=1, max_length=100)
    arm: ConditionArm
    seed: StrictInt = Field(ge=0, le=2**32 - 1)
    status: TrialStatus
    started_at: datetime
    duration_seconds: StrictFloat = Field(ge=0, le=604_800)
    input_tokens: StrictInt | None = Field(default=None, ge=0, le=10_000_000)
    input_tokens_unavailable_reason: str | None = Field(
        default=None, min_length=1, max_length=500
    )
    output_tokens: StrictInt | None = Field(default=None, ge=0, le=10_000_000)
    output_tokens_unavailable_reason: str | None = Field(
        default=None, min_length=1, max_length=500
    )
    cost_usd: StrictFloat | None = Field(default=None, ge=0, le=100_000)
    cost_unavailable_reason: str | None = Field(
        default=None, min_length=1, max_length=500
    )
    artifact_ids: tuple[UUID, ...] = Field(default=(), max_length=100)
    trace_id: UUID | None = None
    provenance_fingerprint: str

    _started_utc = field_validator("started_at")(_utc)
    _task_hash = field_validator("task_fingerprint")(_hash)
    _manifest_hash = field_validator("manifest_fingerprint")(_hash)
    _prov_hash = field_validator("provenance_fingerprint")(_hash)

    @field_validator("duration_seconds", "cost_usd")
    @classmethod
    def finite_trial_number(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("trial measurements must be finite")
        return value

    @model_validator(mode="after")
    def usage_is_measured_or_explicitly_unavailable(self) -> Trial:
        for value, reason, label in (
            (
                self.input_tokens,
                self.input_tokens_unavailable_reason,
                "input token usage",
            ),
            (
                self.output_tokens,
                self.output_tokens_unavailable_reason,
                "output token usage",
            ),
            (self.cost_usd, self.cost_unavailable_reason, "cost telemetry"),
        ):
            if (value is None) == (reason is None):
                raise ValueError(
                    f"provide a measured value or an unavailable reason for {label}"
                )
        return self


class IndependentScore(ContractModel):
    score_id: UUID
    trial_id: UUID
    evaluator_id: str = Field(min_length=1, max_length=100)
    rubric_version: str = Field(min_length=1, max_length=100)
    score: StrictFloat = Field(ge=0, le=1)
    passed: bool
    blinded: Literal[True]
    rationale: str = Field(max_length=4000)
    metric_values: dict[str, StrictFloat] = Field(default_factory=dict, max_length=100)
    baseline_metric_values: dict[str, StrictFloat] = Field(
        default_factory=dict, max_length=100
    )
    objective_improvements: dict[str, StrictFloat] = Field(
        default_factory=dict, max_length=100
    )
    unavailable_metrics: dict[str, str] = Field(default_factory=dict, max_length=100)
    scored_at: datetime

    _scored_utc = field_validator("scored_at")(_utc)

    @field_validator("score")
    @classmethod
    def finite_score(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("score must be finite")
        return value

    @field_validator(
        "metric_values", "baseline_metric_values", "objective_improvements"
    )
    @classmethod
    def finite_metric_maps(cls, values: dict[str, float]) -> dict[str, float]:
        if any(not name.strip() or len(name) > 100 for name in values):
            raise ValueError("score metric names must be non-empty and bounded")
        if any(not math.isfinite(value) for value in values.values()):
            raise ValueError("score metrics must be finite")
        return values

    @field_validator("unavailable_metrics")
    @classmethod
    def bounded_metric_unavailability(cls, values: dict[str, str]) -> dict[str, str]:
        if any(
            not name.strip()
            or len(name) > 100
            or not reason.strip()
            or len(reason) > 500
            for name, reason in values.items()
        ):
            raise ValueError("unavailable metric names and reasons must be bounded")
        return values


class EvaluationResult(ContractModel):
    result_id: UUID
    task_id: UUID
    task_fingerprint: str
    manifest_fingerprint: str
    condition_id: str = Field(min_length=1, max_length=100)
    arm: ConditionArm
    trials: tuple[Trial, ...] = Field(min_length=1, max_length=10_000)
    scores: tuple[IndependentScore, ...] = Field(min_length=1, max_length=10_000)

    _task_hash = field_validator("task_fingerprint")(_hash)
    _manifest_hash = field_validator("manifest_fingerprint")(_hash)

    @model_validator(mode="after")
    def evidence_matches_result(self) -> EvaluationResult:
        if any(
            t.task_id != self.task_id
            or t.task_fingerprint != self.task_fingerprint
            or t.manifest_fingerprint != self.manifest_fingerprint
            or t.condition_id != self.condition_id
            or t.arm != self.arm
            for t in self.trials
        ):
            raise ValueError(
                "trial task, condition, and arm must match the evaluation result"
            )
        trial_ids = {trial.trial_id for trial in self.trials}
        if len(trial_ids) != len(self.trials):
            raise ValueError("trial ids must be unique within a result")
        if any(score.trial_id not in trial_ids for score in self.scores):
            raise ValueError("independent scores must refer to trials in this result")
        if len({score.trial_id for score in self.scores}) != len(self.scores):
            raise ValueError(
                "each result may contain at most one independent score per trial"
            )
        return self


class MetricValue(ContractModel):
    """A measured value or an explicit reason the field is unavailable."""

    value: StrictFloat | None = None
    unavailable_reason: str | None = Field(default=None, min_length=1, max_length=500)

    @field_validator("value")
    @classmethod
    def finite_metric_value(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("metric values must be finite")
        return value

    @model_validator(mode="after")
    def value_or_reason(self) -> MetricValue:
        if (self.value is None) == (self.unavailable_reason is None):
            raise ValueError("provide exactly one of value or unavailable_reason")
        return self


class MetricStatistics(ContractModel):
    mean: MetricValue
    median: MetricValue
    standard_deviation: MetricValue
    confidence_interval_lower: MetricValue
    confidence_interval_upper: MetricValue


class MetricEffect(ContractModel):
    metric: str = Field(min_length=1, max_length=100)
    unit: str = Field(min_length=1, max_length=50)
    condition_a: MetricStatistics
    condition_b: MetricStatistics
    absolute_effect_b_minus_a: MetricValue
    relative_effect_b_vs_a: MetricValue
    effect_size: MetricValue


class PairedBinaryComparison(ContractModel):
    """Pairwise wins, ties, losses for binary correctness or pass outcomes."""

    metric: str = Field(min_length=1, max_length=100)
    wins_b_over_a: StrictInt = Field(ge=0, le=10_000_000)
    ties: StrictInt = Field(ge=0, le=10_000_000)
    losses_b_to_a: StrictInt = Field(ge=0, le=10_000_000)
    n: StrictInt = Field(gt=0, le=10_000_000)

    @model_validator(mode="after")
    def counts_match_sample_size(self) -> PairedBinaryComparison:
        if self.wins_b_over_a + self.ties + self.losses_b_to_a != self.n:
            raise ValueError("paired binary wins, ties, and losses must sum to n")
        return self


class PairedComparison(ContractModel):
    comparison_id: UUID
    task_id: UUID
    seed: StrictInt = Field(ge=0, le=2**32 - 1)
    result_a_id: UUID
    result_b_id: UUID
    result_c_id: UUID | None = None
    n: StrictInt = Field(gt=0, le=10_000_000)
    metrics: tuple[MetricEffect, ...] = Field(default=(), max_length=100)
    paired_binary_comparisons: tuple[PairedBinaryComparison, ...] = Field(
        default=(), max_length=100
    )
    paired: Literal[True] = True
    pair_key: str = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def distinct_results(self) -> PairedComparison:
        ids = [self.result_a_id, self.result_b_id]
        if self.result_c_id is not None:
            ids.append(self.result_c_id)
        if len(ids) != len(set(ids)):
            raise ValueError("paired comparison result ids must be distinct")
        if any(binary.n != self.n for binary in self.paired_binary_comparisons):
            raise ValueError("paired binary sample size must match comparison n")
        metric_names = [metric.metric for metric in self.metrics]
        if len(metric_names) != len(set(metric_names)):
            raise ValueError("comparison metric names must be unique")
        return self


class TaskFingerprint(ContractModel):
    task_id: UUID
    task_fingerprint: str
    budget: EvaluationBudget

    _task_hash = field_validator("task_fingerprint")(_hash)


class EvaluationReport(ContractModel):
    contract_version: Literal["1.0"] = CONTRACT_VERSION
    report_id: UUID
    manifest_fingerprint: str
    task_fingerprints: tuple[TaskFingerprint, ...] = Field(default=(), max_length=1000)
    conditions: tuple[ExperimentalCondition, ...] = Field(max_length=3)
    results: tuple[EvaluationResult, ...] = Field(default=(), max_length=100_000)
    comparisons: tuple[PairedComparison, ...] = Field(default=(), max_length=100_000)
    generated_at: datetime
    report_fingerprint: str

    _manifest_hash = field_validator("manifest_fingerprint")(_hash)
    _report_hash = field_validator("report_fingerprint")(_hash)
    _generated_utc = field_validator("generated_at")(_utc)

    @model_validator(mode="after")
    def report_has_matched_arms_and_baseline(self) -> EvaluationReport:
        by_arm = {condition.arm: condition for condition in self.conditions}
        if set(by_arm) != {ConditionArm.A, ConditionArm.B, ConditionArm.C}:
            raise ValueError("report must include exactly conditions A, B, and C")
        if len({condition.condition_id for condition in self.conditions}) != 3:
            raise ValueError("condition ids must be unique")
        if (
            by_arm[ConditionArm.A].matched_pair_key
            != by_arm[ConditionArm.B].matched_pair_key
        ):
            raise ValueError("conditions A and B must share the matched pair key")
        result_by_id = {result.result_id: result for result in self.results}
        if len(result_by_id) != len(self.results):
            raise ValueError("result ids must be unique")
        task_hashes = {
            item.task_id: item.task_fingerprint for item in self.task_fingerprints
        }
        task_budgets = {item.task_id: item.budget for item in self.task_fingerprints}
        if len(task_hashes) != len(self.task_fingerprints):
            raise ValueError("report task fingerprint ids must be unique")
        if any(result.task_id not in task_hashes for result in self.results):
            raise ValueError("every result task must have a report task fingerprint")
        for result in self.results:
            expected = by_arm[result.arm]
            if result.condition_id != expected.condition_id:
                raise ValueError(
                    "result condition id does not match its report condition"
                )
            if result.manifest_fingerprint != self.manifest_fingerprint:
                raise ValueError(
                    "result manifest fingerprint does not match the report"
                )
            if result.task_fingerprint != task_hashes[result.task_id]:
                raise ValueError(
                    "result task fingerprint does not match the report task fingerprint"
                )
            task_budget = task_budgets[result.task_id]
            if len(result.trials) > task_budget.max_trials:
                raise ValueError("task trial count exceeds its per-condition budget")
            task_tokens = sum(
                value
                for trial in result.trials
                for value in (trial.input_tokens, trial.output_tokens)
                if value is not None
            )
            if task_tokens > task_budget.max_total_tokens:
                raise ValueError("task token usage exceeds its aggregate budget")
            task_cost = sum(
                trial.cost_usd for trial in result.trials if trial.cost_usd is not None
            )
            if task_cost > task_budget.max_cost_usd:
                raise ValueError("task cost exceeds its aggregate budget")
            if any(
                trial.duration_seconds > task_budget.max_runtime_seconds
                or (
                    trial.input_tokens is not None
                    and trial.input_tokens > task_budget.max_tokens_per_trial
                )
                or (
                    trial.output_tokens is not None
                    and trial.output_tokens > task_budget.max_tokens_per_trial
                )
                or (
                    trial.cost_usd is not None
                    and trial.cost_usd > task_budget.max_cost_usd
                )
                or (
                    trial.input_tokens is not None
                    and trial.output_tokens is not None
                    and trial.input_tokens + trial.output_tokens
                    > task_budget.max_tokens_per_trial
                )
                for trial in result.trials
            ):
                raise ValueError("trial measurements exceed the condition budget")
        for arm, condition in by_arm.items():
            arm_results = [result for result in self.results if result.arm == arm]
            arm_trials = [trial for result in arm_results for trial in result.trials]
            if len(arm_trials) > condition.budget.max_trials:
                raise ValueError("arm trial count exceeds the condition budget")
            known_total_tokens = sum(
                value
                for trial in arm_trials
                for value in (trial.input_tokens, trial.output_tokens)
                if value is not None
            )
            if known_total_tokens > condition.budget.max_total_tokens:
                raise ValueError("arm token usage exceeds the total condition budget")
            known_total_cost = sum(
                trial.cost_usd for trial in arm_trials if trial.cost_usd is not None
            )
            if known_total_cost > condition.budget.max_cost_usd:
                raise ValueError("arm cost exceeds the total condition budget")
        for comparison in self.comparisons:
            if comparison.task_id not in {r.task_id for r in self.results}:
                raise ValueError("comparison task is absent from report results")
            for result_id, arm in (
                (comparison.result_a_id, ConditionArm.A),
                (comparison.result_b_id, ConditionArm.B),
            ):
                target = result_by_id.get(result_id)
                if (
                    target is None
                    or target.task_id != comparison.task_id
                    or target.arm != arm
                ):
                    raise ValueError(
                        "comparison must reference matching A and B results"
                    )
            if comparison.result_c_id is not None:
                target = result_by_id.get(comparison.result_c_id)
                if (
                    target is None
                    or target.task_id != comparison.task_id
                    or target.arm != ConditionArm.C
                ):
                    raise ValueError(
                        "comparison C reference must match its baseline result"
                    )
            result_a = result_by_id[comparison.result_a_id]
            result_b = result_by_id[comparison.result_b_id]
            seeds_a = {trial.seed for trial in result_a.trials}
            seeds_b = {trial.seed for trial in result_b.trials}
            if comparison.seed not in seeds_a or comparison.seed not in seeds_b:
                raise ValueError(
                    "paired comparison seed must be present in both A and B results"
                )
            if comparison.n > len(seeds_a.intersection(seeds_b)):
                raise ValueError("comparison n exceeds the number of matched A/B seeds")
            if comparison.pair_key != by_arm[ConditionArm.A].matched_pair_key:
                raise ValueError(
                    "comparison pair key must match the A/B condition pair"
                )
            if comparison.result_c_id is not None:
                result_c = result_by_id[comparison.result_c_id]
                if comparison.seed not in {trial.seed for trial in result_c.trials}:
                    raise ValueError(
                        "baseline comparison seed must be present in the C result"
                    )
        return self
