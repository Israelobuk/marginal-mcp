"""C++ compiler pin and shared native adapter selection tests."""

from __future__ import annotations

import hashlib
import time
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

import pytest

from marginal.benchmark import cpp_adapter
from marginal.benchmark.cpp_adapter import CppAdapter
from marginal.benchmark.engine import _create_execution_adapter
from marginal.core.approval import ApprovedSnapshot
from marginal.errors import DomainError, ErrorCode


def _snapshot() -> ApprovedSnapshot:
    return ApprovedSnapshot(
        workload_id="cpp-test",
        candidate_id="cpp-sort",
        configuration=MappingProxyType({}),
        manifest_hash="manifest-hash",
        artifacts=MappingProxyType({"sort.cpp": b"approved C++ source"}),
        data=b"[]",
        data_artifacts=MappingProxyType({}),
        dependencies=b"approved dependencies",
        dependency_artifacts=MappingProxyType({}),
        data_hash="data-hash",
        dependency_hash="dependency-hash",
        candidate_hash="candidate-hash",
        manifest_bytes=b"{}",
    )


def _adapter(compiler: Path, compiler_hash: str) -> CppAdapter:
    return CppAdapter(
        _snapshot(),
        {
            "language": "cpp",
            "compiler": "g++",
            "compiler_path": str(compiler.resolve()),
            "compiler_version": "g++ (Ubuntu 13.3.0) 13.3.0",
            "compiler_sha256": compiler_hash,
            "target_triple": "x86_64-linux-gnu",
            "target_architecture": "x86_64",
            "operating_system": "linux",
            "source": "sort.cpp",
            "flags": ["-std=c++20", "-O2", "-Wall", "-Wextra"],
        },
        time.monotonic() + 10.0,
        lambda: False,
    )


def test_cpp_build_checks_pinned_driver_and_records_artifact_provenance(
    tmp_path: Path, monkeypatch: Any
) -> None:
    compiler = tmp_path / "g++-13"
    compiler.write_bytes(b"approved C++ compiler")
    digest = hashlib.sha256(compiler.read_bytes()).hexdigest()
    monkeypatch.setattr(cpp_adapter.sys, "platform", "linux")
    monkeypatch.setattr(
        cpp_adapter.os,
        "uname",
        lambda: SimpleNamespace(machine="x86_64"),
        raising=False,
    )
    monkeypatch.setattr(cpp_adapter.os, "access", lambda *_args: True)
    commands: list[list[str]] = []

    def run(command: list[str], cwd: Path, *_args: Any) -> tuple[int, bytes, bytes]:
        commands.append(command)
        if "--version" in command:
            return 0, b"g++ (Ubuntu 13.3.0) 13.3.0\n", b""
        if "-dumpmachine" in command:
            return 0, b"x86_64-linux-gnu\n", b""
        output = Path(command[command.index("-o") + 1])
        output.write_bytes(b"C++ shared object")
        return 0, b"", b""

    monkeypatch.setattr(cpp_adapter, "_run_bounded", run)
    snapshot = replace(
        _snapshot(),
        dependency_artifacts=MappingProxyType({"include/approved.h": b"#pragma once"}),
    )
    adapter = CppAdapter(
        snapshot,
        {
            **_adapter(compiler, digest)._build,
        },
        time.monotonic() + 10.0,
        lambda: False,
    )
    adapter._root = tmp_path / "build"
    adapter._root.mkdir()

    library = adapter._compile()

    assert library.name == "candidate.so"
    assert adapter.build_provenance["compiler_path"] == str(compiler.resolve())
    assert adapter.build_provenance["compiler_sha256"] == digest
    assert adapter.build_provenance["target_triple"] == "x86_64-linux-gnu"
    assert (
        adapter.build_provenance["source_sha256"]
        == hashlib.sha256(b"approved C++ source").hexdigest()
    )
    assert (
        adapter.build_provenance["artifact_sha256"]
        == hashlib.sha256(b"C++ shared object").hexdigest()
    )
    assert adapter.build_seconds >= 0
    assert len(commands) == 3
    assert (adapter._root / "include" / "approved.h").read_bytes() == b"#pragma once"


