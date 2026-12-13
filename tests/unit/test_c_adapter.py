"""Verify build subprocess limits and native artifact path validation."""

from __future__ import annotations

import hashlib
import sys
import time
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

import pytest

from marginal.benchmark import c_adapter
from marginal.benchmark.c_adapter import (
    CAdapter,
    _json_plain,
    _run_bounded,
    _safe_relative,
)
from marginal.core.approval import ApprovedSnapshot
from marginal.errors import DomainError, ErrorCode


def _snapshot(
    artifacts: dict[str, bytes] | None = None,
    dependencies: dict[str, bytes] | None = None,
) -> ApprovedSnapshot:
    files = artifacts or {"candidate.c": b"approved source"}
    dependency_files = dependencies or {"include/contract.h": b"approved header"}
    return ApprovedSnapshot(
        workload_id="c-test",
        candidate_id="candidate",
        configuration=MappingProxyType({}),
        manifest_hash="manifest-hash",
        artifacts=MappingProxyType(files),
        data=b"[]",
        data_artifacts=MappingProxyType({}),
        dependencies=b"approved dependencies",
        dependency_artifacts=MappingProxyType(dependency_files),
        data_hash="data-hash",
        dependency_hash="dependency-hash",
        candidate_hash="candidate-hash",
        manifest_bytes=b"{}",
    )


def _build(compiler_hash: str, **overrides: Any) -> dict[str, Any]:
    result: dict[str, Any] = {
        "compiler": "cc",
        "compiler_version": "Mock C compiler 1.0",
        "compiler_sha256": compiler_hash,
        "target_architecture": "test-arch",
        "operating_system": "linux",
        "source": "candidate.c",
        "flags": ["-std=c11", "-O2", "-Wall", "-Wextra"],
    }
    result.update(overrides)
    return result


def _linux_adapter_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(c_adapter.sys, "platform", "linux")
    monkeypatch.setattr(
        c_adapter.os,
        "uname",
        lambda: SimpleNamespace(machine="test-arch"),
        raising=False,
    )


def _adapter(
    root: Path, build: dict[str, Any], snapshot: ApprovedSnapshot | None = None
) -> CAdapter:
    adapter = CAdapter(
        snapshot or _snapshot(),
        build,
        time.monotonic() + 5.0,
        lambda: False,
    )
    adapter._root = root
    return adapter


def test_native_artifact_paths_reject_traversal_and_absolute_paths() -> None:
    assert _safe_relative("include/contract.h").parts == ("include", "contract.h")
    for unsafe in ("", "../escape.c", "/absolute.c", "C:\\outside.c", "a\\b.c"):
        with pytest.raises(DomainError) as rejected:
            _safe_relative(unsafe)
        assert rejected.value.code is ErrorCode.NOT_APPROVED


def test_json_plain_normalizes_nested_immutable_mappings() -> None:
    value = MappingProxyType({"nested": MappingProxyType({"items": (1, 2, 3)})})

    assert _json_plain(value) == {"nested": {"items": [1, 2, 3]}}


def test_build_process_output_is_drained_and_bounded(tmp_path: Path) -> None:
    command = [
        sys.executable,
        "-c",
        "import sys; sys.stdout.write('o' * 20000); sys.stderr.write('e' * 20000)",
    ]
    status, stdout, stderr = _run_bounded(
        command, tmp_path, time.monotonic() + 5.0, lambda: False
    )

    assert status == 0
    assert stdout == b"o" * 8192
    assert stderr == b"e" * 8192


def test_build_process_timeout_terminates_and_reports_timeout(tmp_path: Path) -> None:
    with pytest.raises(DomainError) as timed_out:
        _run_bounded(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            tmp_path,
            time.monotonic() + 0.1,
            lambda: False,
        )

    assert timed_out.value.code is ErrorCode.BUILD_TIMEOUT


def test_cancelled_build_process_is_terminated(tmp_path: Path) -> None:
    with pytest.raises(DomainError) as cancelled:
        _run_bounded(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            tmp_path,
            time.monotonic() + 5.0,
            lambda: True,
        )

    assert cancelled.value.code is ErrorCode.CANCELLED


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("compiler", "sh"),
        ("compiler_version", ""),
        ("compiler_sha256", "not-a-digest"),
        ("target_architecture", "other-arch"),
        ("operating_system", "win32"),
        ("source", "../candidate.c"),
        ("flags", ["-pipe"]),
        ("flags", ["-O2", "-O2"]),
    ],
)
def test_compile_rejects_invalid_pins_and_flags_before_toolchain_lookup(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    field: str,
    value: Any,
) -> None:
    _linux_adapter_environment(monkeypatch)
    monkeypatch.setattr(
        c_adapter.shutil,
        "which",
        lambda *_args, **_kwargs: pytest.fail("invalid pin reached compiler lookup"),
    )
    adapter = _adapter(
        tmp_path,
        _build("0" * 64, **{field: value}),
    )

    with pytest.raises(DomainError) as rejected:
        adapter._compile()

    assert rejected.value.code is ErrorCode.NOT_APPROVED


