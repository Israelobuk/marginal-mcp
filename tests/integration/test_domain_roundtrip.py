from uuid import uuid4

from marginal.core.session import register, transition, validate_metrics
from marginal.schemas import Candidate, OptimizationSession


def test_selected_policy_and_candidate_survive_json_round_trip() -> None:
    session = OptimizationSession.model_validate(
        {
            "id": uuid4(),
            "name": "sort",
            "workload_id": uuid4(),
            "status": "created",
            "budget": {"max_trials": 2, "max_runtime_seconds": 5},
            "objectives": [
                {"metric": "latency", "unit": "ms", "direction": "minimize"}
            ],
            "selection_policy": {"type": "lexicographic", "metrics": ["latency"]},
        }
    )
    validate_metrics(session, {"latency": "ms"})
    candidate = Candidate.model_validate(
        {
            "id": uuid4(),
            "session_id": session.id,
            "language": "python",
            "implementation_ref": "native",
            "content_hash": "a" * 64,
            "configuration": {"sizes": [1, 8, 32]},
        }
    )
    updated, baseline = register(session, [], candidate, baseline=True)
    running = transition(updated, "running")
    assert running == OptimizationSession.model_validate_json(running.model_dump_json())
    assert running.baseline_id == baseline.id
    assert baseline == Candidate.model_validate_json(baseline.model_dump_json())
