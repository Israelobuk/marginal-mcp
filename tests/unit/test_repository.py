"""Durable storage contract tests using temporary DuckDB files."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from marginal.errors import DomainError
from marginal.schemas import (
    AggregateMetric,
    BenchmarkResult,
    Candidate,
    CorrectnessStatus,
    Direction,
    Experiment,
    ExperimentBudget,
    ExperimentStatus,
    Measurement,
    Objective,
    OptimizationSession,
    Recommendation,
    SessionStatus,
    Workload,
)
from marginal.storage.database import Database
from marginal.storage.repository import Repository

HASH = "b" * 64


@pytest.fixture
def storage(tmp_path: Path):
    database = Database(tmp_path / "marginal.duckdb")
    yield database, Repository(database)
    database.close()


def records(session_id=None, workload_id=None):
    workload = Workload(
        id=workload_id or uuid4(),
        manifest_ref="benchmarks/sort",
        content_hash=HASH,
        warmups=1,
        repetitions=3,
        dataset_ref="data-v1",
        split="validation",
    )
    session = OptimizationSession(
        id=session_id or uuid4(),
        name="storage test",
        workload_id=workload.id,
        objectives=(
            Objective(metric="latency", direction=Direction.MINIMIZE, unit="ms"),
        ),
        budget=ExperimentBudget(max_trials=4, max_runtime_seconds=30.0),
        status=SessionStatus.CREATED,
    )
    candidate = Candidate(
        id=uuid4(),
        session_id=session.id,
        implementation_ref="src/candidate.py",
        language="python",
        configuration={"mode": "fast"},
        content_hash=HASH,
    )
    return workload, session, candidate


def experiment_for(workload: Workload, candidate: Candidate, **changes) -> Experiment:
    values = {
        "id": uuid4(),
        "candidate_id": candidate.id,
        "workload_id": workload.id,
        "environment": {
            "os": "test",
            "hardware": {"cpu": "fixture"},
            "runtime": {"python": "3.12"},
            "dependency_hash": HASH,
            "thread_limits": {},
            "measurement_scope": "worker",
            "instrumentation_version": "1",
        },
        "seed": 7,
        "phase": "benchmark",
        "split": "validation",
        "status": "pending",
    }
    values.update(changes)
    return Experiment(**values)


def save_parent(
    repo: Repository,
    workload: Workload,
    session: OptimizationSession,
    candidate: Candidate,
) -> None:
    repo.put_workload(workload)
    repo.put_session(session)
    repo.put_candidate(candidate)


def test_migration_fresh_reopen_and_typed_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "fresh.duckdb"
    workload, session, candidate = records()
    database = Database(path)
    repo = Repository(database)
    save_parent(repo, workload, session, candidate)
    exp = experiment_for(workload, candidate)
    repo.put_experiment(exp)
    repo.put_measurements(
        exp.id,
        [
            Measurement(
                experiment_id=exp.id,
                metric="latency",
                value=1.25,
                unit="ms",
                sample_index=0,
                input_id="row-1",
                pair_id="pair-1",
                measurement_scope="worker",
            )
        ],
    )
    metric = AggregateMetric(
        metric="latency", unit="ms", estimate=1.25, sample_count=1, method="median"
    )
    result = BenchmarkResult(
        experiment_id=exp.id,
        correctness=CorrectnessStatus.PASSED,
        metrics=(metric,),
    )
    repo.put_result(result)
    assert repo.list_aggregates(exp.id) == [metric]
    assert repo.get_result(exp.id).correctness == CorrectnessStatus.PASSED
    assert repo.list_measurements(exp.id)[0].input_id == "row-1"
    with pytest.raises(DomainError, match="immutable"):
        repo.put_result(result.model_copy(update={"warnings": ("changed",)}))
    with pytest.raises(DomainError, match="immutable"):
        repo.put_aggregate(exp.id, metric.model_copy(update={"estimate": 99.0}))
    database.close()

    reopened = Database(path)
    repo = Repository(reopened)
    assert repo.get_session(session.id) == session
    assert repo.get_candidate(candidate.id) == candidate
    assert repo.get_experiment(exp.id) == exp
    reopened.close()


def test_batch_rollback_leaves_no_partial_rows(storage) -> None:
    _, repo = storage
    workload, session, candidate = records()
    with pytest.raises(DomainError), repo.transaction():
        repo.put_workload(workload)
        repo.put_session(session)
        repo.put_candidate(candidate)
        raise RuntimeError("abort batch")
    with pytest.raises(DomainError, match="workload was not found"):
        repo.get_workload(workload.id)


def test_rejects_cross_session_candidate_mutation(storage) -> None:
    _, repo = storage
    workload, session, candidate = records()
    other = records(workload_id=workload.id)[1]
    repo.put_workload(workload)
    repo.put_session(session)
    repo.put_session(other)
    repo.put_candidate(candidate)
    with pytest.raises(DomainError, match="different session"):
        repo.put_recommendation(
            Recommendation(
                session_id=other.id,
                frontier=(candidate.id,),
                rationale="cross-session candidate",
            )
        )


def test_failed_attempt_remains_visible_and_incompatible_cache_is_not_reused(
    storage,
) -> None:
    _, repo = storage
    workload, session, candidate = records()
    save_parent(repo, workload, session, candidate)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    failed = experiment_for(
        workload,
        candidate,
        status=ExperimentStatus.FAILED,
        started_at=start,
        finished_at=start + timedelta(seconds=1),
    )
    repo.put_experiment(failed)
    assert repo.list_experiments(session_id=session.id) == [failed]
    assert repo.find_compatible_experiment(failed) is None

    complete = experiment_for(
        workload,
        candidate,
        status=ExperimentStatus.COMPLETED,
        started_at=start,
        finished_at=start + timedelta(seconds=1),
    )
    repo.put_experiment(complete)
    assert repo.find_compatible_experiment(complete) == complete
    incompatible = (
        complete.model_copy(update={"id": uuid4(), "seed": 8}),
        complete.model_copy(update={"id": uuid4(), "split": "holdout"}),
        complete.model_copy(update={"id": uuid4(), "phase": "validation"}),
        complete.model_copy(
            update={
                "id": uuid4(),
                "environment": complete.environment.model_copy(
                    update={"measurement_scope": "process"}
                ),
            }
        ),
    )
    assert all(repo.find_compatible_experiment(item) is None for item in incompatible)


def test_budget_snapshot_survives_reopen_and_failed_inflight_is_kept(
    tmp_path: Path,
) -> None:
    path = tmp_path / "budget.duckdb"
    workload, session, candidate = records()
    database = Database(path)
    repo = Repository(database)
    save_parent(repo, workload, session, candidate)
    snapshot = {
        "version": 1,
        "max_trials": 3,
        "max_runtime_seconds": 10.0,
        "used_trials": 1,
        "charged_seconds": 0.0,
        "active_reservation_id": "reservation",
        "entries": [
            {
                "reservation_id": "reservation",
                "request_id": "request",
                "allowance_seconds": 5.0,
                "status": "running",
                "charged_seconds": 0.0,
                "request_fingerprint": "abc",
            }
        ],
    }
    repo.put_budget_snapshot(session.id, snapshot)
    database.close()
    reopened = Database(path)
    restored = repo.__class__(reopened).get_budget_snapshot(session.id)
    assert restored == snapshot
    reopened.close()


def test_adaptive_decisions_are_append_only_and_persisted(storage) -> None:
    _database, repo = storage
    workload, session, candidate = records()
    save_parent(repo, workload, session, candidate)
    decision_id = uuid4()
    payload = {
        "candidate_id": str(candidate.id),
        "action": "explore",
        "rationale": "Initial candidate coverage.",
        "seed": 5,
        "budget": {"max_experiments": 10},
    }

    assert repo.put_adaptive_decision(decision_id, session.id, payload) == payload
    decisions = repo.list_adaptive_decisions(session.id)
    assert len(decisions) == 1
    assert decisions[0]["decision_id"] == str(decision_id)
    assert decisions[0]["payload"] == payload


def test_applied_migration_checksum_is_verified(tmp_path: Path) -> None:
    path = tmp_path / "migrated.duckdb"
    db = Database(path)
    db.close()
    raw = __import__("duckdb").connect(str(path))
    raw.execute("UPDATE schema_migrations SET checksum = 'tampered' WHERE version = 1")
    raw.close()
    with pytest.raises(DomainError, match="checksum"):
        Database(path)


def test_database_advisory_lock_contention_and_release(tmp_path: Path) -> None:
    path = tmp_path / "locked.duckdb"
    first = Database(path)
    with pytest.raises(DomainError, match="locked"):
        Database(path)
    first.close()
    second = Database(path)
    second.close()
