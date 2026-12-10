from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

from marginal.benchmark.docker_adapter import DockerAdapter
from marginal.config import load_config
from marginal.core.approval import ApprovedSnapshot
from marginal.core.orchestrator import Orchestrator
from marginal.errors import DomainError
from marginal.storage.database import Database
from marginal.storage.repository import Repository


def test_execution_backend_defaults_to_python(tmp_path: Path) -> None:
    path = tmp_path / "host.toml"
    path.write_text('workspace_roots = ["."]\ndatabase_path = "history.duckdb"\n')

    config = load_config(path)

    assert config.execution_backend == "python"
    assert config.docker is None


def test_docker_policy_requires_digest_pinned_image(tmp_path: Path) -> None:
    path = tmp_path / "host.toml"
    path.write_text(
        'workspace_roots = ["."]\n'
        'database_path = "history.duckdb"\n'
        '[execution]\nbackend = "docker"\n'
        '[execution.docker]\nimage = "python:3.12-slim"\n'
    )

    with pytest.raises(DomainError, match="Invalid host configuration"):
        load_config(path)


def test_docker_policy_is_host_owned_and_has_bounded_limits(tmp_path: Path) -> None:
    path = tmp_path / "host.toml"
    path.write_text(
        'workspace_roots = ["."]\n'
        'database_path = "history.duckdb"\n'
        '[execution]\nbackend = "docker"\n'
        "[execution.docker]\n"
        f'image = "ghcr.io/example/runner@sha256:{"a" * 64}"\n'
        "cpus = 1.5\nmemory_bytes = 536870912\npids = 96\ntmpfs_bytes = 33554432\n"
    )

    config = load_config(path)

    assert config.execution_backend == "docker"
    assert config.docker is not None
    assert config.docker.image.endswith("a" * 64)
    assert config.docker.cpus == 1.5
    assert config.docker.memory_bytes == 536870912
    assert config.docker.pids == 96


def test_docker_policy_rejects_unbounded_limits(tmp_path: Path) -> None:
    path = tmp_path / "host.toml"
    path.write_text(
        'workspace_roots = ["."]\n'
        'database_path = "history.duckdb"\n'
        '[execution]\nbackend = "docker"\n'
        "[execution.docker]\n"
        f'image = "ghcr.io/example/runner@sha256:{"a" * 64}"\n'
        "memory_bytes = -1\n"
    )

    with pytest.raises(DomainError, match="Invalid host configuration"):
        load_config(path)


def test_orchestrator_uses_host_docker_policy_for_execution(tmp_path: Path) -> None:
    path = tmp_path / "host.toml"
    path.write_text(
        'workspace_roots = ["."]\n'
        'database_path = "history.duckdb"\n'
        '[execution]\nbackend = "docker"\n'
        "[execution.docker]\n"
        f'image = "ghcr.io/example/runner@sha256:{"a" * 64}"\n'
        "cpus = 1.5\npids = 96\n"
    )
    config = load_config(path)
    database = Database(tmp_path / "repository.duckdb")
    if sys.platform != "linux":
        with pytest.raises(DomainError, match="verified on Linux"):
            Orchestrator(Repository(database), config, metric_units={})
        database.close()
        return
    orchestrator = Orchestrator(Repository(database), config, metric_units={})
    snapshot = ApprovedSnapshot(
        workload_id="host-config-test",
        candidate_id="candidate",
        configuration={},
        manifest_hash="b" * 64,
        artifacts={},
        data=b"",
        data_artifacts={},
        dependencies=b"",
        dependency_artifacts={},
        data_hash="c" * 64,
        dependency_hash="d" * 64,
        candidate_hash="e" * 64,
        manifest_bytes=b"{}",
    )

    assert orchestrator._adapter_factory is not None
    adapter = orchestrator._adapter_factory(
        snapshot, "candidate:execute", time.monotonic() + 1, lambda: False
    )

    assert isinstance(adapter, DockerAdapter)
    assert adapter._image == config.docker.image
    assert adapter._limits.cpus == 1.5
    assert adapter._limits.pids == 96
    database.close()
