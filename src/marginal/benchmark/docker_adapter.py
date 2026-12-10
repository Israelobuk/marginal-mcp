"""Restricted Docker transport for host-approved Python worker snapshots.

This is an opt-in adapter. The host must provide a content-addressed runner
image containing Python 3.12 and the standard library. A container reduces
ambient access; it is not a complete security boundary.
"""

from __future__ import annotations

import math
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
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
from marginal.benchmark.python_adapter import _json_plain, _normalize_entrypoint
from marginal.benchmark.runner import WorkerProcess
from marginal.core.approval import ApprovedSnapshot
from marginal.errors import DomainError, ErrorCode

_IMAGE_RE = re.compile(r"^[a-z0-9][a-z0-9._:/-]*@sha256:[a-f0-9]{64}$")
_MAX_FRAME_BYTES = 16 * 1024 * 1024
_MAX_RM_SECONDS = 5.0


@dataclass(frozen=True, slots=True)
class DockerLimits:
    """Host-owned resource limits; values never come from MCP arguments."""

    cpus: float = 1.0
    memory_bytes: int = 512 * 1024 * 1024
    pids: int = 128
    tmpfs_bytes: int = 64 * 1024 * 1024

    def __post_init__(self) -> None:
        if (
            not isinstance(self.cpus, (int, float))
            or isinstance(self.cpus, bool)
            or not math.isfinite(self.cpus)
            or self.cpus <= 0
        ):
            raise DomainError(ErrorCode.INVALID_ARGUMENT, "Docker CPU limit is invalid")
        for name, value in (
            ("memory", self.memory_bytes),
            ("PID", self.pids),
            ("tmpfs", self.tmpfs_bytes),
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise DomainError(
                    ErrorCode.INVALID_ARGUMENT, f"Docker {name} limit is invalid"
                )


class DockerAdapter:
    """Run an approved candidate in a pinned, read-only, resource-limited image.

    ``image`` is a host configuration value. It must refer to an existing image
    by digest; the MCP interface must never pass it through from a request.
    """

    def __init__(
        self,
        snapshot: ApprovedSnapshot,
        entrypoint: str,
        image: str,
        deadline: float,
        cancelled: Callable[[], bool],
        *,
        docker_executable: str = "docker",
        limits: DockerLimits = DockerLimits(),
        max_frame_bytes: int = DEFAULT_MAX_FRAME_BYTES,
    ) -> None:
        if not isinstance(image, str) or not _IMAGE_RE.fullmatch(image):
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT,
                "Container image must be a repository pinned by sha256 digest",
            )
        if ".." in image or "//" in image:
            raise DomainError(ErrorCode.INVALID_ARGUMENT, "Container image is invalid")
        if not isinstance(docker_executable, str) or not docker_executable:
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "Docker executable is invalid"
            )
        if deadline <= 0:
            raise DomainError(ErrorCode.INVALID_ARGUMENT, "Worker deadline is invalid")
        if not isinstance(max_frame_bytes, int) or isinstance(max_frame_bytes, bool):
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "Worker frame limit is invalid"
            )
        if max_frame_bytes <= 1 or max_frame_bytes > _MAX_FRAME_BYTES:
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "Worker frame limit is invalid"
            )

        self._snapshot = snapshot
        self._entrypoint = _normalize_entrypoint(entrypoint)
        self._image = image
        self._deadline = deadline
        self._cancelled = cancelled
        self._docker_executable = docker_executable
        self._limits = limits
        self._max_frame_bytes = max_frame_bytes
        self._temp: tempfile.TemporaryDirectory[str] | None = None
        self._root: Path | None = None
        self._worker: WorkerProcess | None = None
        self._container_name = f"marginal-{uuid4().hex}"
        self._container_started = False
        self._healthy = False
        self._configuration = _json_plain(snapshot.configuration)

    def __enter__(self) -> Self:
        if self._worker is not None:
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "Docker adapter is already running"
            )
        if shutil.which(self._docker_executable) is None:
            raise DomainError(
                ErrorCode.UNSUPPORTED_PLATFORM, "Docker CLI is unavailable"
            )
        self._temp = tempfile.TemporaryDirectory(prefix="marginal-container-")
        base = Path(self._temp.name).resolve()
        self._root = base / "work"
        self._root.mkdir()
        try:
            self._stage_approved_artifacts()
            self._validate_entrypoint_module()
            command = self._command()
            self._worker = WorkerProcess(
                command=command,
                cwd=self._root,
                deadline=self._deadline,
                cancelled=self._cancelled,
                max_frame_bytes=self._max_frame_bytes,
            )
            # Mark before spawn: a partially started docker run still needs rm.
            self._container_started = True
            self._worker.__enter__()
            self._exchange("handshake")
            self._exchange("setup", self._configuration)
            self._healthy = True
            return self
        except BaseException:
            self._healthy = False
            self._shutdown()
            raise

    def invoke(self, input_value: Any) -> InvocationResult:
        if not self._healthy or self._worker is None:
            raise DomainError(
                ErrorCode.EXECUTION_FAILED, "Container worker is not ready"
            )
        started = time.perf_counter_ns()
        try:
            response = self._exchange("run", _json_plain(input_value))
        except Exception:
            self._healthy = False
            raise
        elapsed = time.perf_counter_ns() - started
        # WorkerProcess monitors the local Docker client, not the container's
        # cgroup. Report container CPU/RSS as unavailable rather than mislabel it.
        return InvocationResult(
            output=response.payload,
            function_latency_ns=response.function_latency_ns or 0,
            process_latency_ns=elapsed,
            cpu_seconds=None,
            peak_rss_bytes=None,
        )

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        try:
            if self._worker is not None and self._healthy:
                try:
                    self._exchange("teardown")
                except DomainError:
                    pass
        finally:
            self._healthy = False
            self._shutdown()

    def _command(self) -> list[str]:
        assert self._root is not None
        source = Path(__file__).resolve()
        assert self._temp is not None
        base = Path(self._temp.name).resolve()
        support_dir = base / "support"
        marginal_dir = support_dir / "marginal"
        benchmark_dir = marginal_dir / "benchmark"
        marginal_dir.mkdir(parents=True, exist_ok=True)
        benchmark_dir.mkdir(parents=True, exist_ok=True)
        files = {
            marginal_dir / "__init__.py": source.parents[1] / "__init__.py",
            marginal_dir / "errors.py": source.parents[1] / "errors.py",
            benchmark_dir / "__init__.py": source.parent / "__init__.py",
            benchmark_dir / "protocol.py": source.parent / "protocol.py",
            benchmark_dir / "worker.py": source.parent / "worker.py",
        }
        for destination, original in files.items():
            resolved = original.resolve(strict=True)
            if not resolved.is_file() or resolved.is_symlink():
                raise DomainError(
                    ErrorCode.NOT_APPROVED, "Trusted worker source is unavailable"
                )
            destination.write_bytes(resolved.read_bytes())
        if "," in str(self._root) or "," in str(support_dir):
            raise DomainError(
                ErrorCode.UNSUPPORTED_PLATFORM,
                "Docker bind mount path contains an unsupported comma",
            )

        limits = self._limits
        source_mount = f"type=bind,src={self._root},dst=/work,readonly"
        support_mount = (
            f"type=bind,src={support_dir},dst=/opt/marginal-support,readonly"
        )
        bootstrap = (
            "import runpy,sys; sys.path.insert(0,'/opt/marginal-support'); "
            "runpy.run_path('/opt/marginal-support/marginal/benchmark/worker.py',"
            "run_name='__main__')"
        )
        return [
            self._docker_executable,
            "run",
            "--interactive",
            "--name",
            self._container_name,
            "--pull=never",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges=true",
            "--init",
            f"--pids-limit={limits.pids}",
            f"--memory={limits.memory_bytes}",
            f"--memory-swap={limits.memory_bytes}",
            f"--cpus={float(limits.cpus)}",
            "--user",
            "65532:65532",
            "--tmpfs",
            f"/tmp:rw,noexec,nosuid,nodev,size={limits.tmpfs_bytes}",
            "--mount",
            source_mount,
            "--mount",
            support_mount,
            "--workdir",
            "/work",
            "--entrypoint",
            "/usr/local/bin/python",
            self._image,
            "-I",
            "-B",
            "-u",
            "-c",
            bootstrap,
            "/work",
            self._entrypoint,
            str(self._max_frame_bytes),
        ]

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

    def _exchange(self, op: str, payload: Any = None) -> Response:
        assert self._worker is not None
        request_id = uuid4().hex
        try:
            frame = encode_request(
                request_id, op, payload, max_frame_bytes=self._max_frame_bytes
            )
            response = decode_response(
                self._worker.exchange(frame),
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
                ErrorCode.EXECUTION_FAILED, "Container worker protocol failure"
            ) from exc
        if response.status == "error":
            if self._cancelled():
                raise DomainError(ErrorCode.CANCELLED, "Benchmark cancelled")
            raise DomainError(ErrorCode.EXECUTION_FAILED, "Candidate execution failed")
        return response

    def _shutdown(self) -> None:
        worker, self._worker = self._worker, None
        cleanup_error: DomainError | None = None
        if worker is not None:
            try:
                worker.__exit__(None, None, None)
            except Exception as exc:  # noqa: BLE001 - always continue to container removal.
                cleanup_error = DomainError(
                    ErrorCode.EXECUTION_FAILED,
                    "Could not stop the Docker worker client",
                )
                cleanup_error.__cause__ = exc
        if self._container_started:
            self._container_started = False
            try:
                result = subprocess.run(
                    [self._docker_executable, "rm", "--force", self._container_name],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=_MAX_RM_SECONDS,
                    shell=False,
                    check=False,
                )
                if result.returncode != 0:
                    cleanup_error = cleanup_error or DomainError(
                        ErrorCode.EXECUTION_FAILED,
                        "Could not confirm removal of the Docker worker container",
                    )
            except (OSError, subprocess.SubprocessError) as exc:
                cleanup_error = cleanup_error or DomainError(
                    ErrorCode.EXECUTION_FAILED,
                    "Could not remove the Docker worker container",
                )
                cleanup_error.__cause__ = exc
        temp, self._temp = self._temp, None
        self._root = None
        if temp is not None:
            try:
                temp.cleanup()
            except OSError:
                pass
        if cleanup_error is not None:
            raise cleanup_error
