from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import ClassVar

import pytest

from marginal.benchmark.protocol import encode_response
from marginal.core.approval import ApprovedSnapshot
from marginal.errors import DomainError, ErrorCode

IMAGE = "ghcr.io/marginal/runner@sha256:" + "a" * 64


def _snapshot() -> ApprovedSnapshot:
    return ApprovedSnapshot(
        workload_id="test-workload",
        candidate_id="test-candidate",
        configuration={},
        manifest_hash="b" * 64,
        artifacts={"candidate.py": b"def execute(state, value): return value"},
        data=b"",
        data_artifacts={},
        dependencies=b"",
        dependency_artifacts={},
        data_hash="c" * 64,
        dependency_hash="d" * 64,
        candidate_hash="e" * 64,
        manifest_bytes=b"{}",
    )


class _FakeWorker:
    command: ClassVar[list[str]] = []
    closed = False
    fail_handshake = False

    def __init__(self, command, cwd, deadline, cancelled, max_frame_bytes):
        self.command = command
        self.__class__.command = command

    def __enter__(self):
        return self

    def exchange(self, frame: bytes) -> bytes:
        from marginal.benchmark.protocol import decode_request

        request = decode_request(frame)
        if request.op == "handshake" and self.fail_handshake:
            raise DomainError(ErrorCode.EXECUTION_FAILED, "failed")
        if request.op == "run":
            return encode_response(
                request.id, request.op, payload=request.payload, function_latency_ns=10
            )
        return encode_response(request.id, request.op)

    def resource_sample(self):
        return None

    def __exit__(self, exc_type, exc, traceback):
        self.__class__.closed = True


@pytest.fixture(autouse=True)
def reset_fake_worker():
    _FakeWorker.command = []
    _FakeWorker.closed = False
    _FakeWorker.fail_handshake = False


def test_adapter_uses_host_pinned_digest_and_restrictive_container_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from marginal.benchmark import docker_adapter

    removals: list[list[str]] = []
    monkeypatch.setattr(docker_adapter.shutil, "which", lambda _: "docker")
    monkeypatch.setattr(docker_adapter, "WorkerProcess", _FakeWorker)
    monkeypatch.setattr(
        docker_adapter.subprocess,
        "run",
        lambda command, **kwargs: (
            removals.append(command) or subprocess.CompletedProcess(command, 0)
        ),
    )
    adapter = docker_adapter.DockerAdapter(
        _snapshot(), "candidate:execute", IMAGE, time.monotonic() + 10, lambda: False
    )

    with adapter:
        result = adapter.invoke({"n": 3})

    command = _FakeWorker.command
    assert command[0:2] == ["docker", "run"]
    for flag in (
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges=true",
        "--pids-limit=128",
        "--memory=536870912",
        "--memory-swap=536870912",
        "--cpus=1.0",
    ):
        assert flag in command
    assert IMAGE in command
    assert "--privileged" not in command
    mounts = [command[i + 1] for i, arg in enumerate(command[:-1]) if arg == "--mount"]
    assert len(mounts) == 2
    assert all(mount.endswith(",readonly") for mount in mounts)
    assert result.output == {"n": 3}
    assert result.function_latency_ns == 10
    assert result.cpu_seconds is None
    assert result.peak_rss_bytes is None
    assert len(removals) == 1 and removals[0][:3] == ["docker", "rm", "--force"]


def test_adapter_rejects_mutable_or_unpinned_image_reference() -> None:
    from marginal.benchmark.docker_adapter import DockerAdapter

    with pytest.raises(DomainError) as error:
        DockerAdapter(
            _snapshot(),
            "candidate:execute",
            "python:3.12",
            time.monotonic() + 1,
            lambda: False,
        )
    assert error.value.code is ErrorCode.INVALID_ARGUMENT


def test_adapter_removes_named_container_after_worker_start_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from marginal.benchmark import docker_adapter

    removals: list[list[str]] = []
    monkeypatch.setattr(docker_adapter.shutil, "which", lambda _: "docker")
    monkeypatch.setattr(docker_adapter, "WorkerProcess", _FakeWorker)
    monkeypatch.setattr(
        docker_adapter.subprocess,
        "run",
        lambda command, **kwargs: (
            removals.append(command) or subprocess.CompletedProcess(command, 0)
        ),
    )
    _FakeWorker.fail_handshake = True
    adapter = docker_adapter.DockerAdapter(
        _snapshot(), "candidate:execute", IMAGE, time.monotonic() + 10, lambda: False
    )

    with pytest.raises(DomainError):
        adapter.__enter__()

    assert _FakeWorker.closed
    assert len(removals) == 1
    assert removals[0][:2] == ["docker", "rm"]
    assert removals[0][2] == "--force"


def test_adapter_fails_closed_when_docker_cli_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marginal.benchmark import docker_adapter

    monkeypatch.setattr(docker_adapter.shutil, "which", lambda _: None)
    adapter = docker_adapter.DockerAdapter(
        _snapshot(), "candidate:execute", IMAGE, time.monotonic() + 10, lambda: False
    )
    with pytest.raises(DomainError) as error:
        adapter.__enter__()
    assert error.value.code is ErrorCode.UNSUPPORTED_PLATFORM
