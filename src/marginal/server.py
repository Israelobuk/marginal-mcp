"""MCP transport adapter for the local-first Marginal engine."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import math
import os
import stat
import threading
from collections import defaultdict
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, cast
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import anyio
import numpy as np
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from marginal.benchmark.evaluator import (
    DEFAULT_METRIC_REGISTRY,
    MetricRegistry,
    create_evaluator,
)
from marginal.config import MarginalConfig, PinnedManifest, load_config
from marginal.core.approval import ApprovalRegistry
from marginal.core.fingerprints import fingerprint
from marginal.core.orchestrator import Orchestrator
from marginal.discovery import DiscoveryService
from marginal.errors import DomainError, ErrorCode
from marginal.optimization.adaptive import (
    CategoricalParameter,
    FloatParameter,
    IntegerParameter,
    SearchParameter,
    SearchSpace,
)
from marginal.optimization.adaptive_experiment import AdaptiveBudget
from marginal.optimization.constraints import classify_constraints
from marginal.schemas import (
    AggregateMetric,
    BenchmarkResult,
    Candidate,
    Constraint,
    CorrectnessStatus,
    Experiment,
    ExperimentBudget,
    ExperimentStatus,
    Objective,
    OptimizationSession,
    Recommendation,
    SelectionPolicy,
    SessionStatus,
    ValidationStatus,
    Workload,
)
from marginal.statistics.comparison import compare_paired
from marginal.statistics.confidence import bootstrap_interval
from marginal.storage.database import Database
from marginal.storage.repository import Repository

_MAX_MANIFEST_BYTES = 64 * 1024 * 1024
_MAX_PAGE_SIZE = 100
_MAX_CURSOR_LENGTH = 256
_MAX_COMPARISON_CANDIDATES = 20
_LOGGER = logging.getLogger(__name__)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _SessionBudget(_StrictModel):
    max_trials: int = Field(gt=0)
    max_runtime_seconds: float = Field(gt=0, allow_inf_nan=False)

    @field_validator("max_runtime_seconds", mode="before")
    @classmethod
    def finite_json_number(cls, value: Any) -> float:
        # JSON clients commonly encode whole-valued numbers as integers. Accept
        # those while retaining strict rejection of booleans and numeric strings.
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            # ValueError is required here so Pydantic reports a validation error.
            raise ValueError(  # noqa: TRY004
                "max_runtime_seconds must be a finite JSON number"
            )
        try:
            parsed = float(value)
        except OverflowError as exc:
            raise ValueError(
                "max_runtime_seconds must be a finite JSON number"
            ) from exc
        if not math.isfinite(parsed):
            raise ValueError("max_runtime_seconds must be a finite JSON number")
        return parsed


class _AdaptiveExperimentBudget(_StrictModel):
    max_experiments: int = Field(gt=0, le=100_000)
    max_execution_seconds: float = Field(gt=0, allow_inf_nan=False)
    max_wallclock_seconds: float = Field(gt=0, allow_inf_nan=False)
    max_repetitions: int = Field(gt=0, le=10_000)
    minimum_confidence: float = Field(gt=0, lt=1, allow_inf_nan=False)
    minimum_expected_improvement_per_second: float = Field(ge=0, allow_inf_nan=False)
    exploration_mode: Literal["full_coverage", "budgeted_subset"] = "full_coverage"
    exploration_candidate_limit: int | None = Field(default=None, gt=0, le=100_000)
    minimum_practical_improvement: float = Field(default=0.0, ge=0, allow_inf_nan=False)


class _Selection(_StrictModel):
    type: Literal["lexicographic"]
    metrics: list[str] = Field(min_length=1)


class _AdaptiveFloatSpec(_StrictModel):
    kind: Literal["float"]
    name: str = Field(min_length=1)
    low: float = Field(allow_inf_nan=False)
    high: float = Field(allow_inf_nan=False)
    step: float = Field(gt=0, allow_inf_nan=False)


class _AdaptiveIntegerSpec(_StrictModel):
    kind: Literal["integer"]
    name: str = Field(min_length=1)
    low: int
    high: int
    step: int = Field(default=1, gt=0)


class _AdaptiveCategoricalSpec(_StrictModel):
    kind: Literal["categorical"]
    name: str = Field(min_length=1)
    choices: list[str | int | float | bool] = Field(min_length=1)


_AdaptiveParameterSpec = Annotated[
    _AdaptiveFloatSpec | _AdaptiveIntegerSpec | _AdaptiveCategoricalSpec,
    Field(discriminator="kind"),
]


def _tool_error(error: BaseException) -> ToolError:
    if isinstance(error, DomainError):
        code = error.code.value
        message = str(error).replace("\n", " ").strip()
    elif isinstance(error, (ValidationError, ValueError, TypeError, KeyError)):
        code = ErrorCode.INVALID_ARGUMENT.value
        message = "Invalid tool arguments."
    else:
        code = ErrorCode.STORAGE_ERROR.value
        message = "The requested operation could not be completed."
    return ToolError(f"[{code}] {message[:240]}")


def _guard[T](call: Callable[[], T]) -> T:
    try:
        return call()
    except (DomainError, ValidationError, ValueError, TypeError, KeyError) as exc:
        raise _tool_error(exc) from exc
    except Exception as exc:
        raise _tool_error(exc) from exc


async def _guard_async[T](call: Callable[[], Awaitable[T]]) -> T:
    try:
        return await call()
    except (DomainError, ValidationError, ValueError, TypeError, KeyError) as exc:
        raise _tool_error(exc) from exc
    except Exception as exc:
        raise _tool_error(exc) from exc


def _contained(path: Path, roots: tuple[Path, ...]) -> bool:
    return any(path == root or root in path.parents for root in roots)


def _read_pinned_manifest(
    config: MarginalConfig, pin: PinnedManifest
) -> dict[str, Any]:
    try:
        path = pin.path.resolve(strict=True)
        if not _contained(path, config.workspace_roots):
            raise DomainError(
                ErrorCode.NOT_APPROVED,
                "Approved manifest is outside configured workspace roots.",
            )
        with path.open("rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_MANIFEST_BYTES:
                raise DomainError(
                    ErrorCode.NOT_APPROVED, "Approved manifest is not a bounded file."
                )
            content = stream.read(_MAX_MANIFEST_BYTES + 1)
        if len(content) > _MAX_MANIFEST_BYTES:
            raise DomainError(
                ErrorCode.NOT_APPROVED, "Approved manifest is not a bounded file."
            )
    except DomainError:
        raise
    except OSError as exc:
        raise DomainError(
            ErrorCode.ARTIFACT_CHANGED, "Approved manifest is unavailable."
        ) from exc
    if hashlib.sha256(content).hexdigest() != pin.sha256:
        raise DomainError(
            ErrorCode.ARTIFACT_CHANGED, "Approved manifest content changed."
        )
    try:
        manifest = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DomainError(
            ErrorCode.INVALID_ARGUMENT, "Approved manifest is invalid JSON."
        ) from exc
    if (
        not isinstance(manifest, dict)
        or manifest.get("protocol_version") != 1
        or manifest.get("workload_id") != pin.id
        or not isinstance(manifest.get("candidates"), dict)
        or not isinstance(manifest.get("entrypoints"), dict)
        or not isinstance(manifest.get("splits"), dict)
        or not isinstance(manifest.get("metrics"), dict)
    ):
        raise DomainError(
            ErrorCode.INVALID_ARGUMENT, "Approved workload manifest is invalid."
        )
    return cast(dict[str, Any], manifest)


def _load_manifest_catalog(
    config: MarginalConfig,
    *,
    metric_registry: MetricRegistry = DEFAULT_METRIC_REGISTRY,
) -> tuple[dict[str, dict[str, Any]], dict[str, Workload], dict[str, str]]:
    manifests: dict[str, dict[str, Any]] = {}
    workloads: dict[str, Workload] = {}
    metric_units: dict[str, str] = {}
    for pin in config.approved_manifests:
        manifest = _read_pinned_manifest(config, pin)
        if manifest.get("adapter", "python") != config.execution_backend:
            raise DomainError(
                ErrorCode.NOT_APPROVED,
                "Approved workload adapter does not match the host execution backend.",
            )
        resource_limits = manifest.get("resource_limits", {})
        max_runtime = (
            resource_limits.get("max_runtime_seconds")
            if isinstance(resource_limits, dict)
            else None
        )
        if (
            not isinstance(resource_limits, dict)
            or set(resource_limits) - {"max_runtime_seconds"}
            or (
                max_runtime is not None
                and (
                    isinstance(max_runtime, bool)
                    or not isinstance(max_runtime, (int, float))
                    or not math.isfinite(max_runtime)
                    or max_runtime <= 0
                )
            )
        ):
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT,
                "Approved workload resource limits are invalid.",
            )
        metrics = manifest["metrics"]
        if (
            not isinstance(metrics, dict)
            or not metrics
            or any(
                not isinstance(name, str)
                or not name
                or not isinstance(unit, str)
                or not unit.strip()
                for name, unit in metrics.items()
            )
        ):
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT,
                "Approved workload metric definitions are invalid.",
            )
        for name, unit in metrics.items():
            metric_units.setdefault(name, unit)
        evaluator_spec = manifest.get("evaluator")
        if not isinstance(evaluator_spec, dict):
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT,
                "Approved workload evaluator specification is invalid.",
            )
        try:
            evaluator = create_evaluator(evaluator_spec, registry=metric_registry)
            evaluator_metrics = getattr(evaluator, "metric_names", ())
            evaluator_registry = getattr(evaluator, "registry", None)
            for metric in evaluator_metrics:
                if (
                    metric not in metrics
                    or evaluator_registry is None
                    or evaluator_registry.unit(metric) != metrics[metric]
                ):
                    raise ValueError(
                        "evaluator metrics must be declared with matching units"
                    )
        except (TypeError, ValueError) as exc:
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT,
                "Approved workload evaluator specification is unsupported.",
            ) from exc
        splits = manifest["splits"]
        if (
            not isinstance(splits, dict)
            or "optimization" not in splits
            or any(
                not isinstance(key, str) or not isinstance(value, str)
                for key, value in splits.items()
            )
        ):
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT,
                "Approved workload must define an optimization split.",
            )
        warmups = manifest.get("warmups")
        repetitions = manifest.get("repetitions")
        if (
            isinstance(warmups, bool)
            or not isinstance(warmups, int)
            or warmups < 0
            or isinstance(repetitions, bool)
            or not isinstance(repetitions, int)
            or repetitions < 1
        ):
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT,
                "Approved workload repetition settings are invalid.",
            )
        workload = Workload(
            id=uuid5(NAMESPACE_URL, f"marginal-workload:{pin.id}:{pin.sha256}"),
            manifest_ref=pin.id,
            content_hash=pin.sha256,
            warmups=warmups,
            repetitions=repetitions,
            dataset_ref=splits["optimization"],
            split="optimization",
            measurement_specs=metrics,
        )
        manifests[pin.id] = manifest
        workloads[pin.id] = workload
    if not manifests:
        raise DomainError(
            ErrorCode.NOT_APPROVED,
            "Host configuration contains no approved workload manifests.",
        )
    return manifests, workloads, metric_units


def _model_json(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(mode="json")


def _discovery_json(value: Any) -> Any:
    """Convert transport-neutral discovery values without exposing host paths."""
    if isinstance(value, UUID):
        return str(value)
    if is_dataclass(value):
        return {
            field.name: _discovery_json(getattr(value, field.name))
            for field in fields(value)
        }
    if isinstance(value, dict):
        return {str(key): _discovery_json(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_discovery_json(item) for item in value]
    return value


def _budget_view(repository: Repository, session_id: UUID) -> dict[str, Any]:
    snapshot = repository.get_budget_snapshot(session_id)
    return {
        "max_trials": snapshot["max_trials"],
        "max_runtime_seconds": snapshot["max_runtime_seconds"],
        "used_trials": snapshot["used_trials"],
        "charged_seconds": snapshot["charged_seconds"],
        "active_trial": snapshot["active_reservation_id"] is not None,
    }


def _remaining_seconds(
    session: OptimizationSession, snapshot: Mapping[str, Any]
) -> float:
    charged = snapshot.get("charged_seconds")
    if isinstance(charged, bool) or not isinstance(charged, (int, float)):
        raise DomainError(ErrorCode.STORAGE_ERROR, "Stored budget snapshot is invalid.")
    return max(0.0, session.budget.max_runtime_seconds - float(charged))


def _recommendation_payload(
    recommendation: Recommendation,
    infeasible: tuple[Any, ...] = (),
    indeterminate: tuple[Any, ...] = (),
) -> dict[str, Any]:
    result = _model_json(recommendation)
    result["status"] = (
        "estimated_frontier"
        if recommendation.frontier
        else "indeterminate"
        if indeterminate
        else "no_feasible_solution"
    )
    result["infeasible"] = [
        {
            "candidate_id": str(item.candidate_id),
            "status": item.status,
            "reasons": list(item.reasons),
        }
        for item in infeasible
    ]
    result["indeterminate"] = [
        {
            "candidate_id": str(item.candidate_id),
            "status": item.status,
            "reasons": list(item.reasons),
        }
        for item in indeterminate
    ]
    return result


def _compatibility_key(experiment: Experiment) -> str:
    return fingerprint(
        {
            "workload_id": str(experiment.workload_id),
            "environment": _model_json(experiment.environment),
            "split": experiment.split,
            "seed": experiment.seed,
        }
    )


def _cursor_decode(cursor: str | None, session_id: UUID) -> tuple[int, int]:
    if cursor is None:
        return 0, 0
    if len(cursor) > _MAX_CURSOR_LENGTH:
        raise DomainError(ErrorCode.INVALID_ARGUMENT, "Pagination cursor is invalid.")
    try:
        raw = base64.urlsafe_b64decode(
            cursor.encode("ascii") + b"=" * (-len(cursor) % 4)
        )
        payload = json.loads(raw)
        if (
            not isinstance(payload, dict)
            or payload.get("s") != str(session_id)
            or isinstance(payload.get("c"), bool)
            or not isinstance(payload.get("c"), int)
            or payload["c"] < 0
            or isinstance(payload.get("e"), bool)
            or not isinstance(payload.get("e"), int)
            or payload["e"] < 0
        ):
            raise ValueError
        return payload["c"], payload["e"]
    except (UnicodeEncodeError, ValueError, TypeError, json.JSONDecodeError) as exc:
        raise DomainError(
            ErrorCode.INVALID_ARGUMENT, "Pagination cursor is invalid."
        ) from exc


def _cursor_encode(
    session_id: UUID, candidate_offset: int, experiment_offset: int
) -> str:
    raw = json.dumps(
        {"s": str(session_id), "c": candidate_offset, "e": experiment_offset},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _validation_status(
    session: OptimizationSession, result: BenchmarkResult
) -> ValidationStatus:
    if result.correctness is CorrectnessStatus.FAILED:
        return ValidationStatus.FAILED
    if result.correctness is not CorrectnessStatus.PASSED:
        return ValidationStatus.INSUFFICIENT_EVIDENCE
    metrics: dict[str, AggregateMetric] = {item.metric: item for item in result.metrics}
    if any(item.metric not in metrics for item in session.objectives):
        return ValidationStatus.INSUFFICIENT_EVIDENCE
    assessments = classify_constraints(session.constraints, metrics)
    if any(item.status.value == "infeasible" for item in assessments):
        return ValidationStatus.FAILED
    if any(item.status.value != "feasible" for item in assessments):
        return ValidationStatus.INSUFFICIENT_EVIDENCE
    return ValidationStatus.CONFIRMED


def _encode_comparison(
    experiments: list[Experiment],
    results: Mapping[UUID, BenchmarkResult],
    repository: Repository,
    candidate_ids: list[UUID],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    baseline_id = candidate_ids[0]
    selected = [item for item in experiments if item.candidate_id in candidate_ids]
    grouped: dict[UUID, dict[str, dict[str, list[tuple[str, float, str]]]]] = (
        defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    )
    exclusions: list[dict[str, Any]] = []
    for experiment in selected:
        result = results.get(experiment.id)
        if result is None:
            exclusions.append(
                {"experiment_id": str(experiment.id), "reason": "missing result"}
            )
            continue
        if result.correctness is not CorrectnessStatus.PASSED:
            exclusions.append(
                {
                    "experiment_id": str(experiment.id),
                    "candidate_id": str(experiment.candidate_id),
                    "reason": f"correctness {result.correctness.value}",
                }
            )
            continue
        measurements = repository.list_measurements(experiment.id)
        for measurement in measurements:
            pair = measurement.pair_id or f"{experiment.id}:{measurement.sample_index}"
            grouped[experiment.candidate_id][measurement.metric][pair].append(
                (measurement.unit, measurement.value, measurement.measurement_scope)
            )

    metrics: list[dict[str, Any]] = []
    for candidate_id in candidate_ids[1:]:
        baseline_metrics = grouped.get(baseline_id, {})
        candidate_metrics = grouped.get(candidate_id, {})
        for metric in sorted(baseline_metrics.keys() & candidate_metrics.keys()):
            base_pairs = baseline_metrics[metric]
            candidate_pairs = candidate_metrics[metric]
            base_units = {row[0] for values in base_pairs.values() for row in values}
            candidate_units = {
                row[0] for values in candidate_pairs.values() for row in values
            }
            base_scopes = {row[2] for values in base_pairs.values() for row in values}
            candidate_scopes = {
                row[2] for values in candidate_pairs.values() for row in values
            }
            if (
                len(base_units) != 1
                or base_units != candidate_units
                or base_scopes != candidate_scopes
            ):
                exclusions.append(
                    {
                        "candidate_id": str(candidate_id),
                        "metric": metric,
                        "reason": "incompatible units or measurement scopes",
                    }
                )
                continue
            base_values = {
                pair: float(np.mean([row[1] for row in values]))
                for pair, values in base_pairs.items()
            }
            candidate_values = {
                pair: float(np.mean([row[1] for row in values]))
                for pair, values in candidate_pairs.items()
            }
            common_pairs = base_values.keys() & candidate_values.keys()
            if common_pairs:
                compared = compare_paired(
                    candidate_values,
                    base_values,
                    metric=metric,
                    unit=next(iter(base_units)),
                    beneficial_direction="lower",
                    seed=0,
                )
                interval = (
                    {
                        "lower": compared.interval.lower,
                        "upper": compared.interval.upper,
                        "confidence_level": compared.interval.confidence_level,
                        "method": compared.interval.method,
                    }
                    if compared.interval is not None
                    else None
                )
                metrics.append(
                    {
                        "baseline_candidate_id": str(baseline_id),
                        "candidate_id": str(candidate_id),
                        "metric": metric,
                        "unit": next(iter(base_units)),
                        "measurement_scope": next(iter(base_scopes)),
                        "effect_candidate_minus_baseline": compared.effect,
                        "paired": True,
                        "paired_count": compared.paired_count,
                        "interval": interval,
                        "warnings": list(compared.warnings),
                    }
                )
            else:
                candidate_raw = [
                    row[1] for values in candidate_pairs.values() for row in values
                ]
                baseline_raw = [
                    row[1] for values in base_pairs.values() for row in values
                ]
                if not candidate_raw or not baseline_raw:
                    continue
                candidate_ci = bootstrap_interval(
                    candidate_raw, resamples=10_000, seed=0
                )
                baseline_ci = bootstrap_interval(baseline_raw, resamples=10_000, seed=1)
                metrics.append(
                    {
                        "baseline_candidate_id": str(baseline_id),
                        "candidate_id": str(candidate_id),
                        "metric": metric,
                        "unit": next(iter(base_units)),
                        "measurement_scope": next(iter(base_scopes)),
                        "effect_candidate_minus_baseline": candidate_ci.estimate
                        - baseline_ci.estimate,
                        "paired": False,
                        "candidate_sample_count": len(candidate_raw),
                        "baseline_sample_count": len(baseline_raw),
                        "interval": {
                            "lower": candidate_ci.lower - baseline_ci.upper,
                            "upper": candidate_ci.upper - baseline_ci.lower,
                            "confidence_level": 0.95,
                            "method": "conservative difference of independent percentile bootstrap intervals",
                        },
                        "warnings": [
                            "No matching pair IDs; interval combines separate resampling intervals conservatively."
                        ],
                    }
                )
    return metrics, exclusions


def create_server(
    config_path: str | Path,
    *,
    metric_registry: MetricRegistry = DEFAULT_METRIC_REGISTRY,
) -> FastMCP:
    """Create a server with host-injected, already-approved metric implementations."""
    config = load_config(config_path)
    manifests, workloads, metric_units = _load_manifest_catalog(
        config, metric_registry=metric_registry
    )
    database = Database(config.database_path)
    repository = Repository(database)
    orchestrator = Orchestrator(
        repository,
        config,
        metric_units=metric_units,
        metric_registry=metric_registry,
    )
    approval = ApprovalRegistry(config)
    discovery = DiscoveryService(config, repository)

    @asynccontextmanager
    async def lifespan(_server: FastMCP) -> AsyncIterator[dict[str, str]]:
        try:
            yield {}
        finally:
            database.close()

    server = FastMCP(
        name="Marginal",
        instructions=(
            "Empirically compare only host-approved implementations and workloads. "
            "Tool requests cannot grant approval or provide paths, code, shell commands, or evaluators."
        ),
        lifespan=lifespan,
        log_level="WARNING",
    )

    @server.tool(
        description=(
            "List paginated metadata for host-approved workloads: logical IDs, metrics, "
            "splits and compatibility status. Read-only; does not execute code, approve "
            "workloads or disclose artifact paths."
        ),
        annotations=ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def list_workloads(limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        def operation() -> dict[str, Any]:
            page = discovery.list_workloads(limit=limit, cursor=cursor)
            return {
                "items": [_discovery_json(item) for item in page.items],
                "next_cursor": page.next_cursor,
                "page_limit": page.page_limit,
            }

        return _guard(operation)

    @server.tool(
        description=(
            "Describe one host-approved workload's protocol, metrics, units, splits, "
            "evaluation and supported candidate configurations. Read-only and path-free."
        ),
        annotations=ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def describe_workload(workload_ref: str) -> dict[str, Any]:
        return _guard(
            lambda: _discovery_json(discovery.describe_workload(workload_ref))
        )

    @server.tool(
        description=(
            "List approved candidates for a host-approved workload, including logical "
            "IDs, fingerprints and compatible-history availability. Read-only and path-free."
        ),
        annotations=ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def list_candidates(
        workload_ref: str, limit: int = 50, cursor: str | None = None
    ) -> dict[str, Any]:
        def operation() -> dict[str, Any]:
            page = discovery.list_candidates(workload_ref, limit=limit, cursor=cursor)
            return {
                "items": [_discovery_json(item) for item in page.items],
                "next_cursor": page.next_cursor,
                "page_limit": page.page_limit,
            }

        return _guard(operation)

    @server.tool(
        description=(
            "Create a durable optimization session for a workload ID listed in the host-owned "
            "approved manifest configuration. Objectives, constraints, and selection policy "
            "must use manifest-declared metrics and units. Does not execute candidate code."
        ),
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=False,
            openWorldHint=False,
        ),
    )
    def create_session(
        name: str,
        workload_id: str,
        objectives: list[Objective],
        budget: _SessionBudget,
        constraints: list[Constraint] | None = None,
        selection_policy: _Selection | None = None,
    ) -> dict[str, Any]:
        def operation() -> dict[str, Any]:
            workload = workloads.get(workload_id)
            if workload is None:
                raise DomainError(
                    ErrorCode.NOT_APPROVED, "Workload is not host-approved."
                )
            policy = (
                SelectionPolicy.model_validate(selection_policy.model_dump())
                if selection_policy is not None
                else None
            )
            session = OptimizationSession(
                id=uuid4(),
                name=name,
                workload_id=workload.id,
                objectives=tuple(objectives),
                constraints=tuple(constraints or ()),
                budget=ExperimentBudget.model_validate(budget.model_dump()),
                status=SessionStatus.CREATED,
                selection_policy=policy,
            )
            saved = orchestrator.create_session(session, workload)
            return {
                "session_id": str(saved.id),
                "workload_id": workload_id,
                "accepted_metrics": dict(workload.measurement_specs),
                "budget": _budget_view(repository, saved.id),
            }

        return _guard(operation)

    @server.tool(
        description=(
            "Register an implementation identifier and configuration already present in the "
            "host-pinned manifest. The host verifies pinned artifact bytes and stores the "
            "candidate; this tool cannot approve new files and does not execute code."
        ),
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def register_candidate(
        session_id: UUID,
        implementation_ref: str,
        configuration: dict[str, Any] | None = None,
        baseline: bool = False,
    ) -> dict[str, Any]:
        def operation() -> dict[str, Any]:
            session = repository.get_session(session_id)
            workload = repository.get_workload(session.workload_id)
            manifest = manifests.get(workload.manifest_ref)
            if manifest is None or implementation_ref not in manifest["candidates"]:
                raise DomainError(
                    ErrorCode.NOT_APPROVED,
                    "Candidate is not listed in the approved manifest.",
                )
            candidate_config = configuration or {}
            execution_map = manifest.get("execution", {})
            execution = (
                execution_map.get(implementation_ref, {})
                if isinstance(execution_map, dict)
                else {}
            )
            if not isinstance(execution, dict):
                raise DomainError(
                    ErrorCode.INVALID_ARGUMENT,
                    "Approved candidate execution metadata is invalid.",
                )
            snapshot = approval.approve_candidate(
                workload.manifest_ref, implementation_ref, candidate_config
            )
            candidate = Candidate(
                id=uuid5(
                    session.id,
                    f"{implementation_ref}:{snapshot.candidate_hash}:{fingerprint(candidate_config)}",
                ),
                session_id=session_id,
                implementation_ref=implementation_ref,
                language=str(
                    execution.get("language", manifest.get("language", "python"))
                ),
                configuration=candidate_config,
                content_hash=snapshot.candidate_hash,
            )
            registered = orchestrator.register_candidate(
                session_id, candidate, baseline=baseline
            )
            return {
                "candidate_id": str(registered.id),
                "implementation_ref": registered.implementation_ref,
                "content_hash": registered.content_hash,
                "approved": True,
                "baseline": session.baseline_id in (None, registered.id) and baseline,
            }

        return _guard(operation)

    async def run_bounded(
        session_id: UUID,
        candidate_id: UUID,
        *,
        request_id: str,
        phase: Literal["benchmark", "validation"],
        split: str,
        repetitions: int | None,
        seed: int | None,
    ) -> tuple[Experiment, BenchmarkResult]:
        session = repository.get_session(session_id)
        snapshot = repository.get_budget_snapshot(session_id)
        remaining = _remaining_seconds(session, snapshot)
        workload_record = repository.get_workload(session.workload_id)
        manifest = manifests[workload_record.manifest_ref]
        max_runtime = manifest.get("resource_limits", {}).get("max_runtime_seconds")
        if max_runtime is not None:
            remaining = min(remaining, float(max_runtime))
        if remaining <= 0:
            raise DomainError(
                ErrorCode.BUDGET_EXHAUSTED, "Runtime budget is exhausted."
            )
        cancelled = threading.Event()
        task = asyncio.create_task(
            asyncio.to_thread(
                orchestrator.benchmark,
                session_id,
                candidate_id,
                request_id=request_id,
                allowance_seconds=remaining,
                phase=phase,
                split=split,
                repetitions=repetitions,
                seed=seed,
                cancelled=cancelled.is_set,
            )
        )
        try:
            return await asyncio.shield(task)
        except anyio.get_cancelled_exc_class():
            cancelled.set()
            # Keep the handler alive until the worker callback terminates the process tree.
            with anyio.CancelScope(shield=True):
                try:
                    await asyncio.shield(task)
                except Exception:  # noqa: BLE001 - cancellation remains the caller-visible result.
                    _LOGGER.warning(
                        "Worker cleanup raised while handling cancellation."
                    )
            raise

    @server.tool(
        description=(
            "Execute one trial for a registered, host-approved candidate. Repetitions, seed, "
            "split, and maximum runtime are constrained by the pinned manifest and remaining "
            "session budget. A request ID makes retries idempotent. Cancellation is propagated "
            "to the local worker and the resulting charge is persisted."
        ),
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def benchmark(
        session_id: UUID,
        candidate_id: UUID,
        request_id: Annotated[str, Field(min_length=1, max_length=128)],
        ctx: Context,  # type: ignore[type-arg] # FastMCP requires the bare class annotation.
        repetitions: Annotated[int | None, Field(default=None, ge=1)] = None,
        seed: Annotated[int | None, Field(default=None, ge=0)] = None,
    ) -> dict[str, Any]:
        def validate_request() -> tuple[OptimizationSession, Workload]:
            session = repository.get_session(session_id)
            candidate = repository.get_candidate(candidate_id)
            if candidate.session_id != session_id:
                raise DomainError(
                    ErrorCode.NOT_FOUND, "Candidate does not belong to session."
                )
            workload = repository.get_workload(session.workload_id)
            manifest = manifests[workload.manifest_ref]
            if "optimization" not in manifest["splits"]:
                raise DomainError(
                    ErrorCode.NOT_APPROVED, "Optimization split is not host-approved."
                )
            snapshot = approval.approve_candidate(
                workload.manifest_ref,
                candidate.implementation_ref,
                candidate.configuration,
            )
            # This validates permitted seed and repetition bounds before any trial reservation.
            from marginal.benchmark.workload import load_workload

            load_workload(
                snapshot,
                "optimization",
                repetitions=repetitions,
                seed=seed,
                metric_registry=metric_registry,
            )
            return session, workload

        _session, _workload = _guard(validate_request)
        experiment, result = await _guard_async(
            lambda: run_bounded(
                session_id,
                candidate_id,
                request_id=request_id,
                phase="benchmark",
                split="optimization",
                repetitions=repetitions,
                seed=seed,
            )
        )
        return {
            "experiment_id": str(experiment.id),
            "status": experiment.status.value,
            "correctness": result.correctness.value,
            "metrics": [_model_json(item) for item in result.metrics],
            "warnings": list(result.warnings),
            "error_code": experiment.attempt_metadata.get("error_code"),
            "build_seconds": experiment.attempt_metadata.get("build_seconds"),
            "build_provenance": experiment.attempt_metadata.get("build_provenance"),
            "budget": _budget_view(repository, session_id),
        }

    @server.tool(
        description=(
            "Compare two or more candidates using persisted completed benchmark evidence from "
            "one compatible workload, environment, split, and seed group. Failed-correctness "
            "evidence is excluded. Uses paired intervals when pair IDs overlap and conservative "
            "independent intervals otherwise; does not execute code."
        ),
        annotations=ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def compare(
        session_id: UUID,
        candidate_ids: Annotated[
            list[UUID], Field(min_length=2, max_length=_MAX_COMPARISON_CANDIDATES)
        ],
        experiment_ids: Annotated[list[UUID] | None, Field(max_length=1000)] = None,
    ) -> dict[str, Any]:
        def operation() -> dict[str, Any]:
            if len(set(candidate_ids)) != len(candidate_ids):
                raise DomainError(
                    ErrorCode.INVALID_ARGUMENT, "Candidate IDs must be unique."
                )
            candidates = [repository.get_candidate(item) for item in candidate_ids]
            if any(item.session_id != session_id for item in candidates):
                raise DomainError(
                    ErrorCode.NOT_FOUND, "Candidate does not belong to session."
                )
            session = repository.get_session(session_id)
            allowed_candidates = set(candidate_ids)
            allowed_experiments = (
                set(experiment_ids) if experiment_ids is not None else None
            )
            experiments = [
                item
                for item in repository.list_experiments(session_id=session_id)
                if item.phase == "benchmark"
                and item.status is ExperimentStatus.COMPLETED
                and item.candidate_id in allowed_candidates
                and (allowed_experiments is None or item.id in allowed_experiments)
            ]
            if allowed_experiments is not None:
                found = {item.id for item in experiments}
                if found != allowed_experiments:
                    raise DomainError(
                        ErrorCode.INCOMPATIBLE_EVIDENCE,
                        "Requested experiments must be completed benchmarks from this session and candidate set.",
                    )
            by_key: dict[str, list[Experiment]] = defaultdict(list)
            for experiment in experiments:
                by_key[_compatibility_key(experiment)].append(experiment)
            candidate_counts: dict[str, set[UUID]] = {
                key: {item.candidate_id for item in values}
                for key, values in by_key.items()
            }
            compatible = [
                key
                for key, seen in candidate_counts.items()
                if seen == allowed_candidates
            ]
            if not compatible:
                raise DomainError(
                    ErrorCode.INCOMPATIBLE_EVIDENCE,
                    "No common completed evidence group covers every candidate.",
                )
            selected_key = min(
                compatible,
                key=lambda key: (-len(by_key[key]), key),
            )
            selected = by_key[selected_key]
            result_map: dict[UUID, BenchmarkResult] = {}
            for experiment in selected:
                try:
                    result_map[experiment.id] = repository.get_result(experiment.id)
                except DomainError as exc:
                    if exc.code is not ErrorCode.NOT_FOUND:
                        raise
            metrics, exclusions = _encode_comparison(
                selected, result_map, repository, candidate_ids
            )
            return {
                "session_id": str(session.id),
                "baseline_candidate_id": str(candidate_ids[0]),
                "compatible_experiment_ids": [str(item.id) for item in selected],
                "metrics": metrics,
                "exclusions": exclusions,
                "warnings": []
                if metrics
                else ["No comparable metric evidence was available."],
            }

        return _guard(operation)

    @server.tool(
        description=(
            "Analyze completed compatible evidence, apply the session's explicit constraints "
            "and objective policy, and persist the latest recommendation. Returns feasible, "
            "infeasible, and indeterminate candidates with evidence IDs. Does not execute code."
        ),
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def optimize(
        session_id: UUID, selection_policy: _Selection | None = None
    ) -> dict[str, Any]:
        def operation() -> dict[str, Any]:
            session = repository.get_session(session_id)
            if selection_policy is not None:
                policy = SelectionPolicy.model_validate(selection_policy.model_dump())
                session = OptimizationSession.model_validate(
                    {**session.model_dump(), "selection_policy": policy}
                )
                with repository.transaction():
                    repository.put_session(session)
            outcome = orchestrator.recommend(session_id)
            return _recommendation_payload(
                outcome.recommendation, outcome.infeasible, outcome.indeterminate
            )

        return _guard(operation)

    @server.tool(
        description=(
            "Suggest the next host-approved registered candidate to evaluate, or explain why "
            "the current trial/runtime budget or evidence leaves no useful action. This is a "
            "deterministic policy, not a prediction, and does not execute code."
        ),
        annotations=ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def suggest_experiment(session_id: UUID) -> dict[str, Any]:
        def operation() -> dict[str, Any]:
            session = repository.get_session(session_id)
            snapshot = repository.get_budget_snapshot(session_id)
            remaining_runtime = _remaining_seconds(session, snapshot)
            remaining_trials_raw = snapshot.get("max_trials", 0)
            used_trials_raw = snapshot.get("used_trials", 0)
            if not isinstance(remaining_trials_raw, int) or not isinstance(
                used_trials_raw, int
            ):
                raise DomainError(
                    ErrorCode.STORAGE_ERROR, "Stored budget snapshot is invalid."
                )
            remaining_trials = max(0, remaining_trials_raw - used_trials_raw)
            suggestion = orchestrator.suggest_experiment(session_id)
            stop_reason = None
            if suggestion.candidate_id is not None and remaining_runtime <= 0:
                stop_reason = "Runtime budget is exhausted."
            elif suggestion.candidate_id is not None and remaining_trials <= 0:
                stop_reason = "Trial budget is exhausted."
            return {
                "session_id": str(session_id),
                "candidate_id": str(suggestion.candidate_id)
                if suggestion.candidate_id
                else None,
                "rationale": stop_reason or suggestion.rationale,
                "budget_requirement": {
                    "remaining_trials": remaining_trials,
                    "maximum_available_runtime_seconds": remaining_runtime,
                },
                "stop_reason": stop_reason
                or (suggestion.rationale if suggestion.candidate_id is None else None),
            }

        return _guard(operation)

    @server.tool(
        description=(
            "Persist an explainable recommendation for the next approved candidate experiment. "
            "Select one objective declared by the session; full_coverage preserves exhaustive "
            "candidate coverage, while budgeted_subset explores only up to an explicit candidate cap "
            "and leaves the rest untested. Repetition proposals use confidence-adjusted normal "
            "expected improvement per estimated execution second and constraint feasibility. "
            "It proposes only; call benchmark separately to execute through existing approval "
            "and budget gates. Estimated cost and observed consumption are returned separately."
        ),
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=False,
            openWorldHint=False,
        ),
    )
    def suggest_adaptive_experiment(
        session_id: UUID,
        objective_metric: Annotated[str, Field(min_length=1)],
        budget: _AdaptiveExperimentBudget,
        seed: Annotated[int, Field(ge=0)] = 0,
    ) -> dict[str, Any]:
        def operation() -> dict[str, Any]:
            adaptive_budget = AdaptiveBudget(**budget.model_dump())
            return orchestrator.suggest_adaptive_experiment(
                session_id, objective_metric, adaptive_budget, seed=seed
            )

        return _guard(operation)

    @server.tool(
        description=(
            "Suggest one finite configuration for a host-approved implementation using its "
            "completed optimization-split evidence. Every point in the typed search space is "
            "checked against the pinned manifest. This returns a prediction only; it does not "
            "register candidates, execute code, or validate a recommendation."
        ),
        annotations=ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def suggest_adaptive_configuration(
        session_id: UUID,
        implementation_ref: Annotated[str, Field(min_length=1)],
        objective_metric: Annotated[str, Field(min_length=1)],
        parameter_specs: Annotated[
            list[_AdaptiveParameterSpec], Field(min_length=1, max_length=16)
        ],
        seed: Annotated[int, Field(ge=0)] = 0,
    ) -> dict[str, Any]:
        def operation() -> dict[str, Any]:
            parameters: list[SearchParameter] = []
            for spec in parameter_specs:
                if isinstance(spec, _AdaptiveFloatSpec):
                    parameters.append(
                        FloatParameter(spec.name, spec.low, spec.high, step=spec.step)
                    )
                elif isinstance(spec, _AdaptiveIntegerSpec):
                    parameters.append(
                        IntegerParameter(spec.name, spec.low, spec.high, step=spec.step)
                    )
                else:
                    parameters.append(
                        CategoricalParameter(spec.name, tuple(spec.choices))
                    )
            return orchestrator.suggest_adaptive_configuration(
                session_id,
                implementation_ref,
                SearchSpace(tuple(parameters)),
                objective_metric,
                seed=seed,
            )

        return _guard(operation)

    @server.tool(
        description=(
            "Run a fresh validation trial for a registered host-approved candidate on the "
            "manifest's independent holdout split. The manifest seed/repetition policy and "
            "remaining session budget control the run. Failed or uncertain validation never "
            "confirms a recommendation; cancellation is propagated to the worker."
        ),
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def validate(
        session_id: UUID,
        candidate_id: UUID,
        request_id: Annotated[str, Field(min_length=1, max_length=128)],
        ctx: Context,  # type: ignore[type-arg] # FastMCP requires the bare class annotation.
    ) -> dict[str, Any]:
        def validate_request() -> tuple[OptimizationSession, str]:
            session = repository.get_session(session_id)
            candidate = repository.get_candidate(candidate_id)
            if candidate.session_id != session_id:
                raise DomainError(
                    ErrorCode.NOT_FOUND, "Candidate does not belong to session."
                )
            workload = repository.get_workload(session.workload_id)
            manifest = manifests[workload.manifest_ref]
            splits = manifest["splits"]
            if "holdout" not in splits or splits["holdout"] == splits.get(
                "optimization"
            ):
                raise DomainError(
                    ErrorCode.NOT_APPROVED,
                    "Host manifest does not define an independent holdout split.",
                )
            # No caller-supplied split, seed, repetitions, or runtime is accepted.
            snapshot = approval.approve_candidate(
                workload.manifest_ref,
                candidate.implementation_ref,
                candidate.configuration,
            )
            from marginal.benchmark.workload import load_workload

            load_workload(snapshot, "holdout", metric_registry=metric_registry)
            return session, "holdout"

        session, split = _guard(validate_request)
        experiment, result = await _guard_async(
            lambda: run_bounded(
                session_id,
                candidate_id,
                request_id=request_id,
                phase="validation",
                split=split,
                repetitions=None,
                seed=None,
            )
        )
        status = _validation_status(session, result)
        recommendation = orchestrator.get_recommendation(session_id)
        if (
            recommendation is not None
            and recommendation.selected_candidate_id == candidate_id
        ):
            pending_warning = (
                "Frontier is an estimate over evaluated candidates; "
                "independent validation is pending."
            )
            warnings = [
                warning
                for warning in recommendation.warnings
                if warning != pending_warning
            ]
            if status is not ValidationStatus.CONFIRMED:
                warnings.append(f"Independent validation status: {status.value}.")
            updated = recommendation.model_copy(
                update={
                    "validation_status": status,
                    "warnings": tuple(warnings),
                    "evidence_experiment_ids": tuple(
                        dict.fromkeys(
                            (*recommendation.evidence_experiment_ids, experiment.id)
                        )
                    ),
                }
            )
            repository.put_recommendation(updated)
        return {
            "session_id": str(session_id),
            "candidate_id": str(candidate_id),
            "experiment_id": str(experiment.id),
            "execution_status": experiment.status.value,
            "correctness": result.correctness.value,
            "validation_status": status.value,
            "metrics": [_model_json(item) for item in result.metrics],
            "warnings": list(result.warnings),
            "budget": _budget_view(repository, session_id),
        }

    @server.tool(
        description=(
            "Read one session, its durable budget snapshot, candidates, paginated experiments, "
            "and latest recommendation. Cursor tokens are session-bound. This operation does "
            "not execute candidate code."
        ),
        annotations=ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def get_session(
        session_id: UUID,
        cursor: Annotated[str | None, Field(max_length=_MAX_CURSOR_LENGTH)] = None,
        limit: Annotated[int, Field(ge=1, le=_MAX_PAGE_SIZE)] = 50,
    ) -> dict[str, Any]:
        def operation() -> dict[str, Any]:
            session = repository.get_session(session_id)
            candidate_offset, experiment_offset = _cursor_decode(cursor, session_id)
            candidates = repository.list_candidates(session_id)
            experiments = repository.list_experiments(session_id=session_id)
            candidate_page = candidates[candidate_offset : candidate_offset + limit]
            experiment_page = experiments[experiment_offset : experiment_offset + limit]
            next_candidate = candidate_offset + len(candidate_page)
            next_experiment = experiment_offset + len(experiment_page)
            has_more = next_candidate < len(candidates) or next_experiment < len(
                experiments
            )
            try:
                recommendation = orchestrator.get_recommendation(session_id)
            except DomainError as exc:
                if exc.code is not ErrorCode.NOT_FOUND:
                    raise
                recommendation = None
            page_experiments: list[dict[str, Any]] = []
            for item in experiment_page:
                result = _result_or_none(repository, item.id)
                page_experiments.append(
                    {
                        **_model_json(item),
                        "result": _model_json(result) if result is not None else None,
                    }
                )
            return {
                "session": _model_json(session),
                "budget": _budget_view(repository, session_id),
                "candidates": [_model_json(item) for item in candidate_page],
                "experiments": page_experiments,
                "adaptive_decisions": repository.list_adaptive_decisions(
                    session_id, limit=100
                ),
                "recommendation": _model_json(recommendation)
                if recommendation
                else None,
                "next_cursor": (
                    _cursor_encode(session_id, next_candidate, next_experiment)
                    if has_more
                    else None
                ),
                "page_limit": limit,
            }

        return _guard(operation)

    return server


def _result_or_none(
    repository: Repository, experiment_id: UUID
) -> BenchmarkResult | None:
    try:
        return repository.get_result(experiment_id)
    except DomainError as exc:
        if exc.code is ErrorCode.NOT_FOUND:
            return None
        raise
