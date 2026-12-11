"""Exercise adaptive suggestions through the real local MCP transport."""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any, cast

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def _payload(result: Any) -> dict[str, Any]:
    assert not result.isError, result.content
    if result.structuredContent is not None:
        return cast(dict[str, Any], result.structuredContent)
    for item in result.content:
        if item.type == "text":
            value = json.loads(item.text)
            if isinstance(value, dict):
                return cast(dict[str, Any], value)
    raise AssertionError("MCP tool response did not contain a JSON object")


def test_adaptive_mcp_response_is_predicted_and_candidate_is_registerable(
    tmp_path: Path, coverage_subprocess_environment: dict[str, str] | None
) -> None:
    async def exercise() -> None:
        root = Path(__file__).resolve().parents[2]
        source = root / "benchmarks" / "algorithms"
        workload_dir = tmp_path / "workload"
        shutil.copytree(source, workload_dir)
        manifest_path = workload_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["configurations"] = {"native": {"variant": ["fast", "safe"]}}
        manifest_bytes = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
        manifest_path.write_bytes(manifest_bytes)
        config_path = tmp_path / "host.toml"
        config_path.write_text(
            "\n".join(
                (
                    f"workspace_roots = [{json.dumps(str(workload_dir))}]",
                    f"database_path = {json.dumps(str(tmp_path / 'marginal.duckdb'))}",
                    "",
                    "[[approved_manifests]]",
                    'id = "sort-v1"',
                    f"path = {json.dumps(str(manifest_path))}",
                    f'sha256 = "{hashlib.sha256(manifest_bytes).hexdigest()}"',
                    "",
                )
            ),
            encoding="utf-8",
        )
        server_parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "marginal", "serve", "--config", str(config_path)],
            cwd=root,
            env=coverage_subprocess_environment,
        )
        async with (
            stdio_client(server_parameters) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as client,
        ):
            await client.initialize()
            tools = await client.list_tools()
            assert "suggest_adaptive_configuration" in {
                item.name for item in tools.tools
            }
            session = _payload(
                await client.call_tool(
                    "create_session",
                    {
                        "name": "adaptive MCP response",
                        "workload_id": "sort-v1",
                        "objectives": [
                            {
                                "metric": "function_latency_ms",
                                "direction": "minimize",
                                "unit": "ms",
                            }
                        ],
                        "budget": {"max_trials": 2, "max_runtime_seconds": 10.0},
                    },
                )
            )
            session_id = session["session_id"]
            suggestion = _payload(
                await client.call_tool(
                    "suggest_adaptive_configuration",
                    {
                        "session_id": session_id,
                        "implementation_ref": "native",
                        "objective_metric": "function_latency_ms",
                        "parameter_specs": [
                            {
                                "kind": "categorical",
                                "name": "variant",
                                "choices": ["fast", "safe"],
                            }
                        ],
                        "seed": 41,
                    },
                )
            )
            assert suggestion["is_prediction"] is True
            assert suggestion["empirically_validated"] is False
            assert "objective_estimate" not in suggestion
            assert "predicted_objective" not in suggestion
            assert suggestion["content_hash"]
            assert suggestion["candidate_id"]
            assert suggestion["candidate_registered"] is False
            assert suggestion["configuration"] in (
                {"variant": "fast"},
                {"variant": "safe"},
            )
            registered = _payload(
                await client.call_tool(
                    "register_candidate",
                    {
                        "session_id": session_id,
                        "implementation_ref": suggestion["implementation_ref"],
                        "configuration": suggestion["configuration"],
                    },
                )
            )
            assert registered["candidate_id"] == suggestion["candidate_id"]
            assert registered["content_hash"] == suggestion["content_hash"]

    asyncio.run(exercise())
