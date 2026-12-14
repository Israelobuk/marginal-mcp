import sys
import threading
import time
from types import SimpleNamespace

import pytest

from marginal.benchmark.profiler import ProcessResourceMonitor


def test_monitor_reports_cpu_and_sampled_peak_rss_for_real_process() -> None:
    import subprocess

    process = subprocess.Popen(
        [sys.executable, "-c", "import time; x=bytearray(16_000_000); time.sleep(.25)"]
    )
    monitor = ProcessResourceMonitor(process.pid, interval_seconds=0.01)
    monitor.start()
    process.wait(timeout=5)
    time.sleep(0.05)
    monitor.stop()
    sample = monitor.sample()
    assert sample.scope == "worker_process_tree"
    assert (
        sample.cpu_supported
        and sample.cpu_seconds is not None
        and sample.cpu_seconds >= 0
    )
    assert (
        sample.rss_supported
        and sample.sampled_peak_rss_bytes is not None
        and sample.sampled_peak_rss_bytes > 0
    )
    assert sample.rss_is_lower_bound


def test_monitor_start_waits_for_first_process_tree_poll(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    poll_entered = threading.Event()
    allow_poll_to_finish = threading.Event()

    class DelayedProcess:
        pid = 123

        def children(self, *, recursive: bool = False) -> list[object]:
            assert recursive
            return []

        def cpu_times(self) -> SimpleNamespace:
            poll_entered.set()
            assert allow_poll_to_finish.wait(timeout=2)
            return SimpleNamespace(user=0.25, system=0.125)

        def memory_info(self) -> SimpleNamespace:
            return SimpleNamespace(rss=4096)

    process = DelayedProcess()
    monkeypatch.setattr(
        "marginal.benchmark.profiler.psutil.Process", lambda _pid: process
    )
    monitor = ProcessResourceMonitor(process.pid, interval_seconds=0.01)
    starter = threading.Thread(target=monitor.start)
    starter.start()
    try:
        assert poll_entered.wait(timeout=1)
        # start() must not return until the initial observation has been
        # published, even if the worker's first invocation is very short.
        assert starter.is_alive()
    finally:
        allow_poll_to_finish.set()
        starter.join(timeout=2)
        monitor.stop()

    assert not starter.is_alive()
    sample = monitor.sample()
    assert sample.cpu_supported
    assert sample.cpu_seconds == 0.375
    assert sample.rss_supported
    assert sample.sampled_peak_rss_bytes == 4096
