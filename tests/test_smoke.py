import subprocess
import sys
import sysconfig
from importlib.metadata import version
from pathlib import Path

import pytest

import marginal


def test_package_import() -> None:
    assert marginal.__name__ == "marginal"


def test_official_fastmcp_api() -> None:
    from mcp.server.fastmcp import FastMCP

    assert FastMCP("test").name == "test"


@pytest.mark.parametrize("entry_point", ["module", "script"])
def test_cli_version(entry_point: str) -> None:
    if entry_point == "module":
        command = [sys.executable, "-m", "marginal"]
    else:
        script = "marginal.exe" if sys.platform == "win32" else "marginal"
        command = [str(Path(sysconfig.get_path("scripts")) / script)]

    result = subprocess.run(
        [*command, "--version"], capture_output=True, text=True, check=True
    )

    assert result.stdout == f"marginal {version('marginal-mcp')}\n"
    assert result.stderr == ""