def test_cpp_build_rejects_changed_compiler_fingerprint(
    tmp_path: Path, monkeypatch: Any
) -> None:
    compiler = tmp_path / "g++-13"
    compiler.write_bytes(b"changed C++ compiler")
    monkeypatch.setattr(cpp_adapter.sys, "platform", "linux")
    monkeypatch.setattr(
        cpp_adapter.os,
        "uname",
        lambda: SimpleNamespace(machine="x86_64"),
        raising=False,
    )
    adapter = _adapter(compiler, hashlib.sha256(b"different compiler").hexdigest())
    adapter._root = tmp_path / "build"
    adapter._root.mkdir()

    with pytest.raises(DomainError) as error:
        adapter._compile()

    assert error.value.code is ErrorCode.NOT_APPROVED


def test_cpp_build_rejects_source_missing_from_approved_snapshot(
    tmp_path: Path, monkeypatch: Any
) -> None:
    compiler = tmp_path / "g++-13"
    compiler.write_bytes(b"approved C++ compiler")
    digest = hashlib.sha256(compiler.read_bytes()).hexdigest()
    monkeypatch.setattr(cpp_adapter.sys, "platform", "linux")
    monkeypatch.setattr(
        cpp_adapter.os,
        "uname",
        lambda: SimpleNamespace(machine="x86_64"),
        raising=False,
    )
    adapter = _adapter(compiler, digest)
    adapter._snapshot = replace(adapter._snapshot, artifacts=MappingProxyType({}))
    adapter._root = tmp_path / "build"
    adapter._root.mkdir()

    with pytest.raises(DomainError) as error:
        adapter._compile()

    assert error.value.code is ErrorCode.NOT_APPROVED


def test_cpp_build_detects_changed_artifact_before_worker_use(
    tmp_path: Path, monkeypatch: Any
) -> None:
    compiler = tmp_path / "g++-13"
    compiler.write_bytes(b"approved C++ compiler")
    digest = hashlib.sha256(compiler.read_bytes()).hexdigest()
    monkeypatch.setattr(cpp_adapter.sys, "platform", "linux")
    monkeypatch.setattr(
        cpp_adapter.os,
        "uname",
        lambda: SimpleNamespace(machine="x86_64"),
        raising=False,
    )
    monkeypatch.setattr(cpp_adapter.os, "access", lambda *_args: True)
    adapter = _adapter(compiler, digest)
    adapter._root = tmp_path / "build"
    adapter._root.mkdir()

    def run(command: list[str], *_args: Any) -> tuple[int, bytes, bytes]:
        if "--version" in command:
            return 0, b"g++ (Ubuntu 13.3.0) 13.3.0\n", b""
        if "-dumpmachine" in command:
            return 0, b"x86_64-linux-gnu\n", b""
        Path(command[command.index("-o") + 1]).write_bytes(b"compiler output")
        return 0, b"", b""

    original_hash = cpp_adapter._hash_file
    library_checks = 0

    def changed_hash(path: Path) -> str:
        nonlocal library_checks
        if path == adapter._root / "candidate.so":
            library_checks += 1
            if library_checks == 2:
                return "0" * 64
        return original_hash(path)

    monkeypatch.setattr(cpp_adapter, "_run_bounded", run)
    monkeypatch.setattr(cpp_adapter, "_hash_file", changed_hash)

    with pytest.raises(DomainError) as error:
        adapter._compile()

    assert error.value.code is ErrorCode.ARTIFACT_CHANGED


def test_cpp_build_rejects_unapproved_flags(tmp_path: Path, monkeypatch: Any) -> None:
    compiler = tmp_path / "g++-13"
    compiler.write_bytes(b"approved C++ compiler")
    digest = hashlib.sha256(compiler.read_bytes()).hexdigest()
    monkeypatch.setattr(cpp_adapter.sys, "platform", "linux")
    monkeypatch.setattr(
        cpp_adapter.os,
        "uname",
        lambda: SimpleNamespace(machine="x86_64"),
        raising=False,
    )
    adapter = _adapter(compiler, digest)
    adapter._build["flags"] = ["-std=c++20", "-O2", "-Wl,-rpath,/tmp"]
    adapter._root = tmp_path / "build"
    adapter._root.mkdir()

    with pytest.raises(DomainError) as error:
        adapter._compile()

    assert error.value.code is ErrorCode.NOT_APPROVED


