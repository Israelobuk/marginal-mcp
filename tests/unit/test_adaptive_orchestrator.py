"""Host approval, budget, and history gates for adaptive suggestions."""

from __future__ import annotations

from datetime import UTC, datetime
from threading import RLock
from types import SimpleNamespace
from uuid import uuid4, uuid5

import pytest

from marginal.core.fingerprints import fingerprint
from marginal.core.orchestrator import Orchestrator
from marginal.errors import DomainError, ErrorCode
from marginal.optimization.adaptive import CategoricalParameter, SearchSpace
from marginal.schemas import (
    AggregateMetric,
    BenchmarkResult,
    Candidate,
    Direction,
    EnvironmentFingerprint,
    Experiment,
    ExperimentBudget,
    Objective,
    OptimizationSession,
)

HASH_A = "a" * 64
HASH_B = "b" * 64


class _Approval:
    def __init__(self, *, reject: str | None = None) -> None:
        self.reject = reject
        self.calls: list[dict[str, str]] = []

    def approve_candidate(self, workload_id, implementation_ref, configuration):
        self.calls.append(dict(configuration))
        if configuration.get("variant") == self.reject:
            raise DomainError(ErrorCode.NOT_APPROVED, "Configuration is not approved")
        return SimpleNamespace(manifest_hash=HASH_A, candidate_hash=HASH_B)


class _Repository:
    def __init__(self, session, workload, candidates, experiments, results):
        self.session = session
        self.workload = workload
        self.candidates = candidates
        self.experiments = experiments
        self.results = results

    def get_session(self, _session_id):
        return self.session

    def get_workload(self, _workload_id):
        return self.workload

    def list_candidates(self, _session_id):
        return self.candidates

    def list_experiments(self, session_id=None):
        return self.experiments

    def get_result(self, experiment_id):
        return self.results[experiment_id]


class _Ledger:
    max_trials = 5
    max_runtime_seconds = 12.0

    def __init__(self, *, used=0, charged=0.0, active=None):
        self._snapshot = {
            "used_trials": used,
            "charged_seconds": charged,
            "active_reservation_id": active,
        }

    def snapshot(self):
        return self._snapshot


def _fixture(*, used=0, charged=0.0, reject=None):
    session_id, workload_id = uuid4(), uuid4()
    session = OptimizationSession(
        id=session_id,
        name="adaptive test",
        workload_id=workload_id,
        objectives=(
            Objective(metric="latency", direction=Direction.MINIMIZE, unit="ms"),
        ),
        budget=ExperimentBudget(max_trials=5, max_runtime_seconds=12.0),
        status="created",
    )
    workload = SimpleNamespace(
        manifest_ref="workload-v1", content_hash=HASH_A, id=workload_id
    )
    space = SearchSpace((CategoricalParameter("variant", ("fast", "safe")),))
    candidates = []
    snapshots = {}
    for configuration in ({"variant": "fast"}, {"variant": "safe"}):
        snapshot = SimpleNamespace(manifest_hash=HASH_A, candidate_hash=HASH_B)
        snapshots[fingerprint(configuration)] = snapshot
        candidates.append(
            Candidate(
                id=uuid5(
                    session.id,
                    f"implementation:{snapshot.candidate_hash}:{fingerprint(configuration)}",
                ),
                session_id=session.id,
                implementation_ref="implementation",
                language="python",
                configuration=configuration,
                content_hash=snapshot.candidate_hash,
            )
        )
    experiments = []
    results = {}
    for index, (candidate, phase, split) in enumerate(
        (
            (candidates[0], "benchmark", "optimization"),
            (candidates[0], "benchmark", "holdout"),
            (candidates[0], "validation", "holdout"),
        )
    ):
        now = datetime.now(UTC)
        experiment = Experiment(
            id=uuid4(),
            candidate_id=candidate.id,
            workload_id=workload_id,
            environment=EnvironmentFingerprint(
                os="test",
                hardware={},
                runtime={},
                dependency_hash=HASH_A,
                measurement_scope="worker",
                instrumentation_version="1",
            ),
            seed=index,
            phase=phase,
            split=split,
            status="completed",
            started_at=now,
            finished_at=now,
            attempt_metadata={"charged_seconds": 0.25},
        )
        experiments.append(experiment)
        results[experiment.id] = BenchmarkResult(
            experiment_id=experiment.id,
            correctness="passed",
            metrics=(
                AggregateMetric(
                    metric="latency",
                    unit="ms",
                    estimate=1.25,
                    sample_count=8,
                    lower_bound=1.0,
                    upper_bound=1.5,
                    confidence_level=0.95,
                    method="bootstrap",
                ),
            ),
        )

    orchestrator = object.__new__(Orchestrator)
    orchestrator.repository = _Repository(
        session, workload, candidates, experiments, results
    )
    orchestrator.approval = _Approval(reject=reject)
    orchestrator._lock = RLock()
    orchestrator._require_pinned_workload = lambda _workload: None
    orchestrator._ledger = lambda _session: _Ledger(used=used, charged=charged)
    return orchestrator, space, candidates, experiments, results


def test_adaptive_preflight_rejects_any_unapproved_space_configuration() -> None:
    orchestrator, space, _candidates, _experiments, _results = _fixture(reject="safe")

    with pytest.raises(DomainError) as error:
        orchestrator.suggest_adaptive_configuration(
            orchestrator.repository.session.id, "implementation", space, "latency"
        )

    assert error.value.code is ErrorCode.NOT_APPROVED
    assert len(orchestrator.approval.calls) == 2


def test_adaptive_suggestion_hydrates_only_completed_optimization_history() -> None:
    orchestrator, space, _candidates, _experiments, _results = _fixture()

    result = orchestrator.suggest_adaptive_configuration(
        orchestrator.repository.session.id,
        "implementation",
        space,
        "latency",
        seed=22,
    )

    assert result["seeded_history_count"] == 1
    assert result["is_prediction"] is True
    assert result["empirically_validated"] is False
    assert result["candidate_id"]
    assert result["content_hash"] == HASH_B
    assert result["configuration"] in ({"variant": "fast"}, {"variant": "safe"})


@pytest.mark.parametrize("used,charged", [(5, 0.0), (0, 12.0)])
def test_adaptive_suggestion_stops_when_session_budget_is_exhausted(
    used, charged
) -> None:
    orchestrator, space, _candidates, _experiments, _results = _fixture(
        used=used, charged=charged
    )

    result = orchestrator.suggest_adaptive_configuration(
        orchestrator.repository.session.id, "implementation", space, "latency"
    )

    assert result["configuration"] is None
    assert result["is_prediction"] is False
    assert result["stop_reason"]


def test_missing_optuna_extra_is_reported_as_a_domain_error(monkeypatch) -> None:
    orchestrator, space, _candidates, _experiments, _results = _fixture()

    def unavailable(*args, **kwargs):
        raise RuntimeError("AdaptiveSearch requires the optional Optuna dependency")

    monkeypatch.setattr("marginal.core.orchestrator.AdaptiveSearch", unavailable)
    with pytest.raises(DomainError) as error:
        orchestrator.suggest_adaptive_configuration(
            orchestrator.repository.session.id, "implementation", space, "latency"
        )
    assert error.value.code is ErrorCode.UNSUPPORTED_PLATFORM
