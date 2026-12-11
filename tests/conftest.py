from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.fixture
def coverage_subprocess_environment() -> dict[str, str] | None:
    """Opt MCP server subprocesses into coverage only during coverage runs."""
    if not (
        os.environ.get("COVERAGE_PROCESS_CONFIG")
        or os.environ.get("COVERAGE_PROCESS_START")
    ):
        return None
    environment = os.environ.copy()
    environment["COVERAGE_PROCESS_START"] = str(
        Path(__file__).resolve().parents[1] / "pyproject.toml"
    )
    return environment
