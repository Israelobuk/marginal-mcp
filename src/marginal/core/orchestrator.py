"""Durable local orchestration for approved optimization experiments."""

from __future__ import annotations

import json
import math
import os
import platform
import sys
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict
from datetime import UTC, datetime
from statistics import NormalDist
from typing import Literal, cast
from uuid import UUID, uuid4, uuid5

from marginal.benchmark.adapter import Adapter
from marginal.benchmark.docker_adapter import DockerAdapter, DockerLimits
from marginal.benchmark.engine import AdapterFactory, run_benchmark, to_domain_result
from marginal.benchmark.evaluator import DEFAULT_METRIC_REGISTRY, MetricRegistry
from marginal.benchmark.workload import load_workload
from marginal.config import MarginalConfig
from marginal.core.approval import ApprovalRegistry, ApprovedSnapshot
from marginal.core.budget import BudgetLedger
from marginal.core.fingerprints import fingerprint
from marginal.core.session import (
    register,
    require_mutable,
    transition,
    transition_experiment,
    validate_metrics,
)
from marginal.errors import DomainError, ErrorCode
from marginal.optimization.adaptive import (
    AdaptiveSearch,
    CandidateMetadata,
    SearchSpace,
    SearchValue,
    enumerate_configurations,
)
from marginal.optimization.adaptive_experiment import (
    AdaptiveBudget,
    ArmEvidence,
    recommend_experiment,
)
from marginal.optimization.constraints import ConstraintStatus, classify_constraints
from marginal.optimization.recommendation import (
    RecommendationOutcome,
    build_recommendation,
)
from marginal.optimization.search import ExperimentSuggestion, suggest_next_experiment
from marginal.schemas import (
    BenchmarkResult,
    Candidate,
    CorrectnessStatus,
    EnvironmentFingerprint,
    Experiment,
    ExperimentStatus,
    OptimizationSession,
    Recommendation,
    Workload,
)
from marginal.storage.repository import Repository


