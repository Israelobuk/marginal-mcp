"""Validate the portable plugin package wiring without network access."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from zipfile import ZipFile


def _load_builder():
    builder_path = Path(__file__).resolve().parents[2] / "scripts" / "package_plugin.py"
    spec = importlib.util.spec_from_file_location(
        "marginal_package_plugin", builder_path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build


def test_plugin_manifests_and_skill_point_to_local_stdio_server() -> None:
    root = Path(__file__).resolve().parents[2]
    plugin = json.loads((root / "plugin.json").read_text(encoding="utf-8"))
    mcp = json.loads((root / "mcp.json").read_text(encoding="utf-8"))
    marketplace = json.loads(
        (root / ".agents" / "plugins" / "marketplace.json").read_text(encoding="utf-8")
    )

    assert plugin["name"] == "marginal"
    assert plugin["version"]
    (entry,) = marketplace["plugins"]
    assert marketplace["name"]
    assert entry["name"] == "marginal"
    assert entry["source"] == {"source": "local", "path": "./"}
    assert entry["policy"]["installation"] == "AVAILABLE"
    server = mcp["mcpServers"]["marginal"]
    assert server["type"] == "stdio"
    assert server["command"] == "uv"
    assert server["args"][:5] == [
        "run",
        "--locked",
        "--project",
        "${PLUGIN_ROOT}",
        "marginal",
    ]
    assert server["args"][5:] == ["serve", "--config", "${PLUGIN_DATA}/config.toml"]
    assert server["cwd"] == "${PLUGIN_ROOT}"

    skill = (root / "skills" / "marginal" / "SKILL.md").read_text(encoding="utf-8")
    assert skill.startswith("---\nname: marginal\n")
    assert "create_session" in skill


def test_plugin_archive_has_runtime_and_excludes_host_data(tmp_path: Path) -> None:
    archive_path = _load_builder()(tmp_path / "marginal-plugin.zip")
    with ZipFile(archive_path) as archive:
        names = set(archive.namelist())

    assert ".agents/plugins/marketplace.json" in names
    assert "plugin.json" in names
    assert "mcp.json" in names
    assert "uv.lock" in names
    assert "LICENSE" in names
    assert "skills/marginal/SKILL.md" in names
    assert "src/marginal/storage/migrations/001_initial.sql" in names
    assert "src/marginal_evaluation/__init__.py" in names
    assert "benchmarks/algorithms/manifest.json" in names
    assert "benchmarks/inference/manifest.json" in names
    assert not any(name.endswith((".duckdb", ".wal", ".pyc")) for name in names)
    assert not any(name.endswith("config.toml") for name in names)
