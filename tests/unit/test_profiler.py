import sys
import time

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
