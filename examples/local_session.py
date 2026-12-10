"""Run the pinned sort benchmark through storage and orchestration end to end."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from uuid import UUID, uuid4

from marginal.config import MarginalConfig, load_config
from marginal.core.approval import ApprovalRegistry
from marginal.core.orchestrator import Orchestrator
from marginal.schemas import (
    Candidate,
    Direction,
    ExperimentBudget,
    Objective,
    OptimizationSession,
    SessionStatus,
    Workload,
)
from marginal.storage.database import Database
from marginal.storage.repository import Repository


def run(config: MarginalConfig) -> dict[str, object]:
    pin = next(
        (item for item in config.approved_manifests if item.id == "sort-v1"), None
    )
    if pin is None:
        raise SystemExit("The host config must approve the sort-v1 workload.")
    manifest = json.loads(pin.path.read_text(encoding="utf-8"))
    metric_units: dict[str, str] = manifest["metrics"]
    workload = Workload(
        id=uuid4(),
        manifest_ref=pin.id,
        content_hash=pin.sha256,
        warmups=manifest["warmups"],
        repetitions=manifest["repetitions"],
        dataset_ref=manifest["data"][0]["path"],
        split="optimization",
        measurement_specs=metric_units,
    )
    session = OptimizationSession(
        id=uuid4(),
        name="pinned sort optimization",
        workload_id=workload.id,
        objectives=(
            Objective(
                metric="function_latency_ms",
                direction=Direction.MINIMIZE,
                unit="ms",
            ),
        ),
        budget=ExperimentBudget(max_trials=5, max_runtime_seconds=300.0),
        status=SessionStatus.CREATED,
    )

    database = Database(config.database_path)
    repository = Repository(database)
    orchestrator = Orchestrator(repository, config, metric_units=metric_units)
    orchestrator.create_session(session, workload)
    approvals = ApprovalRegistry(config)
    candidate_ids: dict[str, UUID] = {}
    for index, implementation in enumerate(
        ("native", "alternative", "merge_sort", "numpy_candidate", "incorrect")
    ):
        snapshot = approvals.approve_candidate("sort-v1", implementation, {})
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

    runs: list[dict[str, object]] = []
    for implementation, candidate_id in candidate_ids.items():
        experiment, result = orchestrator.benchmark(
            session.id,
            candidate_id,
            request_id=f"local-session-{implementation}",
            allowance_seconds=60.0,
            seed=manifest["seed"],
        )
        runs.append(
            {
                "candidate": implementation,
                "experiment_id": str(experiment.id),
                "execution_status": experiment.status.value,
                "correctness": result.correctness.value,
                "metrics": [
                    metric.model_dump(mode="json") for metric in result.metrics
                ],
                "warnings": result.warnings,
            }
        )

    outcome = orchestrator.recommend(session.id)
    orchestrator.transition_session(session.id, "completed")
    database.close()

    reopened = Database(config.database_path)
    repository = Repository(reopened)
    resumed = Orchestrator(repository, config, metric_units=metric_units)
    saved = resumed.get_recommendation(session.id)
    budget = repository.get_budget_snapshot(session.id)
    session_status = repository.get_session(session.id).status.value
    if saved != outcome.recommendation:
        reopened.close()
        raise RuntimeError("Recommendation did not survive database reopen.")
    reopened.close()
    return {
        "session_id": str(session.id),
        "session_status_after_reload": session_status,
        "runs": runs,
        "recommendation": saved.model_dump(mode="json"),
        "budget_after_reload": budget,
        "recommendation_reloaded": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(__file__).parents[1] / "configs" / "example.toml",
        help="host-owned TOML config with an approved sort-v1 workload",
    )
    args = parser.parse_args()
    print(json.dumps(run(load_config(args.config)), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
