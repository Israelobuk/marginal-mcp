"""Bounded, deadline-aware lifecycle for a trusted worker subprocess."""

# Windows APIs below are present only in the Windows standard library surface.
# Their narrow attribute ignores are required when checking this file on POSIX.
# mypy: disable-error-code=unused-ignore

from __future__ import annotations

import os
import queue
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import IO, NoReturn, Self

from marginal.benchmark.profiler import ProcessResourceMonitor, ResourceSample
from marginal.errors import DomainError, ErrorCode

_MAX_ALLOWED_FRAME = 16 * 1024 * 1024
_STDERR_RETAIN_BYTES = 8 * 1024


class WorkerProcess:
    """Run a frozen host command and exchange bounded JSONL frames.

    On Windows the trusted worker is attached to a kill-on-close Job Object
    before this object allows any request to be written. Candidate loading must
    be triggered by a request handled by that trusted worker.
    """

    def __init__(
        self,
        command: list[str],
        cwd: Path,
        deadline: float,
        cancelled: Callable[[], bool],
        max_frame_bytes: int,
    ) -> None:
        if (
            not isinstance(command, list)
            or not command
            or any(not isinstance(part, str) or not part for part in command)
        ):
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT,
                "Worker command must be a non-empty argument list",
            )
        if max_frame_bytes <= 0 or max_frame_bytes > _MAX_ALLOWED_FRAME:
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "Worker frame limit is invalid"
            )
        if deadline <= 0:
            raise DomainError(ErrorCode.INVALID_ARGUMENT, "Worker deadline is invalid")
        self.command = tuple(command)
        self.cwd = Path(cwd)
        self.deadline = deadline
        self.cancelled = cancelled
        self.max_frame_bytes = max_frame_bytes
        self.process: subprocess.Popen[bytes] | None = None
        self._job_handle: int | None = None
        self._monitor: ProcessResourceMonitor | None = None
        self._responses: queue.Queue[bytes | None] = queue.Queue(maxsize=1)
        self._write_requests: queue.Queue[bytes | None] = queue.Queue(maxsize=1)
        self._stdout_thread: threading.Thread | None = None
        self._stderr_thread: threading.Thread | None = None
        self._writer_thread: threading.Thread | None = None
        self._stderr = bytearray()
        self._awaiting_response = threading.Event()
        self._failure: DomainError | None = None
        self._failure_lock = threading.Lock()
        self._closed = False

    def __enter__(self) -> Self:
        self.start()
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()

    def start(self) -> None:
        if self.process is not None:
            return
        self._check_abort()
        try:
            cwd = self.cwd.resolve(strict=True)
            if not cwd.is_dir():
                raise OSError
        except OSError as exc:
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "Worker directory is unavailable"
            ) from exc
        try:
            self.process = subprocess.Popen(
                self.command,
                cwd=cwd,
                env=_controlled_environment(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=False,
                bufsize=0,
                start_new_session=(os.name == "posix"),
                creationflags=(
                    subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
                    if os.name == "nt"
                    else 0
                ),
            )
        except (OSError, ValueError) as exc:
            raise DomainError(
                ErrorCode.EXECUTION_FAILED, "Worker process could not start"
            ) from exc
        try:
            if os.name == "nt":
                self._assign_windows_job()
            self._monitor = ProcessResourceMonitor(self.process.pid)
            self._monitor.start()
            self._stdout_thread = threading.Thread(
                target=self._read_stdout, daemon=True
            )
            self._stderr_thread = threading.Thread(
                target=self._drain_stderr, daemon=True
            )
            self._writer_thread = threading.Thread(
                target=self._write_stdin, daemon=True
            )
            self._stdout_thread.start()
            self._stderr_thread.start()
            self._writer_thread.start()
        except BaseException:
            self.close()
            raise

    def exchange(self, request: bytes) -> bytes:
        if self.process is None or self._closed:
            raise DomainError(ErrorCode.EXECUTION_FAILED, "Worker is not running")
        if not isinstance(request, bytes) or not request.endswith(b"\n"):
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT,
                "Worker request must be a newline-terminated byte frame",
            )
        if request.count(b"\n") != 1:
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT,
                "Worker request must contain exactly one frame",
            )
        if len(request) > self.max_frame_bytes:
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "Worker request exceeds the frame limit"
            )
        if self._awaiting_response.is_set() or not self._responses.empty():
            self._fail("Worker emitted an unexpected protocol frame")
        self._check_abort()
        self._awaiting_response.set()
        try:
            self._write_requests.put_nowait(request)
        except queue.Full as exc:
            self._awaiting_response.clear()
            self._fail("Worker input queue is full")
            raise AssertionError("unreachable") from exc
        try:
            while True:
                self._check_abort()
                failure = self._get_failure()
                if failure is not None:
                    raise failure
                remaining = self.deadline - time.monotonic()
                try:
                    response = self._responses.get(
                        timeout=min(0.05, max(0.001, remaining))
                    )
                except queue.Empty:
                    if self.process.poll() is not None:
                        self._fail("Worker exited before returning a response")
                    continue
                if response is None:
                    self._fail("Worker exited before returning a response")
                    raise AssertionError("unreachable")
                if not response.endswith(b"\n"):
                    self._fail("Worker response is not a complete line frame")
                return response
        finally:
            self._awaiting_response.clear()

    def resource_sample(self) -> ResourceSample:
        if self._monitor is None:
            return ResourceSample(
                None, None, "worker_process_tree", False, False, False, True
            )
        return self._monitor.sample()

    @property
    def stderr_excerpt(self) -> bytes:
        """Bounded diagnostic bytes, never included in caller-facing errors."""
        return bytes(self._stderr)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._write_requests.put(None) if not self._write_requests.full() else None
        process = self.process
        if process is not None:
            if os.name == "nt":
                self._close_windows_job()
                _terminate_process(process)
            else:
                _terminate_process_group(process)
            _close_pipe(process.stdin)
            _close_pipe(process.stdout)
            _close_pipe(process.stderr)
        for thread in (self._writer_thread, self._stdout_thread, self._stderr_thread):
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=0.5)
        if self._monitor is not None:
            self._monitor.stop()

    def _read_stdout(self) -> None:
        assert self.process is not None and self.process.stdout is not None
        stream = self.process.stdout
        while not self._closed:
            try:
                frame = stream.readline(self.max_frame_bytes + 1)
            except (OSError, ValueError):
                break
            if not frame:
                if self._awaiting_response.is_set():
                    self._put_response(None)
                return
            if len(frame) > self.max_frame_bytes or not frame.endswith(b"\n"):
                self._set_failure(
                    DomainError(
                        ErrorCode.EXECUTION_FAILED,
                        "Worker response exceeds the frame limit",
                    )
                )
                self._terminate_worker()
                return
            if not self._awaiting_response.is_set():
                self._set_failure(
                    DomainError(
                        ErrorCode.EXECUTION_FAILED,
                        "Worker emitted an unexpected protocol frame",
                    )
                )
                self._terminate_worker()
                return
            try:
                self._responses.put(frame, timeout=0.1)
            except queue.Full:
                self._set_failure(
                    DomainError(
                        ErrorCode.EXECUTION_FAILED, "Worker response queue overflowed"
                    )
                )
                self._terminate_worker()
                return

    def _write_stdin(self) -> None:
        assert self.process is not None and self.process.stdin is not None
        stream = self.process.stdin
        while not self._closed:
            try:
                request = self._write_requests.get(timeout=0.1)
            except queue.Empty:
                continue
            if request is None:
                return
            try:
                stream.write(request)
                stream.flush()
            except (BrokenPipeError, OSError, ValueError):
                self._set_failure(
                    DomainError(ErrorCode.EXECUTION_FAILED, "Worker input pipe closed")
                )
                return

    def _drain_stderr(self) -> None:
        assert self.process is not None and self.process.stderr is not None
        while not self._closed:
            try:
                chunk = self.process.stderr.read(4096)
            except (OSError, ValueError):
                return
            if not chunk:
                return
            remaining = _STDERR_RETAIN_BYTES - len(self._stderr)
            if remaining > 0:
                self._stderr.extend(chunk[:remaining])

    def _check_abort(self) -> None:
        if self.cancelled():
            self._terminate_worker()
            raise DomainError(ErrorCode.CANCELLED, "Worker execution was cancelled")
        if time.monotonic() >= self.deadline:
            self._terminate_worker()
            raise DomainError(
                ErrorCode.TIMEOUT, "Worker execution exceeded its deadline"
            )

    def _fail(self, message: str) -> NoReturn:
        self._set_failure(DomainError(ErrorCode.EXECUTION_FAILED, message))
        self._terminate_worker()
        failure = self._get_failure()
        assert failure is not None
        raise failure

    def _set_failure(self, error: DomainError) -> None:
        with self._failure_lock:
            if self._failure is None:
                self._failure = error

    def _get_failure(self) -> DomainError | None:
        with self._failure_lock:
            return self._failure

    def _put_response(self, response: bytes | None) -> None:
        try:
            self._responses.put_nowait(response)
        except queue.Full:
            pass

    def _terminate_worker(self) -> None:
        process = self.process
        if process is None:
            return
        if os.name == "nt":
            self._close_windows_job()
            _terminate_process(process)
        else:
            _terminate_process_group(process)

    def _assign_windows_job(self) -> None:
        assert self.process is not None
        try:
            self._job_handle = _create_windows_kill_job(self.process.pid)
        except OSError as exc:
            _terminate_process(self.process)
            raise DomainError(
                ErrorCode.UNSUPPORTED_PLATFORM,
                "Windows worker process containment is unavailable",
            ) from exc

    def _close_windows_job(self) -> None:
        if self._job_handle is not None:
            _close_windows_handle(self._job_handle)
            self._job_handle = None


