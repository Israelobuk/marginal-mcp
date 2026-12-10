"""Execute an approved Python snapshot through the trusted JSON worker."""

from __future__ import annotations

import math
import re
import shutil
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Self
from uuid import uuid4

from marginal.benchmark.adapter import InvocationResult
from marginal.benchmark.protocol import (
    DEFAULT_MAX_FRAME_BYTES,
    Response,
    decode_response,
    encode_request,
)
from marginal.benchmark.runner import WorkerProcess
from marginal.core.approval import ApprovedSnapshot
from marginal.errors import DomainError, ErrorCode

_ENTRYPOINT_RE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*:[A-Za-z_][A-Za-z0-9_]*$"
)


def _normalize_entrypoint(value: str) -> str:
    if ":" in value:
        if _ENTRYPOINT_RE.fullmatch(value):
            return value
        raise DomainError(
            ErrorCode.INVALID_ARGUMENT, "Invalid approved Python entry point"
        )
    path = PurePosixPath(value)
    windows = PureWindowsPath(value)
    if (
        not value.endswith(".py")
        or path.is_absolute()
        or windows.is_absolute()
        or windows.drive
        or "\\" in value
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise DomainError(
            ErrorCode.INVALID_ARGUMENT, "Invalid approved Python entry point"
        )
    module_name = ".".join(path.with_suffix("").parts)
    normalized = f"{module_name}:execute"
    if not _ENTRYPOINT_RE.fullmatch(normalized):
        raise DomainError(
            ErrorCode.INVALID_ARGUMENT, "Invalid approved Python entry point"
        )
    return normalized


def _json_plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _json_plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_plain(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("non-finite JSON number")
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    raise ValueError("value is not JSON-compatible")


class PythonAdapter:
    """Long-lived worker adapter around a host-approved immutable snapshot."""

    def __init__(
        self,
        snapshot: ApprovedSnapshot,
        entrypoint: str,
        deadline: float,
        cancelled: Callable[[], bool],
        max_frame_bytes: int = DEFAULT_MAX_FRAME_BYTES,
    ) -> None:
        entrypoint = _normalize_entrypoint(entrypoint)
        if max_frame_bytes <= 1:
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "Invalid protocol frame limit"
            )
        self._snapshot = snapshot
        self._entrypoint = entrypoint
        self._deadline = deadline
        self._cancelled = cancelled
        self._max_frame_bytes = max_frame_bytes
        self._temp: tempfile.TemporaryDirectory[str] | None = None
        self._root: Path | None = None
        self._worker: WorkerProcess | None = None
        self._healthy = False
        self._configuration = _json_plain(snapshot.configuration)

    def __enter__(self) -> Self:
        if self._worker is not None:
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "Python adapter is already running"
            )
        self._temp = tempfile.TemporaryDirectory(prefix="marginal-worker-")
        self._root = Path(self._temp.name).resolve()
        try:
            self._stage_approved_artifacts()
            self._validate_entrypoint_module()
            worker_path = Path(__file__).with_name("worker.py").resolve(strict=True)
            source_root = worker_path.parents[2]
            bootstrap = (
                "import runpy,sys; "
                f"sys.path.insert(0,{str(source_root)!r}); "
                f"runpy.run_path({str(worker_path)!r},run_name='__main__')"
            )
            command = [
                sys.executable,
                "-I",
                "-B",
                "-u",
                "-c",
                bootstrap,
                str(self._root),
                self._entrypoint,
                str(self._max_frame_bytes),
            ]
            self._worker = WorkerProcess(
                command=command,
                cwd=self._root,
                deadline=self._deadline,
                cancelled=self._cancelled,
                max_frame_bytes=self._max_frame_bytes,
            )
            self._worker.__enter__()
            self._exchange("handshake")
            self._exchange("setup", self._configuration)
            self._healthy = True
            return self
        except Exception:
            self._close_worker()
            self._remove_stage()
            raise

    def invoke(self, input_value: Any) -> InvocationResult:
        if not self._healthy or self._worker is None:
            raise DomainError(ErrorCode.EXECUTION_FAILED, "Python worker is not ready")
        started = time.perf_counter_ns()
        try:
            response = self._exchange("run", _json_plain(input_value))
        except Exception:
            self._healthy = False
            raise
        elapsed = time.perf_counter_ns() - started
        sample = self._worker.resource_sample()
        cpu_seconds = getattr(sample, "cpu_seconds", None)
        peak_rss_bytes = getattr(sample, "sampled_peak_rss_bytes", None)
        if cpu_seconds is not None and (
            not isinstance(cpu_seconds, (int, float))
            or isinstance(cpu_seconds, bool)
            or not math.isfinite(cpu_seconds)
            or cpu_seconds < 0
        ):
            cpu_seconds = None
        if peak_rss_bytes is not None and (
            not isinstance(peak_rss_bytes, int)
            or isinstance(peak_rss_bytes, bool)
            or peak_rss_bytes < 0
        ):
            peak_rss_bytes = None
        return InvocationResult(
            output=response.payload,
            function_latency_ns=response.function_latency_ns or 0,
            process_latency_ns=elapsed,
            cpu_seconds=float(cpu_seconds) if cpu_seconds is not None else None,
            peak_rss_bytes=peak_rss_bytes,
        )

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        if self._worker is not None and self._healthy:
            try:
                self._exchange("teardown")
            except DomainError:
                pass
        self._healthy = False
        self._close_worker()
        self._remove_stage()

    def _exchange(self, op: str, payload: Any = None) -> Response:
        assert self._worker is not None
        request_id = uuid4().hex
        try:
            frame = encode_request(
                request_id, op, payload, max_frame_bytes=self._max_frame_bytes
            )
            raw = self._worker.exchange(frame)
            response = decode_response(
                raw,
                expected_id=request_id,
                expected_op=op,
                max_frame_bytes=self._max_frame_bytes,
            )
        except DomainError as exc:
            if self._cancelled() and exc.code is not ErrorCode.CANCELLED:
                raise DomainError(ErrorCode.CANCELLED, "Benchmark cancelled") from exc
            raise
        except (TypeError, ValueError, UnicodeError) as exc:
            raise DomainError(
                ErrorCode.EXECUTION_FAILED, "Worker protocol failure"
            ) from exc
        if response.status == "error":
            if self._cancelled():
                raise DomainError(ErrorCode.CANCELLED, "Benchmark cancelled")
            raise DomainError(ErrorCode.EXECUTION_FAILED, "Candidate execution failed")
        return response

    def _stage_approved_artifacts(self) -> None:
        assert self._root is not None
        for relative, content in self._snapshot.artifacts.items():
            if not isinstance(relative, str) or not isinstance(content, bytes):
                raise DomainError(
                    ErrorCode.NOT_APPROVED, "Approved artifact snapshot is invalid"
                )
            posix = PurePosixPath(relative)
            windows = PureWindowsPath(relative)
            if (
                not relative
                or "\\" in relative
                or posix.is_absolute()
                or windows.is_absolute()
                or windows.drive
                or any(part in {"", ".", ".."} for part in posix.parts)
            ):
                raise DomainError(
                    ErrorCode.NOT_APPROVED, "Approved artifact path is invalid"
                )
            target = self._root.joinpath(*posix.parts)
            resolved = target.resolve()
            if resolved != self._root and self._root not in resolved.parents:
                raise DomainError(
                    ErrorCode.NOT_APPROVED, "Approved artifact path escapes staging"
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                with target.open("xb") as stream:
                    stream.write(content)
            except OSError as exc:
                raise DomainError(
                    ErrorCode.NOT_APPROVED, "Could not stage approved artifact"
                ) from exc

    def _validate_entrypoint_module(self) -> None:
        assert self._root is not None
        module_name = self._entrypoint.split(":", maxsplit=1)[0]
        module_path = self._root.joinpath(*module_name.split("."))
        if (
            not module_path.with_suffix(".py").is_file()
            and not (module_path / "__init__.py").is_file()
        ):
            raise DomainError(
                ErrorCode.NOT_APPROVED,
                "Entry point module is not present in approved artifacts",
            )

    def _close_worker(self) -> None:
        worker, self._worker = self._worker, None
        if worker is not None:
            try:
                worker.__exit__(None, None, None)
            except (DomainError, OSError):
                pass

    def _remove_stage(self) -> None:
        temp, self._temp = self._temp, None
        self._root = None
        if temp is not None:
            try:
                temp.cleanup()
            except OSError:
                shutil.rmtree(temp.name, ignore_errors=True)
