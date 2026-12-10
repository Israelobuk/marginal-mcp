"""Durable local orchestration for approved optimization experiments."""

from __future__ import annotations

import os
import platform
import sys
import threading
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Literal, cast
from uuid import UUID, uuid4

from marginal.benchmark.engine import run_benchmark, to_domain_result
from marginal.benchmark.workload import load_workload
from marginal.config import MarginalConfig
from marginal.core.approval import ApprovalRegistry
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
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.repository = repository
        self._config = config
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
        validate_metrics(session, self.metric_units)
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
                snapshot, split, repetitions=repetitions, seed=seed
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
