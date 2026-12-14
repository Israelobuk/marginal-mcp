"""End-to-end approved benchmark, persistence, and recommendation cycle."""

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from marginal.config import load_config
from marginal.core.approval import ApprovalRegistry
from marginal.core.budget import BudgetLedger
from marginal.core.orchestrator import Orchestrator
from marginal.schemas import (
    Candidate,
    Direction,
    Experiment,
    ExperimentBudget,
    Objective,
    OptimizationSession,
    Workload,
)
from marginal.storage.database import Database
from marginal.storage.repository import Repository


def test_local_session_persists_baseline_alternatives_control_and_recommendation(
    tmp_path: Path,
) -> None:
    root = Path(__file__).resolve().parents[2]
    config = load_config(root / "configs/example.toml")
    pin = next(item for item in config.approved_manifests if item.id == "sort-v1")
    manifest = json.loads(pin.path.read_text(encoding="utf-8"))
    metrics = manifest["metrics"]
    expected_measurement_keys = {
        (metric, case["id"])
        for metric in metrics
        for case in json.loads(
            (pin.path.parent / manifest["splits"]["optimization"]).read_text(
                encoding="utf-8"
            )
        )
    }
    workload = Workload(
        id=uuid4(),
        manifest_ref=pin.id,
        content_hash=pin.sha256,
        warmups=manifest["warmups"],
        repetitions=manifest["repetitions"],
        dataset_ref=manifest["data"][0]["path"],
        split="optimization",
        measurement_specs=metrics,
    )
    session = OptimizationSession(
        id=uuid4(),
        name="pinned sort acceptance",
        workload_id=workload.id,
        objectives=(
            Objective(
                metric="function_latency_ms",
                direction=Direction.MINIMIZE,
                unit="ms",
            ),
        ),
        budget=ExperimentBudget(max_trials=5, max_runtime_seconds=120.0),
        status="created",
    )
    database_path = tmp_path / "session.duckdb"
    database = Database(database_path)
    repository = Repository(database)
    orchestrator = Orchestrator(repository, config, metric_units=metrics)
    orchestrator.create_session(session, workload)

    registry = ApprovalRegistry(config)
    candidate_ids = {}
    for index, implementation in enumerate(
        ("native", "alternative", "merge_sort", "numpy_candidate", "incorrect")
    ):
        snapshot = registry.approve_candidate("sort-v1", implementation, {})
        candidate = Candidate(
            id=uuid4(),
            session_id=session.id,
            implementation_ref=implementation,
            language="python",
            configuration={},
            content_hash=snapshot.candidate_hash,
        )
        candidate_ids[implementation] = candidate.id
        orchestrator.register_candidate(session.id, candidate, baseline=index == 0)

    experiments = []
    for implementation, candidate_id in candidate_ids.items():
        experiment, result = orchestrator.benchmark(
            session.id,
            candidate_id,
            request_id=f"request-{implementation}",
            allowance_seconds=20.0,
            repetitions=1,
            seed=manifest["seed"],
        )
        experiments.append(experiment)
        assert result.correctness.value == (
            "failed" if implementation == "incorrect" else "passed"
        )
        repeated_experiment, repeated_result = orchestrator.benchmark(
            session.id,
            candidate_id,
            request_id=f"request-{implementation}",
            allowance_seconds=20.0,
            repetitions=1,
            seed=manifest["seed"],
        )
        assert repeated_experiment == experiment
        assert repeated_result == result
        persisted = repository.list_measurements(experiment.id)
        if implementation == "incorrect":
            assert persisted == []
        else:
            actual_measurement_keys = {
                (measurement.metric, measurement.input_id) for measurement in persisted
            }
            missing = sorted(expected_measurement_keys - actual_measurement_keys)
            unexpected = sorted(actual_measurement_keys - expected_measurement_keys)
            assert actual_measurement_keys == expected_measurement_keys, (
                f"measurement rows missing={missing!r}, unexpected={unexpected!r}"
            )
            assert len(persisted) == 32

    outcome = orchestrator.recommend(session.id)
    assert outcome.recommendation.frontier
    assert candidate_ids["incorrect"] not in outcome.recommendation.frontier
    assert len(outcome.recommendation.evidence_experiment_ids) == 5
    completed_session = orchestrator.transition_session(session.id, "completed")
    assert completed_session.status.value == "completed"
    charged_before_restart = repository.get_budget_snapshot(session.id)[
        "charged_seconds"
    ]
    assert repository.get_budget_snapshot(session.id)["used_trials"] == 5
    database.close()

    reopened = Database(database_path)
    reloaded = Repository(reopened)
    resumed = Orchestrator(reloaded, config, metric_units=metrics)
    persisted = resumed.get_recommendation(session.id)
    assert persisted == outcome.recommendation
    assert reloaded.get_session(session.id).status.value == "completed"
    assert {item.id for item in reloaded.list_experiments(session_id=session.id)} == {
        item.id for item in experiments
    }
    assert (
        reloaded.get_budget_snapshot(session.id)["charged_seconds"]
        == charged_before_restart
    )
    reopened.close()


