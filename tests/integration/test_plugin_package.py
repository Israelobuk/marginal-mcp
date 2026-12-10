"""Validate the portable plugin package wiring without network access."""

from __future__ import annotations

import json
from pathlib import Path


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
