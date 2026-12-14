"""Best-effort process-tree resource sampling for benchmark workers."""

from __future__ import annotations

import threading
from dataclasses import dataclass

import psutil  # type: ignore[import-untyped]


@dataclass(frozen=True, slots=True)
class ResourceSample:
    cpu_seconds: float | None
    sampled_peak_rss_bytes: int | None
    scope: str
    cpu_supported: bool
    rss_supported: bool
    children_included: bool
    rss_is_lower_bound: bool


class ProcessResourceMonitor:
    """Sample cumulative CPU and process-tree RSS while the worker runs."""

    def __init__(self, pid: int, *, interval_seconds: float = 0.01) -> None:
        if pid <= 0 or interval_seconds <= 0:
            raise ValueError("pid and interval must be positive")
        self._pid = pid
        self._interval = interval_seconds
        self._stop = threading.Event()
        self._first_poll_complete = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._cpu_by_pid: dict[int, float] = {}
        self._peak_rss = 0
        self._cpu_supported = False
        self._rss_supported = False
        self._children_included = True

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._run, name=f"marginal-resource-{self._pid}", daemon=True
        )
        self._thread.start()
        # Do not let the first candidate invocation race the monitor's initial
        # process-tree poll. The returned metrics remain sampled observations;
        # if the poll cannot read them, they stay unavailable.
        self._first_poll_complete.wait(timeout=max(1.0, self._interval * 4))

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=max(1.0, self._interval * 4))
            self._thread = None

    def sample(self) -> ResourceSample:
        with self._lock:
            cpu = sum(self._cpu_by_pid.values()) if self._cpu_supported else None
            rss = self._peak_rss if self._rss_supported else None
            return ResourceSample(
                cpu_seconds=cpu,
                sampled_peak_rss_bytes=rss,
                scope="worker_process_tree",
                cpu_supported=self._cpu_supported,
                rss_supported=self._rss_supported,
                children_included=self._children_included,
                rss_is_lower_bound=True,
            )

    def _run(self) -> None:
        first_poll = True
        while not self._stop.is_set():
            try:
                processes: list[psutil.Process] = []
                try:
                    root = psutil.Process(self._pid)
                    processes = [root, *root.children(recursive=True)]
                except psutil.Error:
                    try:
                        processes = [psutil.Process(self._pid)]
                    except psutil.Error:
                        processes = []
                cpu_values: dict[int, float] = {}
                rss_total = 0
                for process in processes:
                    try:
                        cpu_times = process.cpu_times()
                        cpu_values[process.pid] = cpu_times.user + cpu_times.system
                        rss_total += process.memory_info().rss
                    except psutil.NoSuchProcess:
                        continue
                    except psutil.AccessDenied:
                        self._children_included = False
                if processes:
                    with self._lock:
                        self._cpu_by_pid.update(cpu_values)
                        self._cpu_supported = self._cpu_supported or bool(cpu_values)
                        self._rss_supported = self._rss_supported or rss_total > 0
                        self._peak_rss = max(self._peak_rss, rss_total)
            finally:
                if first_poll:
                    self._first_poll_complete.set()
                    first_poll = False
            self._stop.wait(self._interval)
