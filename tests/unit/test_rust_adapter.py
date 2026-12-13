"""Verify Rust builds use the shared approved native ABI contract."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

import pytest

from marginal.benchmark import rust_adapter
from marginal.benchmark.engine import _create_execution_adapter
from marginal.benchmark.rust_adapter import RustAdapter
from marginal.core.approval import ApprovedSnapshot
from marginal.errors import DomainError, ErrorCode


def _snapshot() -> ApprovedSnapshot:
    return ApprovedSnapshot(
        workload_id="rust-test",
        candidate_id="rust-sort",
        configuration=MappingProxyType({}),
        manifest_hash="manifest-hash",
        artifacts=MappingProxyType({"sort.rs": b"approved Rust source"}),
        data=b"[]",
        data_artifacts=MappingProxyType({}),
        dependencies=b"approved dependencies",
        dependency_artifacts=MappingProxyType({}),
        data_hash="data-hash",
        dependency_hash="dependency-hash",
        candidate_hash="candidate-hash",
        manifest_bytes=b"{}",
    )


def test_rust_build_records_toolchain_and_native_artifact_provenance(
    tmp_path: Path, monkeypatch: Any
) -> None:
    compiler = tmp_path / "rustc"
    compiler.write_bytes(b"pinned compiler executable")
    compiler_hash = hashlib.sha256(compiler.read_bytes()).hexdigest()
    monkeypatch.setattr(rust_adapter.sys, "platform", "linux")
    monkeypatch.setattr(
        rust_adapter.os,
        "uname",
        lambda: SimpleNamespace(machine="x86_64"),
        raising=False,
    )
    monkeypatch.setattr(rust_adapter.os, "access", lambda *_args: True)
    commands: list[list[str]] = []

    def run(command: list[str], cwd: Path, *_args: Any) -> tuple[int, bytes, bytes]:
        commands.append(command)
        if "--version" in command:
            return 0, b"rustc 1.90.0 (1159e78c4 2025-09-14)\n", b""
        if "-vV" in command:
            return 0, b"host: x86_64-unknown-linux-gnu\n", b""
        output = Path(command[command.index("-o") + 1])
        output.write_bytes(b"shared native library")
        return 0, b"", b""

    monkeypatch.setattr(rust_adapter, "_run_bounded", run)
    adapter = RustAdapter(
        _snapshot(),
        {
            "compiler": "rustc",
            "compiler_path": str(compiler),
            "compiler_version": "rustc 1.90.0 (1159e78c4 2025-09-14)",
            "compiler_sha256": compiler_hash,
            "target_architecture": "x86_64",
            "target_triple": "x86_64-unknown-linux-gnu",
            "operating_system": "linux",
            "source": "sort.rs",
            "flags": ["--edition=2021", "-Copt-level=2", "-Cpanic=abort"],
        },
        time.monotonic() + 5.0,
        lambda: False,
    )
    adapter._root = tmp_path / "build"
    adapter._root.mkdir()

    library = adapter._compile()

    assert library.name == "candidate.so"
    assert adapter.build_provenance["compiler_sha256"] == compiler_hash
    assert all(command[0] == str(compiler.resolve()) for command in commands)
    assert adapter.build_provenance["target_triple"] == "x86_64-unknown-linux-gnu"
    assert (
        adapter.build_provenance["artifact_sha256"]
        == hashlib.sha256(b"shared native library").hexdigest()
    )


def test_rust_execution_uses_the_shared_adapter_factory() -> None:
    snapshot = _snapshot()

    adapter = _create_execution_adapter(
        snapshot,
        {"language": "rust"},
        "sort",
        time.monotonic() + 5.0,
        lambda: False,
    )

    assert isinstance(adapter, RustAdapter)


def test_rust_adapter_rejects_rustup_proxy_as_the_pinned_compiler(
    tmp_path: Path, monkeypatch: Any
) -> None:
    proxy = tmp_path / "rustup"
    proxy.write_bytes(b"rustup proxy")
    monkeypatch.setattr(rust_adapter.sys, "platform", "linux")
    monkeypatch.setattr(
        rust_adapter.os,
        "uname",
        lambda: SimpleNamespace(machine="x86_64"),
        raising=False,
    )
    monkeypatch.setattr(rust_adapter.os, "access", lambda *_args: True)
    adapter = RustAdapter(
        _snapshot(),
        {
            "compiler": "rustc",
            "compiler_path": str(proxy),
            "compiler_version": "rustc 1.90.0",
            "compiler_sha256": hashlib.sha256(b"rustup proxy").hexdigest(),
            "target_architecture": "x86_64",
            "target_triple": "x86_64-unknown-linux-gnu",
            "operating_system": "linux",
            "source": "sort.rs",
            "flags": ["--edition=2021", "-Copt-level=2", "-Cpanic=abort"],
        },
        time.monotonic() + 5.0,
        lambda: False,
    )
    adapter._root = tmp_path / "build"
    adapter._root.mkdir()

    with pytest.raises(DomainError) as rejected:
        adapter._compile()

    assert rejected.value.code is ErrorCode.NOT_APPROVED
