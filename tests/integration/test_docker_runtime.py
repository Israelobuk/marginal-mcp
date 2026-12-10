"""Live container isolation probe; enabled by Linux CI with a pinned image."""

from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from marginal.benchmark.docker_adapter import DockerAdapter
from marginal.core.approval import ApprovedSnapshot


def test_container_runtime_enforces_read_only_network_and_unprivileged_policy() -> None:
    image = os.environ.get("MARGINAL_TEST_DOCKER_IMAGE")
    if sys.platform != "linux" or not image:
        pytest.skip("live Docker isolation probe runs only in configured Linux CI")

    candidate = b"""import os, socket
from pathlib import Path

def setup(config):
    return None

def execute(state, value):
    try:
        Path(__file__).write_text("modified")
        work_read_only = False
    except OSError:
        work_read_only = True
    root_read_only = bool(os.statvfs("/").f_flag & getattr(os, "ST_RDONLY", 1))
    try:
        socket.create_connection(("1.1.1.1", 80), timeout=0.5)
        network_disabled = False
    except OSError:
        network_disabled = True
    return {
        "uid": os.geteuid(),
        "work_read_only": work_read_only,
        "root_read_only": root_read_only,
        "network_disabled": network_disabled,
    }

def teardown(state):
    return None
"""
    snapshot = ApprovedSnapshot(
        workload_id="container-isolation-probe",
        candidate_id="isolation-probe",
        configuration={},
        manifest_hash="a" * 64,
        artifacts={"isolation_probe.py": candidate},
        data=b"",
        data_artifacts={},
        dependencies=b"",
        dependency_artifacts={},
        data_hash="b" * 64,
        dependency_hash="c" * 64,
        candidate_hash="d" * 64,
        manifest_bytes=b"{}",
    )
    adapter = DockerAdapter(
        snapshot,
        "isolation_probe:execute",
        image,
        time.monotonic() + 30,
        lambda: False,
    )
    container_name = adapter._container_name
    with adapter:
        result = adapter.invoke({})
    inspect = subprocess.run(
        ["docker", "inspect", container_name],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=5,
        check=False,
        shell=False,
    )

    assert result.output == {
        "uid": 65532,
        "work_read_only": True,
        "root_read_only": True,
        "network_disabled": True,
    }
    assert result.cpu_seconds is None
    assert result.peak_rss_bytes is None
    assert inspect.returncode != 0, "worker container was not removed after use"
