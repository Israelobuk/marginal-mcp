"""Session transitions and candidate ownership rules, shared by repository callers."""

from collections.abc import Iterable, Mapping
from datetime import datetime
from uuid import UUID

from marginal.core.fingerprints import canonical_json
from marginal.errors import DomainError, ErrorCode
from marginal.schemas import (
    Candidate,
    Constraint,
    Experiment,
    Objective,
    OptimizationSession,
)

_TRANSITIONS = {
    "created": {"running", "cancelled"},
    "running": {"completed", "failed", "cancelled"},
}


def _update(session: OptimizationSession, **fields: object) -> OptimizationSession:
    data = session.model_dump(mode="json")
    data.update(fields)
    return OptimizationSession.model_validate(data)


def transition(session: OptimizationSession, status: str) -> OptimizationSession:
    if status not in _TRANSITIONS.get(session.status, set()):
        raise DomainError(ErrorCode.INVALID_ARGUMENT, "Invalid session transition.")
    return _update(session, status=status)


def require_mutable(session: OptimizationSession) -> None:
    if session.status not in _TRANSITIONS:
        raise DomainError(ErrorCode.INVALID_ARGUMENT, "Session is already sealed.")


def transition_experiment(
    experiment: Experiment, status: str, at: datetime
) -> Experiment:
    """Apply a single lifecycle step and preserve its actual wall-clock timestamp."""
    allowed = {
        "pending": {"running"},
        "running": {"completed", "failed", "timeout", "cancelled"},
    }
    if status not in allowed.get(experiment.status, set()):
        raise DomainError(ErrorCode.INVALID_ARGUMENT, "Invalid experiment transition.")
    data = experiment.model_dump(mode="json")
    data["status"] = status
    data["started_at" if status == "running" else "finished_at"] = at
    return Experiment.model_validate(data)


def require_owner(session_id: UUID, candidate: Candidate) -> None:
    if candidate.session_id != session_id:
        raise DomainError(ErrorCode.NOT_FOUND, "Candidate does not belong to session.")


def validate_metrics(
    session: OptimizationSession, approved_units: Mapping[str, str]
) -> None:
    """Bind both objectives and independent hard limits to the workload registry."""
    metrics: tuple[Objective | Constraint, ...] = (
        *session.objectives,
        *session.constraints,
    )
    for metric in metrics:
        if approved_units.get(metric.metric) != metric.unit:
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "Unknown metric or incompatible unit."
            )


def register(
    session: OptimizationSession,
    registered: Iterable[Candidate],
    candidate: Candidate,
    *,
    baseline: bool = False,
) -> tuple[OptimizationSession, Candidate]:
    """Resolve identical registrations and assign a single baseline atomically.

    Callers provide the complete session registry and persist both return values
    in one transaction. Approval must precede registration.
    """
    require_mutable(session)
    require_owner(session.id, candidate)
    selected = candidate
    config_key = canonical_json(candidate.model_dump(mode="json")["configuration"])
    for previous in registered:
        require_owner(session.id, previous)
        if (
            previous.content_hash == candidate.content_hash
            and canonical_json(previous.model_dump(mode="json")["configuration"])
            == config_key
            and previous.implementation_ref == candidate.implementation_ref
            and previous.language == candidate.language
        ):
            selected = previous
        elif previous.id == candidate.id:
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "Candidate ID already exists."
            )

    if baseline:
        if session.baseline_id not in (None, selected.id):
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "Session already has a baseline."
            )
        session = _update(session, baseline_id=selected.id)
    return session, selected
