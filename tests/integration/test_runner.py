import sys
import threading
import time
from pathlib import Path

import psutil
import pytest

from marginal.benchmark.runner import WorkerProcess
from marginal.errors import DomainError, ErrorCode

PYTHON = sys.executable


def _worker(
    code: str,
    tmp_path: Path,
    *,
    deadline_seconds: float = 5.0,
    cancelled=None,
    max_frame_bytes: int = 4096,
) -> WorkerProcess:
    return WorkerProcess(
        [PYTHON, "-u", "-c", code],
        tmp_path,
        time.monotonic() + deadline_seconds,
        cancelled or (lambda: False),
        max_frame_bytes,
    )


def test_worker_exchanges_bounded_newline_frames(tmp_path: Path) -> None:
    with _worker(
        "import sys; [sys.stdout.buffer.write(line) or sys.stdout.flush() for line in sys.stdin.buffer]",
        tmp_path,
    ) as worker:
        assert worker.exchange(b'{"ok":1}\n') == b'{"ok":1}\n'


def test_worker_rejects_oversized_request(tmp_path: Path) -> None:
    with (
        _worker(
            "import sys; sys.stdin.buffer.read()", tmp_path, max_frame_bytes=8
        ) as worker,
        pytest.raises(DomainError) as error,
    ):
        worker.exchange(b"012345678\n")
    assert error.value.code is ErrorCode.INVALID_ARGUMENT


def test_worker_rejects_multiple_request_frames(tmp_path: Path) -> None:
    with (
        _worker("import sys; sys.stdin.buffer.read()", tmp_path) as worker,
        pytest.raises(DomainError) as error,
    ):
        worker.exchange(b"one\ntwo\n")
    assert error.value.code is ErrorCode.INVALID_ARGUMENT


def test_worker_rejects_oversized_stdout_without_buffering_it(tmp_path: Path) -> None:
    code = "import sys; sys.stdin.buffer.readline(); print('x'*1000000, flush=True); import time; time.sleep(10)"
    with (
        _worker(code, tmp_path, max_frame_bytes=128) as worker,
        pytest.raises(DomainError) as error,
    ):
        worker.exchange(b"go\n")
    assert error.value.code is ErrorCode.EXECUTION_FAILED


def test_worker_bounds_and_drains_noisy_stderr(tmp_path: Path) -> None:
    code = "import sys; sys.stdin.buffer.readline(); sys.stderr.write('x'*2000000); sys.stderr.flush(); print('ok', flush=True)"
    with _worker(code, tmp_path) as worker:
        assert worker.exchange(b"go\n").rstrip(b"\r\n") == b"ok"
        assert len(worker.stderr_excerpt) <= 8192


def test_worker_enforces_absolute_deadline(tmp_path: Path) -> None:
    code = "import sys,time; sys.stdin.buffer.readline(); time.sleep(10)"
    with (
        _worker(code, tmp_path, deadline_seconds=0.2) as worker,
        pytest.raises(DomainError) as error,
    ):
        worker.exchange(b"go\n")
    assert error.value.code is ErrorCode.TIMEOUT


def test_worker_propagates_cancellation(tmp_path: Path) -> None:
    cancel_event = threading.Event()
    cancelled = cancel_event.is_set
    worker = _worker("import time; time.sleep(10)", tmp_path, cancelled=cancelled)
    timer = threading.Timer(0.15, cancel_event.set)
    timer.start()
    with pytest.raises(DomainError) as error, worker:
        worker.exchange(b"go\n")
    timer.join(timeout=1)
    assert error.value.code is ErrorCode.CANCELLED


def test_worker_reports_crash_without_leaking_stderr(tmp_path: Path) -> None:
    code = "import sys; sys.stdin.buffer.readline(); print('private detail', file=sys.stderr); sys.exit(3)"
    with _worker(code, tmp_path) as worker, pytest.raises(DomainError) as error:
        worker.exchange(b"go\n")
    assert error.value.code is ErrorCode.EXECUTION_FAILED
    assert "private detail" not in str(error.value)


def test_worker_stops_descendant_after_leader_exits(tmp_path: Path) -> None:
    pidfile = tmp_path / "child.pid"
    code = (
        "import subprocess,sys; child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); "
        f"open({str(pidfile)!r},'w').write(str(child.pid)); print('started', flush=True); sys.stdin.buffer.readline()"
    )
    with _worker(code, tmp_path) as worker:
        assert worker.exchange(b"go\n").rstrip(b"\r\n") == b"started"
        child_pid = int(pidfile.read_text())
        worker.process.terminate()
        worker.process.wait(timeout=2)
    for _ in range(30):
        if not psutil.pid_exists(child_pid):
            break
        time.sleep(0.05)
    assert not psutil.pid_exists(child_pid)


def test_worker_rejects_bad_command_and_working_directory(tmp_path: Path) -> None:
    with pytest.raises(DomainError) as error:
        WorkerProcess(
            "python -c pass", tmp_path, time.monotonic() + 1, lambda: False, 100
        )  # type: ignore[arg-type]
    assert error.value.code is ErrorCode.INVALID_ARGUMENT
    worker = WorkerProcess(
        [PYTHON], tmp_path / "missing", time.monotonic() + 1, lambda: False, 100
    )
    with pytest.raises(DomainError) as error, worker:
        pass
    assert error.value.code is ErrorCode.INVALID_ARGUMENT