def _controlled_environment() -> dict[str, str]:
    allowed = (
        "PATH",
        "SYSTEMROOT",
        "WINDIR",
        "TEMP",
        "TMP",
        "TMPDIR",
        "LANG",
        "LC_ALL",
    )
    environment = {name: os.environ[name] for name in allowed if name in os.environ}
    environment["PYTHONIOENCODING"] = "utf-8"
    environment["PYTHONUNBUFFERED"] = "1"
    return environment


def _close_pipe(pipe: IO[bytes] | None) -> None:
    if pipe is not None:
        try:
            pipe.close()
        except OSError:
            pass


def _terminate_process(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        try:
            process.terminate()
            process.wait(timeout=0.3)
        except (OSError, subprocess.TimeoutExpired):
            try:
                process.kill()
            except OSError:
                pass
    try:
        process.wait(timeout=0.3)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _terminate_process_group(process: subprocess.Popen[bytes]) -> None:
    pgid = process.pid
    killpg = getattr(os, "killpg", None)
    if killpg is None:
        _terminate_process(process)
        return
    try:
        killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=0.3)
    except subprocess.TimeoutExpired:
        pass
    # Kill the group even when its original leader has already exited.
    try:
        killpg(pgid, getattr(signal, "SIGKILL", 9))
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=0.3)
    except subprocess.TimeoutExpired:
        pass


