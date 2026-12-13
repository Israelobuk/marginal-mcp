"""Host-approved C shared-library build and protocol-v1 invocation adapter."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Mapping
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
from marginal.benchmark.runner import WorkerProcess, _controlled_environment
from marginal.core.approval import ApprovedSnapshot
from marginal.errors import DomainError, ErrorCode

_ALLOWED_COMPILERS = {"cc", "gcc", "clang"}
_ALLOWED_FLAGS = {
    "-std=c11",
    "-O0",
    "-O1",
    "-O2",
    "-O3",
    "-Wall",
    "-Wextra",
}
_CAPTURE_BYTES = 8 * 1024


def _safe_relative(value: object) -> PurePosixPath:
    if not isinstance(value, str):
        raise DomainError(ErrorCode.NOT_APPROVED, "Approved C artifact path is invalid")
    posix = PurePosixPath(value)
    windows = PureWindowsPath(value)
    if (
        not value
        or "\\" in value
        or posix.is_absolute()
        or windows.is_absolute()
        or windows.drive
        or any(part in {"", ".", ".."} for part in posix.parts)
    ):
        raise DomainError(ErrorCode.NOT_APPROVED, "Approved C artifact path is invalid")
    return posix


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _json_plain(value: Any) -> Any:
    def normalize(item: Any) -> Any:
        if isinstance(item, Mapping):
            if any(not isinstance(key, str) for key in item):
                raise TypeError("JSON object keys must be strings")
            return {key: normalize(child) for key, child in item.items()}
        if isinstance(item, (list, tuple)):
            return [normalize(child) for child in item]
        return item

    try:
        normalized = normalize(value)
        return json.loads(
            json.dumps(normalized, allow_nan=False, separators=(",", ":"))
        )
    except (TypeError, ValueError) as exc:
        raise DomainError(
            ErrorCode.INVALID_ARGUMENT, "Native worker value is not strict JSON"
        ) from exc


def _run_bounded(
    command: list[str], cwd: Path, deadline: float, cancelled: Any
) -> tuple[int, bytes, bytes]:
    try:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=_controlled_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            start_new_session=True,
        )
    except (OSError, ValueError) as exc:
        raise DomainError(
            ErrorCode.TOOLCHAIN_UNAVAILABLE, "Approved C toolchain could not start"
        ) from exc

    output = bytearray()
    errors = bytearray()

    def drain(stream: Any, target: bytearray) -> None:
        while True:
            chunk = stream.read(4096)
            if not chunk:
                return
            if len(target) < _CAPTURE_BYTES:
                target.extend(chunk[: _CAPTURE_BYTES - len(target)])

    assert process.stdout is not None and process.stderr is not None
    readers = (
        threading.Thread(target=drain, args=(process.stdout, output), daemon=True),
        threading.Thread(target=drain, args=(process.stderr, errors), daemon=True),
    )
    for reader in readers:
        reader.start()
    failure: DomainError | None = None
    while process.poll() is None:
        if cancelled():
            failure = DomainError(ErrorCode.CANCELLED, "Benchmark cancelled")
            break
        if time.monotonic() >= deadline:
            failure = DomainError(ErrorCode.BUILD_TIMEOUT, "C build deadline exceeded")
            break
        time.sleep(0.02)
    if failure is not None:
        _terminate_group(process)
    try:
        returncode = process.wait(timeout=1.0)
    except subprocess.TimeoutExpired:
        _terminate_group(process)
        returncode = process.wait(timeout=1.0)
    for reader in readers:
        reader.join(timeout=0.5)
    if failure is not None:
        raise failure
    return returncode, bytes(output), bytes(errors)


def _terminate_group(process: subprocess.Popen[bytes]) -> None:
    kill_group = getattr(os, "killpg", None)
    terminate_signal = getattr(signal, "SIGTERM", None)
    kill_signal = getattr(signal, "SIGKILL", 9)
    if not callable(kill_group) or terminate_signal is None:
        if process.poll() is None:
            process.kill()
        return
    try:
        kill_group(process.pid, terminate_signal)
    except OSError:
        pass
    try:
        process.wait(timeout=0.3)
    except subprocess.TimeoutExpired:
        pass
    try:
        kill_group(process.pid, kill_signal)
    except OSError:
        if process.poll() is None:
            process.kill()


class CAdapter:
    """Build one approved C source into a private library and call fixed ABI."""

    def __init__(
        self,
        snapshot: ApprovedSnapshot,
        build: dict[str, Any],
        deadline: float,
        cancelled: Any,
        max_frame_bytes: int = DEFAULT_MAX_FRAME_BYTES,
    ) -> None:
        if max_frame_bytes <= 1 or max_frame_bytes > DEFAULT_MAX_FRAME_BYTES:
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "Invalid protocol frame limit"
            )
        self._snapshot = snapshot
        self._build = build
        self._deadline = deadline
        self._cancelled = cancelled
        self._max_frame_bytes = max_frame_bytes
        self._temp: tempfile.TemporaryDirectory[str] | None = None
        self._root: Path | None = None
        self._worker: WorkerProcess | None = None
        self._healthy = False
        self.build_seconds = 0.0
        self.build_provenance: dict[str, Any] = {}

    def __enter__(self) -> Self:
        if self._worker is not None:
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "C adapter is already running"
            )
        self._temp = tempfile.TemporaryDirectory(prefix="marginal-c-build-")
        self._root = Path(self._temp.name).resolve(strict=True)
        try:
            library = self._compile()
            worker_path = (
                Path(__file__).with_name("native_worker.py").resolve(strict=True)
            )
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
                str(library),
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
            self._exchange("setup", _json_plain(self._snapshot.configuration))
            self._healthy = True
            return self
        except BaseException:
            self._close_worker()
            self._remove_stage()
            raise

    def invoke(self, input_value: Any) -> InvocationResult:
        if not self._healthy or self._worker is None:
            raise DomainError(ErrorCode.EXECUTION_FAILED, "C worker is not ready")
        started = time.perf_counter_ns()
        try:
            response = self._exchange("run", _json_plain(input_value))
        except Exception:
            self._healthy = False
            raise
        elapsed = time.perf_counter_ns() - started
        sample = self._worker.resource_sample()
        cpu = sample.cpu_seconds
        peak = sample.sampled_peak_rss_bytes
        if cpu is not None and (not isinstance(cpu, (float, int)) or cpu < 0):
            cpu = None
        if peak is not None and (not isinstance(peak, int) or peak < 0):
            peak = None
        return InvocationResult(
            output=response.payload,
            function_latency_ns=response.function_latency_ns or 0,
            process_latency_ns=elapsed,
            cpu_seconds=float(cpu) if cpu is not None else None,
            peak_rss_bytes=peak,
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

    def _compile(self) -> Path:
        assert self._root is not None
        if sys.platform != "linux":
            raise DomainError(
                ErrorCode.UNSUPPORTED_PLATFORM,
                "The initial C adapter is supported on Linux only",
            )
        build = self._build
        compiler_id = build.get("compiler")
        expected_version = build.get("compiler_version")
        expected_compiler_hash = build.get("compiler_sha256")
        expected_architecture = build.get("target_architecture")
        expected_os = build.get("operating_system")
        source = build.get("source")
        flags = build.get("flags")
        if (
            compiler_id not in _ALLOWED_COMPILERS
            or not isinstance(expected_version, str)
            or not expected_version.strip()
            or not isinstance(expected_compiler_hash, str)
            or len(expected_compiler_hash) != 64
            or any(char not in "0123456789abcdef" for char in expected_compiler_hash)
            or expected_architecture != os.uname().machine
            or expected_os != sys.platform
            or not isinstance(source, str)
            or not isinstance(flags, list)
            or any(
                not isinstance(flag, str) or flag not in _ALLOWED_FLAGS
                for flag in flags
            )
            or len(set(flags)) != len(flags)
        ):
            raise DomainError(
                ErrorCode.NOT_APPROVED, "Approved C build configuration is invalid"
            )
        posix = _safe_relative(source)
        if source not in self._snapshot.artifacts:
            raise DomainError(
                ErrorCode.NOT_APPROVED, "Approved C source is not in the snapshot"
            )
        compiler = shutil.which(compiler_id, path=_controlled_environment().get("PATH"))
        if compiler is None:
            raise DomainError(
                ErrorCode.TOOLCHAIN_UNAVAILABLE,
                f"Approved C compiler '{compiler_id}' is unavailable",
            )
        compiler_path = Path(compiler).resolve(strict=True)
        compiler_hash = _hash_file(compiler_path)
        if compiler_hash != expected_compiler_hash:
            raise DomainError(
                ErrorCode.NOT_APPROVED,
                "Installed C compiler fingerprint differs from the approved build",
            )
        version_status, version_out, version_err = _run_bounded(
            [str(compiler_path), "--version"],
            self._root,
            min(self._deadline, time.monotonic() + 5.0),
            self._cancelled,
        )
        version_output = (version_out + version_err).decode("utf-8", errors="replace")
        actual_version = version_output.splitlines()[0] if version_output else ""
        if version_status != 0 or actual_version != expected_version:
            raise DomainError(
                ErrorCode.NOT_APPROVED,
                "Installed C compiler identity differs from the approved version "
                f"(status={version_status}, expected={expected_version!r}, "
                f"actual={actual_version!r})",
            )
        source_path = self._root.joinpath(*posix.parts)
        source_path.parent.mkdir(parents=True, exist_ok=True)
        source_path.write_bytes(self._snapshot.artifacts[source])
        for relative, content in self._snapshot.dependency_artifacts.items():
            dependency_path = _safe_relative(relative)
            target = self._root.joinpath(*dependency_path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        library_path = self._root / "candidate.so"
        command = [
            str(compiler_path),
            *flags,
            "-fPIC",
            "-shared",
            "-I",
            str(self._root),
            str(source_path),
            "-o",
            str(library_path),
        ]
        started = time.monotonic()
        try:
            status, stdout, stderr = _run_bounded(
                command, self._root, self._deadline, self._cancelled
            )
        finally:
            self.build_seconds = time.monotonic() - started
        if status != 0 or not library_path.is_file():
            # Diagnostics are bounded internally and do not expose arbitrary source output.
            _ = (stdout, stderr)
            raise DomainError(
                ErrorCode.BUILD_FAILED, "Approved C source did not compile"
            )
        config = {
            "compiler": compiler_id,
            "compiler_version": actual_version,
            "compiler_sha256": compiler_hash,
            "flags": flags,
            "source": source,
            "source_sha256": _sha256(self._snapshot.artifacts[source]),
            "dependency_sha256": self._snapshot.dependency_hash,
            "dependency_files": {
                name: _sha256(content)
                for name, content in self._snapshot.dependency_artifacts.items()
            },
            "target_architecture": expected_architecture,
            "operating_system": expected_os,
        }
        self.build_provenance = {
            **config,
            "compiler_path": str(compiler_path),
            "compiler_sha256": compiler_hash,
            "configuration_sha256": _sha256(
                json.dumps(config, sort_keys=True, separators=(",", ":")).encode()
            ),
            "build_seconds": self.build_seconds,
            "artifact": "candidate.so",
            "artifact_sha256": _hash_file(library_path),
        }
        if _hash_file(library_path) != self.build_provenance["artifact_sha256"]:
            raise DomainError(
                ErrorCode.ARTIFACT_CHANGED, "Built C artifact changed before use"
            )
        return library_path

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
                ErrorCode.EXECUTION_FAILED, "C worker protocol failure"
            ) from exc
        if response.status == "error":
            raise DomainError(
                ErrorCode.EXECUTION_FAILED, "C candidate operation failed"
            )
        return response

    def _close_worker(self) -> None:
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.__exit__(None, None, None)

    def _remove_stage(self) -> None:
        temporary, self._temp = self._temp, None
        self._root = None
        if temporary is not None:
            temporary.cleanup()