def test_restart_marks_interrupted_experiment_failed_and_charges_reservation(
    tmp_path: Path,
) -> None:
    root = Path(__file__).resolve().parents[2]
    config = load_config(root / "configs/example.toml")
    pin = next(item for item in config.approved_manifests if item.id == "sort-v1")
    manifest = json.loads(pin.path.read_text(encoding="utf-8"))
    workload = Workload(
        id=uuid4(),
        manifest_ref=pin.id,
        content_hash=pin.sha256,
        warmups=manifest["warmups"],
        repetitions=manifest["repetitions"],
        measurement_specs=manifest["metrics"],
    )
    session = OptimizationSession(
        id=uuid4(),
        name="interrupted recovery",
        workload_id=workload.id,
        objectives=(
            Objective(metric="function_latency_ms", direction="minimize", unit="ms"),
        ),
        budget=ExperimentBudget(max_trials=2, max_runtime_seconds=60.0),
        status="created",
    )
    database_path = tmp_path / "recovery.duckdb"
    database = Database(database_path)
    repository = Repository(database)
    orchestrator = Orchestrator(repository, config, metric_units=manifest["metrics"])
    orchestrator.create_session(session, workload)
    snapshot = ApprovalRegistry(config).approve_candidate("sort-v1", "native", {})
    candidate = Candidate(
        id=uuid4(),
        session_id=session.id,
        implementation_ref="native",
        language="python",
        configuration={},
        content_hash=snapshot.candidate_hash,
    )
    orchestrator.register_candidate(session.id, candidate, baseline=True)
    ledger = BudgetLedger(max_trials=2, max_runtime_seconds=60.0)
    ledger.reserve("interrupted-request", max_runtime_seconds=10.0)
    started_at = datetime.now(UTC)
    experiment = Experiment(
        id=uuid4(),
        candidate_id=candidate.id,
        workload_id=workload.id,
        environment=Orchestrator._environment(snapshot.dependency_hash),
        seed=manifest["seed"],
        phase="benchmark",
        split="optimization",
        status="running",
        started_at=started_at,
        attempt_metadata={"request_id": "interrupted-request"},
    )
    repository.put_budget_snapshot(session.id, ledger.snapshot())
    repository.put_experiment(experiment)
    database.close()

    reopened = Database(database_path)
    reloaded = Repository(reopened)
    Orchestrator(reloaded, config, metric_units=manifest["metrics"])

    failed = reloaded.get_experiment(experiment.id)
    assert failed.status.value == "failed"
    assert reloaded.get_result(experiment.id).correctness.value == "unknown"
    recovered_budget = reloaded.get_budget_snapshot(session.id)
    assert recovered_budget["used_trials"] == 1
    assert recovered_budget["charged_seconds"] == 10.0
    reopened.close()