def _create_windows_kill_job(pid: int) -> int:
    import ctypes
    from ctypes import wintypes

    class IoCounters(ctypes.Structure):
        _fields_ = [
            (name, ctypes.c_uint64)
            for name in (
                "ReadOperationCount",
                "WriteOperationCount",
                "OtherOperationCount",
                "ReadTransferCount",
                "WriteTransferCount",
                "OtherTransferCount",
            )
        ]

    class BasicLimitInformation(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class ExtendedLimitInformation(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimitInformation),
            ("IoInfo", IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    win_dll = ctypes.WinDLL  # type: ignore[attr-defined]
    win_error = ctypes.WinError  # type: ignore[attr-defined]
    get_last_error = ctypes.get_last_error  # type: ignore[attr-defined]
    kernel32 = win_dll("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise win_error(get_last_error())
    limits = ExtendedLimitInformation()
    limits.BasicLimitInformation.LimitFlags = (
        0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    )
    if not kernel32.SetInformationJobObject(
        job, 9, ctypes.byref(limits), ctypes.sizeof(limits)
    ):
        error = get_last_error()
        kernel32.CloseHandle(job)
        raise win_error(error)
    process_handle = kernel32.OpenProcess(0x0100 | 0x0001 | 0x1000, False, pid)
    if not process_handle:
        error = get_last_error()
        kernel32.CloseHandle(job)
        raise win_error(error)
    assigned = kernel32.AssignProcessToJobObject(job, process_handle)
    error = get_last_error()
    kernel32.CloseHandle(process_handle)
    if not assigned:
        kernel32.CloseHandle(job)
        raise win_error(error)
    return int(job)


def _close_windows_handle(handle: int) -> None:
    import ctypes

    ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(handle)  # type: ignore[attr-defined]
