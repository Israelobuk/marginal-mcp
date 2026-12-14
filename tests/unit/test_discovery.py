"""Read-only discovery contract and pagination tests."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from marginal.config import MarginalConfig, PinnedManifest
from marginal.discovery import DiscoveryService
from marginal.errors import DomainError, ErrorCode
from marginal.schemas import (
    BenchmarkResult,
    Candidate,
    CorrectnessStatus,
    Direction,
    Experiment,
    ExperimentBudget,
    Objective,
    OptimizationSession,
    SessionStatus,
    Workload,
)
from marginal.storage.database import Database
from marginal.storage.repository import Repository

HASH = "a" * 64


@pytest.fixture
def discovery_setup(tmp_path: Path):
    manifest_path = tmp_path / "approved" / "workload.json"
    manifest_path.parent.mkdir()
    manifest = {
        "protocol_version": 1,
        "workload_id": "sort-v1",
        "candidates": {
            "fast": {"path": "private/candidate.py", "sha256": HASH},
            "safe": {"path": "other/candidate.py", "sha256": HASH},
        },
        "candidate_metadata": {
            "fast": {"description": "Optimized implementation"},
            "safe": {"description": "Reference implementation"},
        },
        "configurations": {"fast": {"mode": ["fast", "private/data.json"]}},
        "adapter": "python",
        "evaluator": {"type": "exact"},
        "objectives": [{"metric": "latency", "direction": "minimize", "unit": "ms"}],
        "constraints": [{"metric": "latency", "operator": "<=", "bound": 10}],
        "resource_limits": {"max_runtime_seconds": 12.5},
        "input_schema": {
            "type": "object",
            "description": "C:\\private\\sensitive.schema.json",
            "properties": {"value": {"type": "number", "minimum": 0}},
        },
        "output_schema": {"type": "number"},
        "metrics": {"latency_ms": "ms", "memory_bytes": "bytes"},
        "splits": {
            "optimization": "private/train.json",
            "holdout": "private/test.json",
        },
    }
    raw = json.dumps(manifest).encode()
    manifest_path.write_bytes(raw)
    pin = PinnedManifest("sort-v1", manifest_path, hashlib.sha256(raw).hexdigest())
    config = MarginalConfig(
        source_path=tmp_path / "host.toml",
        workspace_roots=(tmp_path,),
        database_path=tmp_path / "db.duckdb",
        approved_manifests=(pin,),
    )
    database = Database(":memory:")
    repo = Repository(database)
    workload = Workload(
        id=uuid4(),
        manifest_ref=pin.id,
        content_hash=pin.sha256,
        warmups=0,
        repetitions=2,
    )
    repo.put_workload(workload)
    session = OptimizationSession(
        id=uuid4(),
        name="session",
        workload_id=workload.id,
        objectives=(
            Objective(metric="latency", direction=Direction.MINIMIZE, unit="ms"),
        ),
        budget=ExperimentBudget(max_trials=10, max_runtime_seconds=60),
        status=SessionStatus.CREATED,
    )
    repo.put_session(session)
    candidates = [
        Candidate(
            id=uuid4(),
            session_id=session.id,
            implementation_ref=("fast" if n != 1 else "safe"),
            language="python",
            content_hash=HASH,
        )
        for n in range(3)
    ]
    for candidate in candidates:
        repo.put_candidate(candidate)
    yield (
        DiscoveryService(config, repo),
        config,
        repo,
        workload,
        session,
        candidates,
        manifest_path,
    )
    database.close()


def test_lists_only_pinned_manifest_metadata_without_paths(discovery_setup) -> None:
    service, *_ = discovery_setup
    page = service.list_workloads(limit=10)
    assert len(page.items) == 1
    view = page.items[0]
    assert view.workload_id == "sort-v1"
    assert view.metrics == (("latency_ms", "ms"), ("memory_bytes", "bytes"))
    assert view.splits == ("holdout", "optimization")
    assert "private" not in repr(view)
    assert view.execution_adapters == ("python",)
    assert view.evaluation_method == "exact"
    assert view.compatibility_status == "no_compatible_history"
    assert view.approved_candidate_count == 2
    assert view.objectives == (
        {"metric": "latency", "direction": "minimize", "unit": "ms"},
    )
    assert view.constraints == ({"metric": "latency", "operator": "<=", "bound": 10},)
    assert view.resource_limits == {"max_runtime_seconds": 12.5}
    assert view.input_schema["type"] == "object"
    assert view.metadata_truncated
    assert not hasattr(view, "candidate_refs")
    assert page.next_cursor is None


def test_describe_returns_candidate_contract_without_path_values(
    discovery_setup,
) -> None:
    service, *_ = discovery_setup
    detail = service.describe_workload("sort-v1")
    assert not hasattr(detail, "candidates")
    fast = service.list_candidates("sort-v1", limit=1).items[0]
    assert fast.implementation_ref == "fast"
    assert fast.description == "Optimized implementation"
    assert fast.approval_status == "approved"
    assert fast.supported_configurations == (("mode", ("fast",)),)
    assert "private" not in repr(detail)
    assert detail.workload.output_schema == {"type": "number"}
    assert fast.metadata_truncated


def test_candidate_pages_are_bounded_cursor_scoped_and_omit_refs(
    discovery_setup,
) -> None:
    service, *_ = discovery_setup
    first = service.list_candidates("sort-v1", limit=1)
    assert len(first.items) == 1
    assert first.next_cursor is not None
    assert all(item.implementation_ref in {"fast", "safe"} for item in first.items)
    assert all(
        "/" not in item.implementation_ref and "\\" not in item.implementation_ref
        for item in first.items
    )
    assert first.items[0].candidate_ids
    second = service.list_candidates("sort-v1", cursor=first.next_cursor, limit=1)
    assert len(second.items) == 1
    assert second.next_cursor is None
    with pytest.raises(DomainError) as err:
        service.list_compatible_history("sort-v1", cursor=first.next_cursor)
    assert err.value.code is ErrorCode.INVALID_ARGUMENT


def test_candidate_catalog_is_available_before_session_registration(
    discovery_setup,
) -> None:
    _service, config, _repo, workload, _session, _candidates, _path = discovery_setup
    database = Database(":memory:")
    try:
        repo = Repository(database)
        repo.put_workload(workload)
        page = DiscoveryService(config, repo).list_candidates("sort-v1")
        assert {item.implementation_ref for item in page.items} == {"fast", "safe"}
        assert all(
            not item.candidate_ids and item.approval_status == "approved"
            for item in page.items
        )
        assert all(len(item.artifact_fingerprint) == 64 for item in page.items)
    finally:
        database.close()


def test_discovery_preserves_absent_vs_explicit_empty_objective_policy(
    discovery_setup,
) -> None:
    _service, config, _repo, _workload, _session, _candidates, manifest_path = (
        discovery_setup
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.pop("objectives")
    raw = json.dumps(manifest).encode()
    manifest_path.write_bytes(raw)
    pin = PinnedManifest("sort-v1", manifest_path, hashlib.sha256(raw).hexdigest())
    absent_config = replace(config, approved_manifests=(pin,))
    absent = (
        DiscoveryService(absent_config, _repo).describe_workload("sort-v1").workload
    )
    assert absent.objectives is None
    assert absent.objectives_declared is False

    manifest["objectives"] = []
    raw = json.dumps(manifest).encode()
    manifest_path.write_bytes(raw)
    explicit_pin = PinnedManifest(
        "sort-v1", manifest_path, hashlib.sha256(raw).hexdigest()
    )
    explicit_config = replace(config, approved_manifests=(explicit_pin,))
    explicit = (
        DiscoveryService(explicit_config, _repo).describe_workload("sort-v1").workload
    )
    assert explicit.objectives == ()
    assert explicit.objectives_declared is True


def test_rust_discovery_reports_the_pinned_compiler_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from marginal.discovery import service as discovery_service

    compiler = tmp_path / "rustc"
    compiler.write_bytes(b"approved rustc")
    digest = hashlib.sha256(compiler.read_bytes()).hexdigest()
    monkeypatch.setattr(discovery_service.os, "access", lambda *_args: True)
    monkeypatch.setattr(discovery_service.sys, "platform", "linux")
    manifest = {
        "candidates": {"rust-sort": []},
        "execution": {
            "rust-sort": {
                "language": "rust",
                "compiler": "rustc",
                "compiler_path": str(compiler),
                "compiler_sha256": digest,
                "compiler_version": "rustc 1.90.0",
                "target_triple": "x86_64-unknown-linux-gnu",
            }
        },
    }

    metadata = discovery_service._toolchain_metadata(manifest)

    assert metadata == (("rust", "rustc", "fingerprint_matches", "rustc 1.90.0"),)


def test_rust_discovery_does_not_accept_a_rustup_executable_as_rustc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from marginal.discovery import service as discovery_service

    proxy = tmp_path / "rustup"
    proxy.write_bytes(b"rustup proxy")
    monkeypatch.setattr(discovery_service.os, "access", lambda *_args: True)
    monkeypatch.setattr(discovery_service.sys, "platform", "linux")
    manifest = {
        "candidates": {"rust-sort": []},
        "execution": {
            "rust-sort": {
                "language": "rust",
                "compiler": "rustc",
                "compiler_path": str(proxy),
                "compiler_sha256": hashlib.sha256(proxy.read_bytes()).hexdigest(),
                "compiler_version": "rustc 1.90.0",
                "target_triple": "x86_64-unknown-linux-gnu",
            }
        },
    }

    metadata = discovery_service._toolchain_metadata(manifest)

    assert metadata == (("rust", "rustc", "fingerprint_mismatch", "rustc 1.90.0"),)


def test_compatible_history_groups_only_completed_benchmarks(discovery_setup) -> None:
    service, _config, repo, workload, _session, candidates, _ = discovery_setup
    environment = {
        "os": "test",
        "hardware": {"cpu": "fixture"},
        "runtime": {"python": "3.12"},
        "dependency_hash": HASH,
        "thread_limits": {},
        "measurement_scope": "worker",
        "instrumentation_version": "1",
    }
    for index, candidate in enumerate(candidates):
        started = datetime.now(UTC)
        experiment = Experiment(
            id=uuid4(),
            candidate_id=candidate.id,
            workload_id=workload.id,
            environment=environment,
            seed=4,
            phase="benchmark",
            split="optimization",
            status="completed" if index < 2 else "failed",
            started_at=started,
            finished_at=started + timedelta(milliseconds=10),
        )
        repo.put_experiment(experiment)
        if index < 2:
            repo.put_result(
                BenchmarkResult(
                    experiment_id=experiment.id,
                    correctness=CorrectnessStatus.PASSED,
                )
            )
    result = service.list_compatible_history("sort-v1")
    assert len(result.items) == 1
    group = result.items[0]
    assert group.workload_id == workload.id
    assert len(group.candidate_ids) == 2
    assert len(group.experiment_ids) == 2
    assert group.split == "optimization" and group.seed == 4


@pytest.mark.parametrize("limit", [0, 101, True, 1.5])
def test_rejects_invalid_page_size(discovery_setup, limit) -> None:
    service, *_ = discovery_setup
    with pytest.raises(DomainError) as err:
        service.list_workloads(limit=limit)
    assert err.value.code is ErrorCode.INVALID_ARGUMENT


def test_rejects_tampered_pin_and_manifest_path_escape(
    discovery_setup, tmp_path: Path
) -> None:
    service, _, _, _, _, _, path = discovery_setup
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(DomainError) as err:
        service.list_workloads()
    assert err.value.code is ErrorCode.ARTIFACT_CHANGED

    outside = tmp_path.parent / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    config = MarginalConfig(
        source_path=tmp_path / "host.toml",
        workspace_roots=(tmp_path,),
        database_path=tmp_path / "db.duckdb",
        approved_manifests=(
            PinnedManifest("sort-v1", outside, hashlib.sha256(b"{}").hexdigest()),
        ),
    )
    database = Database(":memory:")
    try:
        with pytest.raises(DomainError) as err:
            DiscoveryService(config, Repository(database)).list_workloads()
        assert err.value.code is ErrorCode.NOT_APPROVED
    finally:
        database.close()


def test_workload_listing_reads_only_requested_page(
    discovery_setup, tmp_path: Path
) -> None:
    service, config, *_ = discovery_setup
    missing_pin = PinnedManifest("z-missing", tmp_path / "missing.json", HASH)
    paged_config = replace(
        config,
        approved_manifests=(*config.approved_manifests, missing_pin),
    )
    paged = DiscoveryService(paged_config, service._repository)

    first = paged.list_workloads(limit=1)
    assert [item.workload_id for item in first.items] == ["sort-v1"]
    assert first.next_cursor is not None
    with pytest.raises(DomainError) as err:
        paged.list_workloads(cursor=first.next_cursor, limit=1)
    assert err.value.code is ErrorCode.ARTIFACT_CHANGED
    with pytest.raises(DomainError) as err:
        paged.list_workloads(limit=2)
    assert err.value.code is ErrorCode.ARTIFACT_CHANGED