def test_compile_rejects_source_not_in_approved_snapshot(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _linux_adapter_environment(monkeypatch)
    adapter = _adapter(tmp_path, _build("0" * 64, source="other.c"))

    with pytest.raises(DomainError) as rejected:
        adapter._compile()

    assert rejected.value.code is ErrorCode.NOT_APPROVED


def test_compile_rejects_unavailable_compiler(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _linux_adapter_environment(monkeypatch)
    monkeypatch.setattr(c_adapter.shutil, "which", lambda *_args, **_kwargs: None)
    adapter = _adapter(tmp_path, _build("0" * 64))

    with pytest.raises(DomainError) as unavailable:
        adapter._compile()

    assert unavailable.value.code is ErrorCode.TOOLCHAIN_UNAVAILABLE


def test_compile_rejects_compiler_binary_hash_mismatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _linux_adapter_environment(monkeypatch)
    monkeypatch.setattr(
        c_adapter.shutil, "which", lambda *_args, **_kwargs: sys.executable
    )
    adapter = _adapter(tmp_path, _build("0" * 64))

    with pytest.raises(DomainError) as rejected:
        adapter._compile()

    assert rejected.value.code is ErrorCode.NOT_APPROVED


def test_compile_rejects_compiler_version_mismatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _linux_adapter_environment(monkeypatch)
    executable_hash = hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest()
    monkeypatch.setattr(
        c_adapter.shutil, "which", lambda *_args, **_kwargs: sys.executable
    )
    monkeypatch.setattr(
        c_adapter,
        "_run_bounded",
        lambda *_args, **_kwargs: (0, b"Different compiler 2.0\n", b""),
    )
    adapter = _adapter(tmp_path, _build(executable_hash))

    with pytest.raises(DomainError) as rejected:
        adapter._compile()

    assert rejected.value.code is ErrorCode.NOT_APPROVED


def test_compile_records_provenance_and_stages_approved_bytes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _linux_adapter_environment(monkeypatch)
    executable_hash = hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest()
    monkeypatch.setattr(
        c_adapter.shutil, "which", lambda *_args, **_kwargs: sys.executable
    )
    commands: list[list[str]] = []

    def run_bounded(
        command: list[str],
        cwd: Path,
        _deadline: float,
        _cancelled: Any,
    ) -> tuple[int, bytes, bytes]:
        commands.append(command)
        if command[-1] == "--version":
            return 0, b"Mock C compiler 1.0\n", b""
        library = Path(command[command.index("-o") + 1])
        library.write_bytes(b"compiled library")
        return 0, b"", b""

    monkeypatch.setattr(c_adapter, "_run_bounded", run_bounded)
    snapshot = _snapshot()
    adapter = _adapter(tmp_path, _build(executable_hash), snapshot)

    library = adapter._compile()

    assert library.read_bytes() == b"compiled library"
    assert (tmp_path / "candidate.c").read_bytes() == b"approved source"
    assert (tmp_path / "include" / "contract.h").read_bytes() == b"approved header"
    assert commands[1][1:5] == ["-std=c11", "-O2", "-Wall", "-Wextra"]
    assert "-fPIC" in commands[1]
    assert "-shared" in commands[1]
    assert adapter.build_provenance["compiler_sha256"] == executable_hash
    assert (
        adapter.build_provenance["source_sha256"]
        == hashlib.sha256(b"approved source").hexdigest()
    )
    assert adapter.build_provenance["dependency_files"] == {
        "include/contract.h": hashlib.sha256(b"approved header").hexdigest()
    }


@pytest.mark.parametrize("failure", ["nonzero", "timeout"])
def test_build_failure_cleans_temporary_stage(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure: str
) -> None:
    _linux_adapter_environment(monkeypatch)
    executable_hash = hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest()
    monkeypatch.setattr(
        c_adapter.shutil, "which", lambda *_args, **_kwargs: sys.executable
    )
    stages: list[Path] = []
    build_calls = 0

    def run_bounded(
        command: list[str],
        cwd: Path,
        _deadline: float,
        _cancelled: Any,
    ) -> tuple[int, bytes, bytes]:
        nonlocal build_calls
        stages.append(cwd)
        if command[-1] == "--version":
            return 0, b"Mock C compiler 1.0\n", b""
        build_calls += 1
        if failure == "timeout":
            raise DomainError(ErrorCode.BUILD_TIMEOUT, "build timed out")
        return 1, b"compiler detail", b"compiler detail"

    monkeypatch.setattr(c_adapter, "_run_bounded", run_bounded)
    adapter = CAdapter(
        _snapshot(),
        _build(executable_hash),
        time.monotonic() + 5.0,
        lambda: False,
    )

    with pytest.raises(DomainError) as failed:
        adapter.__enter__()

    assert failed.value.code is (
        ErrorCode.BUILD_TIMEOUT if failure == "timeout" else ErrorCode.BUILD_FAILED
    )
    assert build_calls == 1
    assert stages and not stages[-1].exists()
    assert adapter._temp is None
