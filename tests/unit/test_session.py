from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from marginal.core.session import (
    register,
    transition,
    transition_experiment,
    validate_metrics,
)
from marginal.errors import DomainError, ErrorCode
from marginal.schemas import Candidate, Experiment, OptimizationSession


def make_session() -> OptimizationSession:
    return OptimizationSession.model_validate(
        {
            "id": uuid4(),
            "name": "sort",
            "workload_id": uuid4(),
            "status": "created",
            "budget": {"max_trials": 4, "max_runtime_seconds": 8},
            "objectives": [
                {"metric": "latency", "unit": "ms", "direction": "minimize"}
            ],
            "constraints": [],
        }
    )


def make_candidate(session: OptimizationSession, value: object = True) -> Candidate:
    return Candidate.model_validate(
        {
            "id": uuid4(),
            "session_id": session.id,
            "implementation_ref": "native",
            "language": "python",
            "content_hash": "a" * 64,
            "configuration": {"option": value},
        }
    )


def test_registration_and_replay() -> None:
    session = make_session()
    candidate = make_candidate(session)
    updated, first = register(session, [], candidate, baseline=True)
    replay, resolved = register(
        updated, [first], make_candidate(session), baseline=True
    )
    assert resolved.id == first.id == updated.baseline_id
    assert replay == updated
    assert session.baseline_id is None
    with pytest.raises(DomainError):
        register(updated, [first], make_candidate(session, 1), baseline=True)


def test_foreign_and_terminal_mutations() -> None:
    session = make_session()
    with pytest.raises(DomainError) as exc:
        register(session, [], make_candidate(make_session()))
    assert exc.value.code == ErrorCode.NOT_FOUND
    with pytest.raises(DomainError):
        transition(session, "completed")
    running = transition(session, "running")
    for status in ("completed", "failed", "cancelled"):
        terminal = transition(running, status)
        with pytest.raises(DomainError):
            register(terminal, [], make_candidate(session))
        with pytest.raises(DomainError):
            transition(terminal, "running")


def test_terminal_experiment_cannot_restart() -> None:
    pending = Experiment.model_validate(
        {
            "id": uuid4(),
            "candidate_id": uuid4(),
            "workload_id": uuid4(),
            "environment": {
                "os": "test",
                "hardware": {},
                "runtime": {},
                "dependency_hash": "0" * 64,
                "measurement_scope": "process",
                "instrumentation_version": "1",
            },
            "seed": 0,
            "phase": "benchmark",
            "split": "search",
            "status": "pending",
        }
    )
    start = datetime.now(UTC)
    running = transition_experiment(pending, "running", start)
    terminal = transition_experiment(running, "timeout", start + timedelta(seconds=1))
    assert terminal.started_at == start
    assert terminal.finished_at == start + timedelta(seconds=1)
    with pytest.raises(DomainError):
        transition_experiment(terminal, "running", start)


def test_session_metrics_require_approved_units() -> None:
    session = make_session()
    validate_metrics(session, {"latency": "ms"})
    for registry in ({}, {"latency": "s"}):
        with pytest.raises(DomainError) as exc:
            validate_metrics(session, registry)
        assert exc.value.code == ErrorCode.INVALID_ARGUMENT
