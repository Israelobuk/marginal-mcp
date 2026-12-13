"""Typed, referentially safe persistence for Marginal domain records."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from contextlib import AbstractContextManager
from typing import Any, NoReturn, TypeVar, cast
from uuid import UUID

from pydantic import BaseModel

from marginal.errors import DomainError, ErrorCode
from marginal.schemas import (
    AggregateMetric,
    BenchmarkResult,
    Candidate,
    EnvironmentFingerprint,
    Experiment,
    ExperimentStatus,
    Measurement,
    OptimizationSession,
    Recommendation,
    Workload,
)
from marginal.storage.database import Database

T = TypeVar("T", bound=BaseModel)


def _payload(model: BaseModel) -> str:
    return model.model_dump_json()


def _decode(value: Any) -> str:
    return value if isinstance(value, str) else str(value)


def _canonical(model: BaseModel) -> str:
    return json.dumps(
        model.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    )


class Repository:
    """Repository enforcing ownership and compatibility on top of DuckDB."""

    def __init__(self, database: Database) -> None:
        self.database = database

    def transaction(self) -> AbstractContextManager[Any]:
        """Open an atomic, serialized batch for multiple repository calls."""
        return self.database.transaction()

    def put_workload(self, workload: Workload) -> Workload:
        with self.database.transaction() as conn:
            row = conn.execute(
                "SELECT payload FROM workloads WHERE workload_id = ?", [workload.id]
            ).fetchone()
            if row is not None and _decode(row[0]) != _payload(workload):
                self._invalid("workload IDs are immutable")
            conn.execute(
                "INSERT INTO workloads VALUES (?, CAST(? AS JSON)) ON CONFLICT(workload_id) DO NOTHING",
                [workload.id, _payload(workload)],
            )
        return workload

    def get_workload(self, workload_id: UUID) -> Workload:
        return self._get(
            "SELECT payload FROM workloads WHERE workload_id = ?",
            [workload_id],
            Workload,
            "workload",
        )

    def list_workloads(self) -> list[Workload]:
        return self._list(
            "SELECT payload FROM workloads ORDER BY workload_id", [], Workload
        )

    def put_session(self, session: OptimizationSession) -> OptimizationSession:
        with self.database.transaction() as conn:
            if not self._exists(conn, "workloads", "workload_id", session.workload_id):
                self._not_found("session workload was not found")
            if session.baseline_id is not None:
                self._require_candidate_owner(conn, session.baseline_id, session.id)
            existing = conn.execute(
                "SELECT workload_id FROM sessions WHERE session_id = ?", [session.id]
            ).fetchone()
            if existing is not None and existing[0] != session.workload_id:
                self._invalid("session workload is immutable")
            conn.execute(
                "INSERT INTO sessions VALUES (?, ?, CAST(? AS JSON)) "
                "ON CONFLICT(session_id) DO UPDATE SET payload = excluded.payload",
                [session.id, session.workload_id, _payload(session)],
            )
        return session

    def get_session(self, session_id: UUID) -> OptimizationSession:
        return self._get(
            "SELECT payload FROM sessions WHERE session_id = ?",
            [session_id],
            OptimizationSession,
            "session",
        )

    def list_sessions(self) -> list[OptimizationSession]:
        return self._list(
            "SELECT payload FROM sessions ORDER BY session_id", [], OptimizationSession
        )

    def put_candidate(self, candidate: Candidate) -> Candidate:
        with self.database.transaction() as conn:
            if not self._exists(conn, "sessions", "session_id", candidate.session_id):
                self._not_found("candidate session was not found")
            row = conn.execute(
                "SELECT payload FROM candidates WHERE candidate_id = ?", [candidate.id]
            ).fetchone()
            if row is not None and _decode(row[0]) != _payload(candidate):
                self._invalid("candidate IDs are immutable")
            conn.execute(
                "INSERT INTO candidates VALUES (?, ?, CAST(? AS JSON)) ON CONFLICT(candidate_id) DO NOTHING",
                [candidate.id, candidate.session_id, _payload(candidate)],
            )
        return candidate

    def get_candidate(self, candidate_id: UUID) -> Candidate:
        return self._get(
            "SELECT payload FROM candidates WHERE candidate_id = ?",
            [candidate_id],
            Candidate,
            "candidate",
        )

    def list_candidates(self, session_id: UUID) -> list[Candidate]:
        return self._list(
            "SELECT payload FROM candidates WHERE session_id = ? ORDER BY candidate_id",
            [session_id],
            Candidate,
        )

    def put_environment(self, environment: EnvironmentFingerprint) -> str:
        """Store or retrieve the canonical environment fingerprint."""
        fingerprint = hashlib.sha256(
            _canonical(environment).encode("utf-8")
        ).hexdigest()
        with self.database.transaction() as conn:
            row = conn.execute(
                "SELECT payload FROM environments WHERE fingerprint = ?", [fingerprint]
            ).fetchone()
            if row is not None and _decode(row[0]) != _payload(environment):
                self._invalid("environment fingerprint collision")
            conn.execute(
                "INSERT INTO environments VALUES (?, CAST(? AS JSON)) ON CONFLICT(fingerprint) DO NOTHING",
                [fingerprint, _payload(environment)],
            )
        return fingerprint

    def get_environment(self, fingerprint: str) -> EnvironmentFingerprint:
        return self._get(
            "SELECT payload FROM environments WHERE fingerprint = ?",
            [fingerprint],
            EnvironmentFingerprint,
            "environment",
        )

    def list_environments(self) -> list[EnvironmentFingerprint]:
        return self._list(
            "SELECT payload FROM environments ORDER BY fingerprint",
            [],
            EnvironmentFingerprint,
        )

    def put_experiment(self, experiment: Experiment) -> Experiment:
        with self.database.transaction() as conn:
            candidate = self._candidate_row(conn, experiment.candidate_id)
            if candidate is None:
                self._not_found("experiment candidate was not found")
            candidate_model = Candidate.model_validate_json(_decode(candidate[1]))
            if not self._exists(
                conn, "workloads", "workload_id", experiment.workload_id
            ):
                self._not_found("experiment workload was not found")
            session_row = conn.execute(
                "SELECT workload_id FROM sessions WHERE session_id = ?",
                [candidate_model.session_id],
            ).fetchone()
            if session_row is None or session_row[0] != experiment.workload_id:
                self._invalid(
                    "experiment workload does not belong to candidate session"
                )
            fingerprint = self._environment_fingerprint(experiment.environment)
            env_payload = _payload(experiment.environment)
            existing_env = conn.execute(
                "SELECT payload FROM environments WHERE fingerprint = ?", [fingerprint]
            ).fetchone()
            if existing_env is not None and _decode(existing_env[0]) != env_payload:
                self._invalid("environment fingerprint collision")
            conn.execute(
                "INSERT INTO environments VALUES (?, CAST(? AS JSON)) ON CONFLICT(fingerprint) DO NOTHING",
                [fingerprint, env_payload],
            )
            existing = conn.execute(
                "SELECT candidate_id, workload_id, session_id, environment_fingerprint, phase, split, seed, payload "
                "FROM experiments WHERE experiment_id = ?",
                [experiment.id],
            ).fetchone()
            if existing is not None:
                immutable = (
                    existing[0],
                    existing[1],
                    existing[2],
                    existing[3],
                    existing[4],
                    existing[5],
                    existing[6],
                )
                expected = (
                    experiment.candidate_id,
                    experiment.workload_id,
                    candidate_model.session_id,
                    fingerprint,
                    experiment.phase,
                    experiment.split,
                    experiment.seed,
                )
                if immutable != expected:
                    self._invalid(
                        "experiment identity and compatibility fields are immutable"
                    )
                old = Experiment.model_validate_json(_decode(existing[7]))
                if (
                    old.status
                    not in (ExperimentStatus.PENDING, ExperimentStatus.RUNNING)
                    and old != experiment
                ):
                    self._invalid("terminal experiment evidence is immutable")
            conn.execute(
                "INSERT INTO experiments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CAST(? AS JSON)) "
                "ON CONFLICT(experiment_id) DO UPDATE SET status = excluded.status, payload = excluded.payload",
                [
                    experiment.id,
                    experiment.candidate_id,
                    experiment.workload_id,
                    fingerprint,
                    candidate_model.session_id,
                    experiment.phase,
                    experiment.split,
                    experiment.seed,
                    experiment.status.value,
                    _payload(experiment),
                ],
            )
        return experiment

    def get_experiment(self, experiment_id: UUID) -> Experiment:
        return self._get(
            "SELECT payload FROM experiments WHERE experiment_id = ?",
            [experiment_id],
            Experiment,
            "experiment",
        )

    def list_experiments(
        self, session_id: UUID | None = None, candidate_id: UUID | None = None
    ) -> list[Experiment]:
        query = "SELECT payload FROM experiments"
        clauses: list[str] = []
        params: list[object] = []
        if session_id is not None:
            clauses.append("session_id = ?")
            params.append(session_id)
        if candidate_id is not None:
            clauses.append("candidate_id = ?")
            params.append(candidate_id)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        return self._list(query + " ORDER BY experiment_id", params, Experiment)

    def find_compatible_experiment(self, experiment: Experiment) -> Experiment | None:
        """Return only completed benchmark evidence with an exact compatibility key."""
        if experiment.phase != "benchmark":
            return None
        fingerprint = self._environment_fingerprint(experiment.environment)
        with self.database.transaction(write=False) as conn:
            row = conn.execute(
                "SELECT payload FROM experiments WHERE candidate_id = ? AND workload_id = ? "
                "AND environment_fingerprint = ? AND phase = ? AND split = ? AND seed = ? AND status = ? "
                "ORDER BY experiment_id LIMIT 1",
                [
                    experiment.candidate_id,
                    experiment.workload_id,
                    fingerprint,
                    experiment.phase,
                    experiment.split,
                    experiment.seed,
                    ExperimentStatus.COMPLETED.value,
                ],
            ).fetchone()
            return Experiment.model_validate_json(_decode(row[0])) if row else None

    def put_measurements(
        self, experiment_id: UUID, measurements: Iterable[Measurement]
    ) -> list[Measurement]:
        items = list(measurements)
        with self.database.transaction() as conn:
            experiment = self._experiment_row(conn, experiment_id)
            if experiment is None:
                self._not_found("measurement experiment was not found")
            for item in items:
                if item.experiment_id != experiment_id:
                    self._invalid(
                        "measurement experiment ID does not match batch owner"
                    )
                conn.execute(
                    "INSERT INTO measurements VALUES (?, ?, ?, CAST(? AS JSON)) "
                    "ON CONFLICT(experiment_id, metric, sample_index) DO NOTHING",
                    [experiment_id, item.metric, item.sample_index, _payload(item)],
                )
                row = conn.execute(
                    "SELECT payload FROM measurements WHERE experiment_id = ? AND metric = ? AND sample_index = ?",
                    [experiment_id, item.metric, item.sample_index],
                ).fetchone()
                if row is None:
                    self._not_found("measurement was not persisted")
                if _decode(row[0]) != _payload(item):
                    self._invalid("measurement key already contains different evidence")
        return items

    def list_measurements(self, experiment_id: UUID) -> list[Measurement]:
        return self._list(
            "SELECT payload FROM measurements WHERE experiment_id = ? ORDER BY metric, sample_index",
            [experiment_id],
            Measurement,
        )

    def put_aggregate(
        self, experiment_id: UUID, aggregate: AggregateMetric
    ) -> AggregateMetric:
        with self.database.transaction() as conn:
            if self._experiment_row(conn, experiment_id) is None:
                self._not_found("aggregate experiment was not found")
            existing = conn.execute(
                "SELECT payload FROM aggregates WHERE experiment_id = ? AND metric = ?",
                [experiment_id, aggregate.metric],
            ).fetchone()
            if existing is not None and _decode(existing[0]) != _payload(aggregate):
                self._invalid("aggregate evidence is immutable")
            conn.execute(
                "INSERT INTO aggregates VALUES (?, ?, CAST(? AS JSON)) "
                "ON CONFLICT(experiment_id, metric) DO NOTHING",
                [experiment_id, aggregate.metric, _payload(aggregate)],
            )
        return aggregate

    def list_aggregates(self, experiment_id: UUID) -> list[AggregateMetric]:
        return self._list(
            "SELECT payload FROM aggregates WHERE experiment_id = ? ORDER BY metric",
            [experiment_id],
            AggregateMetric,
        )

    def put_result(self, result: BenchmarkResult) -> BenchmarkResult:
        with self.database.transaction() as conn:
            if self._experiment_row(conn, result.experiment_id) is None:
                self._not_found("result experiment was not found")
            existing = conn.execute(
                "SELECT payload FROM results WHERE experiment_id = ?",
                [result.experiment_id],
            ).fetchone()
            if existing is not None and _decode(existing[0]) != _payload(result):
                self._invalid("result evidence is immutable")
            conn.execute(
                "INSERT INTO results VALUES (?, ?, CAST(? AS JSON)) "
                "ON CONFLICT(experiment_id) DO NOTHING",
                [result.experiment_id, result.correctness.value, _payload(result)],
            )
            for metric in result.metrics:
                existing_metric = conn.execute(
                    "SELECT payload FROM aggregates WHERE experiment_id = ? AND metric = ?",
                    [result.experiment_id, metric.metric],
                ).fetchone()
                if existing_metric is not None and _decode(
                    existing_metric[0]
                ) != _payload(metric):
                    self._invalid("aggregate evidence is immutable")
                conn.execute(
                    "INSERT INTO aggregates VALUES (?, ?, CAST(? AS JSON)) "
                    "ON CONFLICT(experiment_id, metric) DO NOTHING",
                    [result.experiment_id, metric.metric, _payload(metric)],
                )
        return result

    def get_result(self, experiment_id: UUID) -> BenchmarkResult:
        return self._get(
            "SELECT payload FROM results WHERE experiment_id = ?",
            [experiment_id],
            BenchmarkResult,
            "result",
        )

    def put_recommendation(self, recommendation: Recommendation) -> Recommendation:
        with self.database.transaction() as conn:
            if not self._exists(
                conn, "sessions", "session_id", recommendation.session_id
            ):
                self._not_found("recommendation session was not found")
            for candidate_id in recommendation.frontier:
                self._require_candidate_owner(
                    conn, candidate_id, recommendation.session_id
                )
            if recommendation.selected_candidate_id is not None:
                self._require_candidate_owner(
                    conn,
                    recommendation.selected_candidate_id,
                    recommendation.session_id,
                )
            for experiment_id in recommendation.evidence_experiment_ids:
                row = self._experiment_row(conn, experiment_id)
                if row is None or UUID(str(row[2])) != recommendation.session_id:
                    self._invalid("recommendation evidence must belong to its session")
            conn.execute(
                "INSERT INTO recommendations VALUES (?, CAST(? AS JSON)) "
                "ON CONFLICT(session_id) DO UPDATE SET payload = excluded.payload",
                [recommendation.session_id, _payload(recommendation)],
            )
        return recommendation

    def get_recommendation(self, session_id: UUID) -> Recommendation:
        return self._get(
            "SELECT payload FROM recommendations WHERE session_id = ?",
            [session_id],
            Recommendation,
            "recommendation",
        )

    def put_budget_snapshot(
        self, session_id: UUID, snapshot: dict[str, object]
    ) -> dict[str, object]:
        """Persist BudgetLedger.snapshot() for restart and interrupted-run recovery."""
        if snapshot.get("version") != 1:
            self._invalid("unsupported budget snapshot version")
        with self.database.transaction() as conn:
            if not self._exists(conn, "sessions", "session_id", session_id):
                self._not_found("budget session was not found")
            conn.execute(
                "INSERT INTO budget_snapshots VALUES (?, 1, CAST(? AS JSON)) "
                "ON CONFLICT(session_id) DO UPDATE SET version = excluded.version, payload = excluded.payload",
                [
                    session_id,
                    json.dumps(snapshot, sort_keys=True, separators=(",", ":")),
                ],
            )
        return snapshot

    def get_budget_snapshot(self, session_id: UUID) -> dict[str, object]:
        with self.database.transaction(write=False) as conn:
            row = conn.execute(
                "SELECT payload FROM budget_snapshots WHERE session_id = ?",
                [session_id],
            ).fetchone()
            if row is None:
                self._not_found("budget snapshot was not found")
            value = json.loads(_decode(row[0]))
            if not isinstance(value, dict) or value.get("version") != 1:
                self._invalid("stored budget snapshot is invalid")
            return cast(dict[str, object], value)

    def put_adaptive_decision(
        self, decision_id: UUID, session_id: UUID, payload: dict[str, object]
    ) -> dict[str, object]:
        """Append one explainable adaptive recommendation to the session history."""
        serialized = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        with self.database.transaction() as conn:
            if not self._exists(conn, "sessions", "session_id", session_id):
                self._not_found("adaptive decision session was not found")
            conn.execute(
                "INSERT INTO adaptive_decisions VALUES (?, ?, current_timestamp, CAST(? AS JSON))",
                [decision_id, session_id, serialized],
            )
        return payload

    def list_adaptive_decisions(
        self, session_id: UUID, *, limit: int = 100
    ) -> list[dict[str, object]]:
        """Read recent adaptive decisions in chronological order."""
        if not 1 <= limit <= 1000:
            raise ValueError("adaptive decision page size must be between 1 and 1000")
        with self.database.transaction(write=False) as conn:
            if not self._exists(conn, "sessions", "session_id", session_id):
                self._not_found("adaptive decision session was not found")
            rows = conn.execute(
                "SELECT decision_id, CAST(created_at AS VARCHAR), payload FROM adaptive_decisions WHERE session_id = "
                "? ORDER BY created_at DESC, decision_id DESC LIMIT ?",
                [session_id, limit],
            ).fetchall()
        return [
            {
                "decision_id": str(row[0]),
                "created_at": str(row[1]),
                "payload": cast(dict[str, object], json.loads(_decode(row[2]))),
            }
            for row in reversed(rows)
        ]

    def _get(self, query: str, params: list[object], model: type[T], name: str) -> T:
        with self.database.transaction(write=False) as conn:
            row = conn.execute(query, params).fetchone()
            if row is None:
                self._not_found(f"{name} was not found")
            return model.model_validate_json(_decode(row[0]))

    def _list(self, query: str, params: list[object], model: type[T]) -> list[T]:
        with self.database.transaction(write=False) as conn:
            return [
                model.model_validate_json(_decode(row[0]))
                for row in conn.execute(query, params).fetchall()
            ]

    @staticmethod
    def _exists(conn: Any, table: str, column: str, value: object) -> bool:
        return (
            conn.execute(
                f"SELECT 1 FROM {table} WHERE {column} = ?", [value]
            ).fetchone()
            is not None
        )

    def _require_candidate_owner(
        self, conn: Any, candidate_id: UUID, session_id: UUID
    ) -> None:
        row = conn.execute(
            "SELECT session_id FROM candidates WHERE candidate_id = ?", [candidate_id]
        ).fetchone()
        if row is None:
            self._not_found("candidate was not found")
        if UUID(str(row[0])) != session_id:
            self._invalid("candidate belongs to a different session")

    @staticmethod
    def _candidate_row(conn: Any, candidate_id: UUID) -> Any:
        return conn.execute(
            "SELECT session_id, payload FROM candidates WHERE candidate_id = ?",
            [candidate_id],
        ).fetchone()

    @staticmethod
    def _experiment_row(conn: Any, experiment_id: UUID) -> Any:
        return conn.execute(
            "SELECT payload, candidate_id, session_id FROM experiments WHERE experiment_id = ?",
            [experiment_id],
        ).fetchone()

    @staticmethod
    def _environment_fingerprint(environment: EnvironmentFingerprint) -> str:
        return hashlib.sha256(_canonical(environment).encode("utf-8")).hexdigest()

    @staticmethod
    def _invalid(message: str) -> None:
        raise DomainError(ErrorCode.INCOMPATIBLE_EVIDENCE, message)

    @staticmethod
    def _not_found(message: str) -> NoReturn:
        raise DomainError(ErrorCode.NOT_FOUND, message)