class Orchestrator:
    """Compose host approval, the worker, budgets, persistence and policies.

    Candidate code is executed only after the configured ApprovalRegistry has
    rechecked its pinned manifest and artifacts. Storage owns a single DuckDB
    connection and all writes are serialized by the repository transaction.
    """

    def __init__(
        self,
        repository: Repository,
        config: MarginalConfig,
        *,
        metric_units: Mapping[str, str],
        metric_registry: MetricRegistry = DEFAULT_METRIC_REGISTRY,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.repository = repository
        self._config = config
        self._metric_registry = metric_registry
        self._adapter_factory: AdapterFactory | None = None
        if config.execution_backend == "docker":
            if sys.platform != "linux":
                raise DomainError(
                    ErrorCode.UNSUPPORTED_PLATFORM,
                    "Docker execution has only been verified on Linux.",
                )
            policy = config.docker
            if policy is None:
                raise DomainError(
                    ErrorCode.INVALID_ARGUMENT,
                    "Docker execution requires a host-owned image policy.",
                )

            def create_docker_adapter(
                snapshot: ApprovedSnapshot,
                entrypoint: str,
                deadline: float,
                cancelled: Callable[[], bool],
            ) -> Adapter:
                manifest = json.loads(snapshot.manifest_bytes)
                execution = manifest.get("execution", {}).get(
                    snapshot.candidate_id, {"language": "python"}
                )
                if (
                    not isinstance(execution, dict)
                    or execution.get("language", "python") != "python"
                ):
                    raise DomainError(
                        ErrorCode.UNSUPPORTED_PLATFORM,
                        "The restricted Docker adapter currently supports Python workloads only",
                    )
                return DockerAdapter(
                    snapshot,
                    entrypoint,
                    policy.image,
                    deadline,
                    cancelled,
                    limits=DockerLimits(
                        cpus=policy.cpus,
                        memory_bytes=policy.memory_bytes,
                        pids=policy.pids,
                        tmpfs_bytes=policy.tmpfs_bytes,
                    ),
                )

            self._adapter_factory = create_docker_adapter
        self.approval = ApprovalRegistry(config)
        self.metric_units = dict(metric_units)
        self._clock = clock
        self._wall_clock = wall_clock
        self._lock = threading.RLock()
        self._ledgers: dict[UUID, BudgetLedger] = {}
        self.recover_interrupted()

    def create_session(
        self, session: OptimizationSession, workload: Workload
    ) -> OptimizationSession:
        if session.workload_id != workload.id:
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "Session workload does not match."
            )
        self._require_pinned_workload(workload)
        if session.status.value != "created":
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "New session must start in created state."
            )
        validate_metrics(session, workload.measurement_specs)
        with self._lock, self.repository.transaction():
            self.repository.put_workload(workload)
            self.repository.put_session(session)
            ledger = self._new_ledger(session)
            self.repository.put_budget_snapshot(session.id, ledger.snapshot())
            self._ledgers[session.id] = ledger
        return session

    def register_candidate(
        self, session_id: UUID, candidate: Candidate, *, baseline: bool = False
    ) -> Candidate:
        with self._lock:
            session = self.repository.get_session(session_id)
            require_mutable(session)
            if candidate.session_id != session_id:
                raise DomainError(
                    ErrorCode.NOT_FOUND, "Candidate does not belong to session."
                )
            workload = self.repository.get_workload(session.workload_id)
            self._require_pinned_workload(workload)
            snapshot = self.approval.approve_candidate(
                workload.manifest_ref,
                candidate.implementation_ref,
                candidate.configuration,
            )
            if snapshot.candidate_hash != candidate.content_hash:
                raise DomainError(
                    ErrorCode.ARTIFACT_CHANGED,
                    "Candidate hash does not match approval.",
                )
            if snapshot.manifest_hash != workload.content_hash:
                raise DomainError(
                    ErrorCode.ARTIFACT_CHANGED, "Workload hash does not match approval."
                )
            session, selected = register(
                session,
                self.repository.list_candidates(session_id),
                candidate,
                baseline=baseline,
            )
            with self.repository.transaction():
                self.repository.put_candidate(selected)
                self.repository.put_session(session)
            return selected

    def transition_session(
        self,
        session_id: UUID,
        status: Literal["running", "completed", "failed", "cancelled"],
    ) -> OptimizationSession:
        """Apply and persist a validated session lifecycle transition."""
        with self._lock:
            session = self.repository.get_session(session_id)
            if status in {"completed", "failed", "cancelled"} and any(
                experiment.status
                in {
                    ExperimentStatus.PENDING,
                    ExperimentStatus.RUNNING,
                }
                for experiment in self.repository.list_experiments(
                    session_id=session_id
                )
            ):
                raise DomainError(
                    ErrorCode.INVALID_ARGUMENT,
                    "Cannot seal a session with an in-flight experiment.",
                )
            updated = transition(session, status)
            with self.repository.transaction():
                self.repository.put_session(updated)
            return updated

    def benchmark(
        self,
        session_id: UUID,
        candidate_id: UUID,
        *,
        request_id: str,
        allowance_seconds: float,
        phase: Literal["benchmark", "validation"] = "benchmark",
        split: str = "optimization",
        repetitions: int | None = None,
        seed: int | None = None,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> tuple[Experiment, BenchmarkResult]:
        with self._lock:
            session = self.repository.get_session(session_id)
            require_mutable(session)
            candidate = self.repository.get_candidate(candidate_id)
            if candidate.session_id != session_id:
                raise DomainError(
                    ErrorCode.NOT_FOUND, "Candidate does not belong to session."
                )
            workload = self.repository.get_workload(session.workload_id)
            snapshot = self.approval.approve_candidate(
                workload.manifest_ref,
                candidate.implementation_ref,
                candidate.configuration,
            )
            if snapshot.candidate_hash != candidate.content_hash:
                raise DomainError(
                    ErrorCode.ARTIFACT_CHANGED,
                    "Candidate hash does not match approval.",
                )
            if snapshot.manifest_hash != workload.content_hash:
                raise DomainError(
                    ErrorCode.ARTIFACT_CHANGED, "Workload hash does not match approval."
                )

            approved_workload = load_workload(
                snapshot,
                split,
                repetitions=repetitions,
                seed=seed,
                metric_registry=self._metric_registry,
            )

            ledger = self._ledger(session)
            request_fingerprint = fingerprint(
                {
                    "session_id": str(session_id),
                    "candidate_id": str(candidate_id),
                    "phase": phase,
                    "split": split,
                    "repetitions": repetitions,
                    "seed": seed,
                    "manifest_hash": snapshot.manifest_hash,
                    "candidate_hash": snapshot.candidate_hash,
                    "data_hash": snapshot.data_hash,
                    "dependency_hash": snapshot.dependency_hash,
                }
            )
            # Resolve retries before enforcing the current adaptive ceiling. A
            # completed request has already consumed its slot; applying the
            # ceiling first can reject a legitimate idempotent retry as though
            # it were new work (for example, at complete budget exhaustion).
            try:
                prior_reservation = ledger.get_entry_by_request(request_id)
            except DomainError as exc:
                if exc.code is not ErrorCode.NOT_FOUND:
                    raise
                prior_reservation = None
            if prior_reservation is not None:
                reservation = ledger.reserve(
                    request_id,
                    max_runtime_seconds=prior_reservation.allowance_seconds,
                    request_fingerprint=request_fingerprint,
                )
                existing = self._experiment_for_request(session_id, request_id)
                if existing is None:
                    raise DomainError(
                        ErrorCode.INCOMPATIBLE_EVIDENCE,
                        "This request was reserved without a persisted experiment; it will not be executed again.",
                    )
                if existing.status is ExperimentStatus.RUNNING:
                    raise DomainError(
                        ErrorCode.BUDGET_EXHAUSTED,
                        "This request is already active and cannot be duplicated.",
                    )
                previous_result = self._get_result_or_none(existing.id)
                if previous_result is None:
                    raise DomainError(
                        ErrorCode.INCOMPATIBLE_EVIDENCE,
                        "This request was charged during recovery and has no persisted result.",
                    )
                return existing, previous_result

            allowance_seconds = self._enforce_adaptive_execution_budget(
                session_id,
                candidate_id,
                phase=phase,
                split=split,
                allowance_seconds=allowance_seconds,
                ledger=ledger,
            )
            reservation = ledger.reserve(
                request_id,
                max_runtime_seconds=allowance_seconds,
                request_fingerprint=request_fingerprint,
            )
            existing = self._experiment_for_request(session_id, request_id)
            if existing is not None and existing.status != ExperimentStatus.RUNNING:
                previous_result = self._get_result_or_none(existing.id)
                if previous_result is None:
                    raise DomainError(
                        ErrorCode.INCOMPATIBLE_EVIDENCE,
                        "This request was charged during recovery and has no completed result.",
                    )
                return existing, previous_result

            now = self._wall_clock()
            environment = self._environment(snapshot.dependency_hash)
            experiment = Experiment(
                id=uuid4(),
                candidate_id=candidate_id,
                workload_id=workload.id,
                environment=environment,
                seed=approved_workload.seed,
                phase=phase,
                split=split,
                status=ExperimentStatus.PENDING,
                attempt_metadata={"request_id": request_id},
            )
            running = transition_experiment(experiment, "running", now)
            if session.status.value == "created":
                session = transition(session, "running")
            try:
                with self.repository.transaction():
                    self.repository.put_budget_snapshot(session_id, ledger.snapshot())
                    self.repository.put_session(session)
                    self.repository.put_experiment(running)
            except BaseException:
                self._ledgers.pop(session_id, None)
                raise
            try:
                run = run_benchmark(
                    snapshot,
                    split=split,
                    repetitions=repetitions,
                    seed=seed,
                    deadline=reservation.deadline,
                    cancelled=cancelled,
                    adapter_factory=self._adapter_factory,
                    metric_registry=self._metric_registry,
                )
                domain_result, measurements = to_domain_result(running.id, run)
                charged = ledger.settle(reservation.reservation_id, status=run.status)
                terminal_status = (
                    ExperimentStatus.COMPLETED
                    if charged.status == "completed"
                    else ExperimentStatus(charged.status)
                )
                terminal_data = running.model_dump(mode="json")
                terminal_data["attempt_metadata"] = {
                    **dict(running.attempt_metadata),
                    "charged_seconds": charged.charged_seconds,
                    "sample_attempts": sum(not item.warmup for item in run.samples),
                    "startup_seconds": run.startup_seconds,
                    "setup_seconds": run.setup_seconds,
                    "teardown_seconds": run.teardown_seconds,
                    "build_seconds": run.build_seconds,
                    "build_provenance": run.build_provenance,
                    "error_code": run.error_code,
                    "failed_attempts": sum(
                        not item.warmup
                        and (item.status != "completed" or item.correctness is False)
                        for item in run.samples
                    ),
                    "warnings": list(domain_result.warnings),
                }
                terminal = Experiment.model_validate(
                    {
                        **terminal_data,
                        "status": terminal_status.value,
                        "finished_at": self._wall_clock(),
                    }
                )
                with self.repository.transaction():
                    self.repository.put_experiment(terminal)
                    self.repository.put_result(domain_result)
                    self.repository.put_measurements(running.id, measurements)
                    self.repository.put_budget_snapshot(session_id, ledger.snapshot())
                return terminal, domain_result
            except BaseException:
                # If persistence fails, reload on the next call. The durable
                # running reservation is recovered conservatively as failed.
                self._ledgers.pop(session_id, None)
                raise

    def _enforce_adaptive_execution_budget(
        self,
        session_id: UUID,
        candidate_id: UUID,
        *,
        phase: str,
        split: str,
        ledger: BudgetLedger,
        allowance_seconds: float,
    ) -> float:
        """Apply an enrolled adaptive plan at the candidate execution boundary."""
        decisions = self.repository.list_adaptive_decisions(session_id, limit=1)
        if not decisions:
            return allowance_seconds
        latest = cast(dict[str, object], decisions[-1]["payload"])
        config = latest.get("budget")
        if not isinstance(config, dict):
            raise DomainError(
                ErrorCode.STORAGE_ERROR, "Stored adaptive budget is invalid."
            )
        snapshot = ledger.snapshot()
        used_trials = cast(int, snapshot["used_trials"])
        charged_seconds = cast(float, snapshot["charged_seconds"])
        if used_trials >= int(config["max_experiments"]):
            raise DomainError(
                ErrorCode.BUDGET_EXHAUSTED,
                "Adaptive experiment-count budget is exhausted.",
            )
        if charged_seconds >= float(config["max_execution_seconds"]):
            raise DomainError(
                ErrorCode.BUDGET_EXHAUSTED,
                "Adaptive execution-time budget is exhausted.",
            )
        started_at = latest.get("adaptive_started_at")
        if not isinstance(started_at, str):
            raise DomainError(
                ErrorCode.STORAGE_ERROR, "Stored adaptive start time is invalid."
            )
        started = datetime.fromisoformat(started_at)
        elapsed = max(0.0, (self._wall_clock() - started).total_seconds())
        if elapsed >= float(config["max_wallclock_seconds"]):
            raise DomainError(
                ErrorCode.BUDGET_EXHAUSTED, "Adaptive wall-clock budget is exhausted."
            )
        remaining_wallclock = float(config["max_wallclock_seconds"]) - elapsed
        remaining_execution = float(config["max_execution_seconds"]) - charged_seconds
        allowance_seconds = min(
            allowance_seconds, remaining_wallclock, remaining_execution
        )
        if allowance_seconds <= 0:
            raise DomainError(
                ErrorCode.BUDGET_EXHAUSTED,
                "Adaptive budget cannot reserve another experiment.",
            )
        if phase == "benchmark" and split == "optimization":
            attempts = [
                experiment
                for experiment in self.repository.list_experiments(
                    session_id=session_id
                )
                if experiment.candidate_id == candidate_id
                and experiment.phase == "benchmark"
                and experiment.split == "optimization"
            ]
            if len(attempts) >= int(config["max_repetitions"]):
                raise DomainError(
                    ErrorCode.BUDGET_EXHAUSTED,
                    "Adaptive repetition limit is exhausted for this candidate.",
                )
        return allowance_seconds

    def recommend(
        self, session_id: UUID, *, exact_metrics: frozenset[str] = frozenset()
    ) -> RecommendationOutcome:
        session = self.repository.get_session(session_id)
        candidates = self.repository.list_candidates(session_id)
        experiments, results, incompatible_count = self._compatible_evidence(session_id)
        outcome = build_recommendation(
            session,
            candidates,
            experiments,
            results,
            exact_metrics=exact_metrics,
        )
        if incompatible_count:
            recommendation = Recommendation.model_validate(
                {
                    **outcome.recommendation.model_dump(mode="json"),
                    "warnings": [
                        *outcome.recommendation.warnings,
                        f"{incompatible_count} experiment(s) from incompatible environment, seed, or split groups were excluded.",
                    ],
                }
            )
            outcome = RecommendationOutcome(
                recommendation, outcome.infeasible, outcome.indeterminate
            )
        with self.repository.transaction():
            self.repository.put_recommendation(outcome.recommendation)
        return outcome

    def suggest_experiment(
        self, session_id: UUID, *, allowance_seconds: float | None = None
    ) -> ExperimentSuggestion:
        session = self.repository.get_session(session_id)
        candidates = self.repository.list_candidates(session_id)
        experiments, results, _ = self._compatible_evidence(session_id)
        budget = self._ledger(session)
        budget_snapshot = budget.snapshot()
        suggestion = suggest_next_experiment(
            session,
            candidates,
            experiments,
            results,
            remaining_trials=budget.max_trials
            - cast(int, budget_snapshot["used_trials"]),
            remaining_runtime_seconds=(
                budget.max_runtime_seconds
                - cast(float, budget_snapshot["charged_seconds"])
            ),
            trial_runtime_seconds=allowance_seconds,
        )
        return suggestion

    def suggest_adaptive_experiment(
        self,
        session_id: UUID,
        objective_metric: str,
        budget: AdaptiveBudget,
        *,
        seed: int = 0,
    ) -> dict[str, object]:
        """Persist an explainable cost-aware next experiment decision."""
        with self._lock:
            session = self.repository.get_session(session_id)
            require_mutable(session)
            history = self.repository.list_adaptive_decisions(session_id)
            budget_payload = asdict(budget)
            latest_payload = (
                cast(dict[str, object], history[-1]["payload"]) if history else {}
            )
            if history and latest_payload.get("budget") != budget_payload:
                raise DomainError(
                    ErrorCode.INVALID_ARGUMENT,
                    "Adaptive budget is immutable after the first decision.",
                )
            candidates = self.repository.list_candidates(session_id)
            experiments, compatible_results, _ = self._compatible_evidence(session_id)
            candidate_experiments: dict[UUID, list[Experiment]] = {
                candidate.id: [] for candidate in candidates
            }
            metric_results: dict[UUID, list[BenchmarkResult]] = {
                candidate.id: [] for candidate in candidates
            }
            costs: dict[UUID, list[float]] = {
                candidate.id: [] for candidate in candidates
            }
            for experiment in experiments:
                if (
                    experiment.candidate_id not in candidate_experiments
                    or experiment.phase != "benchmark"
                    or experiment.split != "optimization"
                ):
                    continue
                candidate_experiments[experiment.candidate_id].append(experiment)
                if experiment.id in compatible_results:
                    metric_results[experiment.candidate_id].append(
                        compatible_results[experiment.id]
                    )
                charged = experiment.attempt_metadata.get("charged_seconds")
                if (
                    isinstance(charged, (int, float))
                    and not isinstance(charged, bool)
                    and charged > 0
                ):
                    costs[experiment.candidate_id].append(float(charged))

            objective = next(
                (
                    item
                    for item in session.objectives
                    if item.metric == objective_metric
                ),
                None,
            )
            if objective is None:
                raise DomainError(
                    ErrorCode.INVALID_ARGUMENT,
                    "Adaptive objective must be declared by the session.",
                )

            def metric_summary(
                candidate_id: UUID, metric_name: str
            ) -> tuple[float | None, float | None]:
                summaries = [
                    metric
                    for result in metric_results[candidate_id]
                    for metric in result.metrics
                    if metric.metric == metric_name
                ]
                if not summaries:
                    return None, None
                estimates = [item.estimate for item in summaries]
                estimate = sum(estimates) / len(estimates)
                standard_error: float | None
                if len(estimates) > 1:
                    variance = sum((value - estimate) ** 2 for value in estimates) / (
                        len(estimates) - 1
                    )
                    standard_error = math.sqrt(variance / len(estimates))
                else:
                    item = summaries[0]
                    z_value = (
                        NormalDist().inv_cdf((1.0 + item.confidence_level) / 2.0)
                        if item.confidence_level is not None
                        else None
                    )
                    standard_error = (
                        (item.upper_bound - item.lower_bound) / (2.0 * z_value)
                        if item.lower_bound is not None
                        and item.upper_bound is not None
                        and z_value is not None
                        and z_value > 0
                        else None
                    )
                return estimate, standard_error

            arms: list[ArmEvidence] = []
            for candidate in candidates:
                objective_estimate, objective_se = metric_summary(
                    candidate.id, objective.metric
                )
                constraint_values: list[tuple[str, float, float | None]] = []
                for constraint in session.constraints:
                    constraint_estimate, constraint_se = metric_summary(
                        candidate.id, constraint.metric
                    )
                    if constraint_estimate is not None:
                        constraint_values.append(
                            (constraint.metric, constraint_estimate, constraint_se)
                        )
                constraint_observations = tuple(constraint_values)
                all_attempts = [
                    result
                    for experiment in candidate_experiments[candidate.id]
                    if (result := self._get_result_or_none(experiment.id)) is not None
                ]
                correctness: bool | None = (
                    all(
                        item.correctness is CorrectnessStatus.PASSED
                        for item in all_attempts
                    )
                    if all_attempts
                    else None
                )
                arms.append(
                    ArmEvidence(
                        candidate_id=str(candidate.id),
                        baseline=candidate.id == session.baseline_id,
                        repetitions=len(candidate_experiments[candidate.id]),
                        correctness_passed=correctness,
                        objective_estimate=objective_estimate,
                        objective_standard_error=objective_se,
                        constraint_observations=constraint_observations,
                        measured_cost_seconds=tuple(costs[candidate.id]),
                    )
                )

            snapshot = self._ledger(session).snapshot()
            used_experiments = cast(int, snapshot["used_trials"])
            used_runtime = cast(float, snapshot["charged_seconds"])
            effective_budget = AdaptiveBudget(
                max_experiments=min(
                    budget.max_experiments,
                    used_experiments
                    + max(0, self._ledger(session).max_trials - used_experiments),
                ),
                max_execution_seconds=min(
                    budget.max_execution_seconds,
                    used_runtime
                    + max(
                        0.0, self._ledger(session).max_runtime_seconds - used_runtime
                    ),
                ),
                max_wallclock_seconds=budget.max_wallclock_seconds,
                max_repetitions=budget.max_repetitions,
                minimum_confidence=budget.minimum_confidence,
                minimum_expected_improvement_per_second=budget.minimum_expected_improvement_per_second,
                exploration_mode=budget.exploration_mode,
                exploration_candidate_limit=budget.exploration_candidate_limit,
                minimum_practical_improvement=budget.minimum_practical_improvement,
            )
            elapsed_wallclock = 0.0
            if history:
                first_payload = cast(dict[str, object], history[0]["payload"])
                started_at = first_payload.get("adaptive_started_at")
                if not isinstance(started_at, str):
                    raise DomainError(
                        ErrorCode.STORAGE_ERROR,
                        "Stored adaptive start time is invalid.",
                    )
                first = datetime.fromisoformat(started_at)
                elapsed_wallclock = max(
                    0.0, (self._wall_clock() - first).total_seconds()
                )
            else:
                started_at = self._wall_clock().isoformat()
            constraints: tuple[tuple[str, Literal["<=", ">="], float], ...] = tuple(
                (
                    item.metric,
                    item.operator.value,
                    item.bound,
                )
                for item in session.constraints
            )
            decision = recommend_experiment(
                tuple(arms),
                objective_direction=objective.direction.value,
                constraint_limits=constraints,
                budget=effective_budget,
                used_experiments=used_experiments,
                used_execution_seconds=used_runtime,
                elapsed_wallclock_seconds=elapsed_wallclock,
                fallback_cost_seconds=max(
                    0.001,
                    session.budget.max_runtime_seconds / session.budget.max_trials,
                ),
                seed=seed,
            )
            payload = {
                **asdict(decision),
                "session_id": str(session_id),
                "primary_objective": {
                    "metric": objective.metric,
                    "unit": objective.unit,
                    "direction": objective.direction.value,
                },
                "budget": asdict(budget),
                "adaptive_started_at": started_at,
                "configuration": {
                    "seed": seed,
                    "policy": (
                        f"{budget.exploration_mode}; confidence-adjusted normal "
                        "expected improvement per estimated cost"
                    ),
                },
                "is_prediction": decision.action == "repeat",
                "empirically_validated": False,
            }
            saved = self.repository.put_adaptive_decision(uuid4(), session_id, payload)
            return saved

    def suggest_adaptive_configuration(
        self,
        session_id: UUID,
        implementation_ref: str,
        search_space: SearchSpace,
        objective_metric: str,
        *,
        seed: int = 0,
    ) -> dict[str, object]:
        """Suggest one host-approved configuration from completed optimization evidence.

        This path does not register or execute candidates. Every point in the finite
        caller space is checked against the host-pinned manifest before Optuna sees it.
        """
        with self._lock:
            session = self.repository.get_session(session_id)
            require_mutable(session)
            workload = self.repository.get_workload(session.workload_id)
            self._require_pinned_workload(workload)
            objective = next(
                (
                    item
                    for item in session.objectives
                    if item.metric == objective_metric
                ),
                None,
            )
            if objective is None:
                raise DomainError(
                    ErrorCode.INVALID_ARGUMENT,
                    "Adaptive objective must be declared by the session.",
                )

            configurations = enumerate_configurations(search_space, limit=256)
            snapshots: dict[str, tuple[dict[str, SearchValue], UUID, str]] = {}
            for raw_configuration in configurations:
                configuration = dict(raw_configuration)
                snapshot = self.approval.approve_candidate(
                    workload.manifest_ref, implementation_ref, configuration
                )
                if snapshot.manifest_hash != workload.content_hash:
                    raise DomainError(
                        ErrorCode.ARTIFACT_CHANGED,
                        "Workload hash does not match host approval.",
                    )
                candidate_id = uuid5(
                    session.id,
                    f"{implementation_ref}:{snapshot.candidate_hash}:{fingerprint(configuration)}",
                )
                snapshots[fingerprint(configuration)] = (
                    configuration,
                    candidate_id,
                    snapshot.candidate_hash,
                )

            ledger = self._ledger(session)
            budget = ledger.snapshot()
            used_trials = budget.get("used_trials")
            charged_seconds = budget.get("charged_seconds")
            if (
                isinstance(used_trials, bool)
                or not isinstance(used_trials, int)
                or isinstance(charged_seconds, bool)
                or not isinstance(charged_seconds, (int, float))
            ):
                raise DomainError(
                    ErrorCode.STORAGE_ERROR, "Stored budget snapshot is invalid."
                )
            remaining_trials = max(0, ledger.max_trials - used_trials)
            remaining_runtime = max(
                0.0, ledger.max_runtime_seconds - float(charged_seconds)
            )
            stop_reason: str | None = None
            if budget.get("active_reservation_id") is not None:
                stop_reason = "A benchmark trial is already active."
            elif remaining_trials <= 0:
                stop_reason = "Trial budget is exhausted."
            elif remaining_runtime <= 0:
                stop_reason = "Runtime budget is exhausted."
            if stop_reason is not None:
                return {
                    "session_id": str(session_id),
                    "implementation_ref": implementation_ref,
                    "configuration": None,
                    "candidate_id": None,
                    "content_hash": None,
                    "candidate_registered": False,
                    "is_prediction": False,
                    "empirically_validated": False,
                    "seeded_history_count": 0,
                    "stop_reason": stop_reason,
                    "remaining_trials": remaining_trials,
                    "remaining_runtime_seconds": remaining_runtime,
                }

            existing_candidates = {
                candidate.id: candidate
                for candidate in self.repository.list_candidates(session_id)
            }
            history: list[tuple[str, Experiment, BenchmarkResult, float]] = []
            for experiment in self.repository.list_experiments(session_id=session_id):
                if (
                    experiment.status is not ExperimentStatus.COMPLETED
                    or experiment.phase != "benchmark"
                    or experiment.split != "optimization"
                    or experiment.workload_id != workload.id
                ):
                    continue
                candidate = existing_candidates.get(experiment.candidate_id)
                if (
                    candidate is None
                    or candidate.implementation_ref != implementation_ref
                    or candidate.session_id != session_id
                ):
                    continue
                key = fingerprint(candidate.configuration)
                approved = snapshots.get(key)
                if (
                    approved is None
                    or candidate.id != approved[1]
                    or candidate.content_hash != approved[2]
                ):
                    continue
                charged = experiment.attempt_metadata.get("charged_seconds")
                if (
                    isinstance(charged, bool)
                    or not isinstance(charged, (int, float))
                    or not 0 < float(charged) < float("inf")
                ):
                    continue
                try:
                    result = self.repository.get_result(experiment.id)
                except DomainError as exc:
                    if exc.code is ErrorCode.NOT_FOUND:
                        continue
                    raise
                metric = next(
                    (
                        item
                        for item in result.metrics
                        if item.metric == objective_metric
                    ),
                    None,
                )
                if metric is None or metric.unit != objective.unit:
                    continue
                history.append((key, experiment, result, float(charged)))

            # TPE observations must share an environment and seed group. Pick the
            # largest optimization-only group deterministically.
            groups: dict[str, list[tuple[str, Experiment, BenchmarkResult, float]]] = {}
            for item in history:
                experiment = item[1]
                group_key = fingerprint(
                    {
                        "environment": experiment.environment.model_dump(mode="json"),
                        "workload_id": str(experiment.workload_id),
                        "split": experiment.split,
                        "seed": experiment.seed,
                    }
                )
                groups.setdefault(group_key, []).append(item)
            selected_history = (
                min(groups.values(), key=lambda values: (-len(values), values[0][0]))
                if groups
                else []
            )
            try:
                optimizer = AdaptiveSearch(
                    search_space,
                    seed=seed,
                    objective_direction=objective.direction.value,
                )
            except RuntimeError as exc:
                raise DomainError(
                    ErrorCode.UNSUPPORTED_PLATFORM,
                    "Adaptive suggestions require the optional Optuna dependency.",
                ) from exc
            for key, experiment, result, charged in selected_history:
                metric = next(
                    item for item in result.metrics if item.metric == objective_metric
                )
                metric_map = {item.metric: item for item in result.metrics}
                assessments = classify_constraints(
                    session.constraints,
                    metric_map,
                    correctness=result.correctness,
                )
                violations = tuple(
                    0.0 if assessment.status is ConstraintStatus.FEASIBLE else 1.0
                    for assessment in assessments
                )
                approved_config = snapshots[key]
                optimizer.seed_observation(
                    parameters=approved_config[0],
                    objective_value=metric.estimate,
                    evaluation_cost_seconds=charged,
                    constraint_violations=violations,
                    correctness_passed=result.correctness is CorrectnessStatus.PASSED,
                    candidate=CandidateMetadata(
                        candidate_id=str(experiment.candidate_id),
                        content_hash=approved_config[2],
                        experiment_id=str(experiment.id),
                    ),
                )
            runtime_allocation = remaining_runtime / max(1, remaining_trials)
            proposal = optimizer.propose(
                remaining_trials=remaining_trials,
                remaining_runtime_seconds=remaining_runtime,
                estimated_trial_runtime_seconds=runtime_allocation,
            )
            if proposal is None:
                return {
                    "session_id": str(session_id),
                    "implementation_ref": implementation_ref,
                    "configuration": None,
                    "candidate_id": None,
                    "content_hash": None,
                    "candidate_registered": False,
                    "is_prediction": False,
                    "empirically_validated": False,
                    "seeded_history_count": len(selected_history),
                    "stop_reason": optimizer.last_stop_reason,
                    "remaining_trials": remaining_trials,
                    "remaining_runtime_seconds": remaining_runtime,
                }
            key = fingerprint(dict(proposal.parameters))
            configuration, candidate_id, content_hash = snapshots[key]
            return {
                "session_id": str(session_id),
                "implementation_ref": implementation_ref,
                "configuration": configuration,
                "candidate_id": str(candidate_id),
                "content_hash": content_hash,
                "candidate_registered": candidate_id in existing_candidates,
                "is_prediction": True,
                "empirically_validated": False,
                "seeded_history_count": len(selected_history),
                "stop_reason": None,
                "remaining_trials": remaining_trials,
                "remaining_runtime_seconds": remaining_runtime,
            }

    def get_recommendation(self, session_id: UUID) -> Recommendation | None:
        return self.repository.get_recommendation(session_id)

    def recover_interrupted(self) -> None:
        """Mark persisted running work failed; BudgetLedger charges its allowance."""
        sessions = self.repository.list_sessions()
        for session in sessions:
            snapshot = self.repository.get_budget_snapshot(session.id)
            if snapshot is not None:
                ledger = BudgetLedger.from_snapshot(snapshot, clock=self._clock)
                if snapshot != ledger.snapshot():
                    with self.repository.transaction():
                        self.repository.put_budget_snapshot(
                            session.id, ledger.snapshot()
                        )
                self._ledgers[session.id] = ledger
        self._recover_running_experiments()

    def _recover_running_experiments(self, session_id: UUID | None = None) -> None:
        for experiment in self.repository.list_experiments(session_id=session_id):
            if experiment.status is ExperimentStatus.RUNNING:
                failed = Experiment.model_validate(
                    {
                        **experiment.model_dump(mode="json"),
                        "status": ExperimentStatus.FAILED.value,
                        "finished_at": self._wall_clock(),
                        "attempt_metadata": {
                            **dict(experiment.attempt_metadata),
                            "recovery": "interrupted; charged full reserved allowance",
                        },
                    }
                )
                with self.repository.transaction():
                    self.repository.put_experiment(failed)
                    self.repository.put_result(
                        BenchmarkResult(
                            experiment_id=experiment.id,
                            correctness=CorrectnessStatus.UNKNOWN,
                            warnings=("Interrupted experiment recovered as failed.",),
                        )
                    )

    def _compatible_evidence(
        self, session_id: UUID
    ) -> tuple[list[Experiment], dict[UUID, BenchmarkResult], int]:
        experiments = self.repository.list_experiments(session_id=session_id)
        buckets: dict[str, list[Experiment]] = {}
        for experiment in experiments:
            if (
                experiment.status is not ExperimentStatus.COMPLETED
                or experiment.phase != "benchmark"
            ):
                continue
            key = fingerprint(
                {
                    "environment": experiment.environment.model_dump(mode="json"),
                    "workload_id": str(experiment.workload_id),
                    "split": experiment.split,
                    "seed": experiment.seed,
                }
            )
            buckets.setdefault(key, []).append(experiment)
        compatible_key = (
            min(buckets, key=lambda key: (-len(buckets[key]), key)) if buckets else None
        )
        compatible_ids = (
            {experiment.id for experiment in buckets[compatible_key]}
            if compatible_key is not None
            else set()
        )
        results = {
            experiment.id: result
            for experiment in experiments
            if experiment.id in compatible_ids
            and (result := self._get_result_or_none(experiment.id)) is not None
        }
        return (
            experiments,
            results,
            sum(len(items) for key, items in buckets.items() if key != compatible_key),
        )

    def _get_result_or_none(self, experiment_id: UUID) -> BenchmarkResult | None:
        try:
            return self.repository.get_result(experiment_id)
        except DomainError as exc:
            if exc.code is ErrorCode.NOT_FOUND:
                return None
            raise

    def _require_pinned_workload(self, workload: Workload) -> None:
        pin = next(
            (
                item
                for item in self._config.approved_manifests
                if item.id == workload.manifest_ref
            ),
            None,
        )
        if pin is None or pin.sha256 != workload.content_hash:
            raise DomainError(
                ErrorCode.NOT_APPROVED, "Workload is not pinned by host configuration."
            )

    def _ledger(self, session: OptimizationSession) -> BudgetLedger:
        ledger = self._ledgers.get(session.id)
        if ledger is not None:
            return ledger
        snapshot = self.repository.get_budget_snapshot(session.id)
        ledger = (
            BudgetLedger.from_snapshot(snapshot, clock=self._clock)
            if snapshot is not None
            else self._new_ledger(session)
        )
        if snapshot is not None and snapshot != ledger.snapshot():
            with self.repository.transaction():
                self.repository.put_budget_snapshot(session.id, ledger.snapshot())
            self._recover_running_experiments(session.id)
        self._ledgers[session.id] = ledger
        return ledger

    def _new_ledger(self, session: OptimizationSession) -> BudgetLedger:
        return BudgetLedger(
            max_trials=session.budget.max_trials,
            max_runtime_seconds=session.budget.max_runtime_seconds,
            clock=self._clock,
        )

    def _experiment_for_request(
        self, session_id: UUID, request_id: str
    ) -> Experiment | None:
        return next(
            (
                experiment
                for experiment in self.repository.list_experiments(
                    session_id=session_id
                )
                if experiment.attempt_metadata.get("request_id") == request_id
            ),
            None,
        )

    @staticmethod
    def _environment(dependency_hash: str) -> EnvironmentFingerprint:
        return EnvironmentFingerprint(
            os=platform.platform(),
            hardware={
                "machine": platform.machine(),
                "processor": platform.processor() or "unknown",
                "cpu_count": os.cpu_count() or 1,
            },
            runtime={
                "python": sys.version,
                "implementation": platform.python_implementation(),
            },
            dependency_hash=dependency_hash,
            thread_limits={
                name: int(os.environ[name])
                for name in (
                    "OMP_NUM_THREADS",
                    "OPENBLAS_NUM_THREADS",
                    "MKL_NUM_THREADS",
                    "NUMEXPR_NUM_THREADS",
                    "VECLIB_MAXIMUM_THREADS",
                )
                if name in os.environ and os.environ[name].isdigit()
            },
            measurement_scope="worker_process_tree",
            instrumentation_version="marginal-profiler-v1",
        )