def test_cpp_build_rejects_unsupported_platform(
    tmp_path: Path, monkeypatch: Any
) -> None:
    compiler = tmp_path / "g++-13"
    compiler.write_bytes(b"approved C++ compiler")
    adapter = _adapter(compiler, hashlib.sha256(compiler.read_bytes()).hexdigest())
    monkeypatch.setattr(cpp_adapter.sys, "platform", "win32")
    adapter._root = tmp_path / "build"
    adapter._root.mkdir()

    with pytest.raises(DomainError) as error:
        adapter._compile()

    assert error.value.code is ErrorCode.UNSUPPORTED_PLATFORM


@pytest.mark.parametrize("stage", ["version", "target"])
def test_cpp_build_rejects_version_or_target_mismatch(
    stage: str, tmp_path: Path, monkeypatch: Any
) -> None:
    compiler = tmp_path / "g++-13"
    compiler.write_bytes(b"approved C++ compiler")
    digest = hashlib.sha256(compiler.read_bytes()).hexdigest()
    monkeypatch.setattr(cpp_adapter.sys, "platform", "linux")
    monkeypatch.setattr(
        cpp_adapter.os,
        "uname",
        lambda: SimpleNamespace(machine="x86_64"),
        raising=False,
    )
    monkeypatch.setattr(cpp_adapter.os, "access", lambda *_args: True)
    adapter = _adapter(compiler, digest)
    adapter._root = tmp_path / "build"
    adapter._root.mkdir()

    def run(command: list[str], *_args: Any) -> tuple[int, bytes, bytes]:
        if "--version" in command:
            version = b"g++ (Ubuntu 13.3.0) 13.3.0\n"
            return (
                0,
                b"wrong compiler version\n" if stage == "version" else version,
                b"",
            )
        return (
            0,
            b"aarch64-linux-gnu\n" if stage == "target" else b"x86_64-linux-gnu\n",
            b"",
        )

    monkeypatch.setattr(cpp_adapter, "_run_bounded", run)

    with pytest.raises(DomainError) as error:
        adapter._compile()

    assert error.value.code is ErrorCode.NOT_APPROVED


def test_cpp_build_failure_is_retained_and_build_time_is_separate(
    tmp_path: Path, monkeypatch: Any
) -> None:
    compiler = tmp_path / "g++-13"
    compiler.write_bytes(b"approved C++ compiler")
    digest = hashlib.sha256(compiler.read_bytes()).hexdigest()
    monkeypatch.setattr(cpp_adapter.sys, "platform", "linux")
    monkeypatch.setattr(
        cpp_adapter.os,
        "uname",
        lambda: SimpleNamespace(machine="x86_64"),
        raising=False,
    )
    monkeypatch.setattr(cpp_adapter.os, "access", lambda *_args: True)
    adapter = _adapter(compiler, digest)
    adapter._root = tmp_path / "build"
    adapter._root.mkdir()

    def run(command: list[str], *_args: Any) -> tuple[int, bytes, bytes]:
        if "--version" in command:
            return 0, b"g++ (Ubuntu 13.3.0) 13.3.0\n", b""
        if "-dumpmachine" in command:
            return 0, b"x86_64-linux-gnu\n", b""
        return 1, b"compiler diagnostic", b""

    monkeypatch.setattr(cpp_adapter, "_run_bounded", run)

    with pytest.raises(DomainError) as error:
        adapter._compile()

    assert error.value.code is ErrorCode.BUILD_FAILED
    assert adapter.build_seconds >= 0


def test_cpp_uses_the_shared_execution_adapter_factory() -> None:
    adapter = _create_execution_adapter(
        _snapshot(),
        {"language": "cpp"},
        "unused",
        time.monotonic() + 5.0,
        lambda: False,
    )

    assert isinstance(adapter, CppAdapter)
