"""Verify build subprocess limits and native artifact path validation."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from types import MappingProxyType

import pytest

from marginal.benchmark.c_adapter import _json_plain, _run_bounded, _safe_relative
from marginal.errors import DomainError, ErrorCode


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
