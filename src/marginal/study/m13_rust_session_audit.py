"""Refresh and verify a completed Rust study using two fresh MCP server processes."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
from typing import Any, cast

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from marginal.study.m13_rust_sorting import _export_raw_session, _tool_value


async def _call(client: ClientSession, name: str, args: dict[str, Any]) -> Any:
    result = await client.call_tool(name, args)
    return _tool_value(result, name, args)


async def _server_readback(
    parameters: StdioServerParameters, session_id: str
) -> dict[str, Any]:
    async with (
        stdio_client(parameters) as (read_stream, write_stream),
        ClientSession(read_stream, write_stream) as client,
    ):
        await client.initialize()
        readback = await _call(
            client, "get_session", {"session_id": session_id, "limit": 100}
        )
        return cast(dict[str, Any], readback)


async def _run(args: argparse.Namespace) -> dict[str, Any]:
    project = Path(args.project).expanduser().resolve(strict=True)
    config = Path(args.config).expanduser().resolve(strict=True)
    output = Path(args.output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    parameters = StdioServerParameters(
        command="uv",
        args=[
            "run",
            "--locked",
            "--project",
            str(project),
            "marginal",
            "serve",
            "--config",
            str(config),
        ],
        cwd=str(project),
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
    )
    evidence: dict[str, Any] = {"session_id": args.session_id, "calls": []}
    async with (
        stdio_client(parameters) as (read_stream, write_stream),
        ClientSession(read_stream, write_stream) as client,
    ):
        await client.initialize()
        optimized = await _call(client, "optimize", {"session_id": args.session_id})
        evidence["calls"].append(
            {"server_process": 1, "tool": "optimize", "response": optimized}
        )
        same_server = await _call(
            client,
            "get_session",
            {"session_id": args.session_id, "limit": 100},
        )
        evidence["calls"].append(
            {"server_process": 1, "tool": "get_session", "response": same_server}
        )
    print(
        "First fresh MCP server recalculated recommendation and read persisted session",
        flush=True,
    )

    # A second independent process confirms that the refreshed recommendation survived shutdown.
    second = await _server_readback(parameters, args.session_id)
    first_recommendation = same_server.get("recommendation")
    second_recommendation = second.get("recommendation")
    first_ids = sorted(item["id"] for item in same_server.get("experiments", []))
    second_ids = sorted(item["id"] for item in second.get("experiments", []))
    if first_recommendation != second_recommendation or first_ids != second_ids:
        raise RuntimeError(
            "Recommendation or experiment IDs changed across fresh MCP processes"
        )
    evidence["calls"].append(
        {"server_process": 2, "tool": "get_session", "response": second}
    )
    evidence["fresh_process_recommendations_match"] = True
    evidence["fresh_process_experiment_ids_match"] = True
    evidence["experiment_ids"] = second_ids
    evidence["recommendation"] = second_recommendation
    raw_path = output.with_name("raw-database.json")
    _export_raw_session(config, args.session_id, raw_path)
    evidence["raw_database_export"] = str(raw_path)
    output.write_text(
        json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "verified": True,
                "experiments": len(second_ids),
                "recommendation": second_recommendation,
            },
            indent=2,
        ),
        flush=True,
    )
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=str(Path(__file__).resolve().parents[3]))
    parser.add_argument(
        "--config", default=str(Path.home() / ".config" / "marginal" / "config.toml")
    )
    parser.add_argument("--session-id", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    asyncio.run(_run(args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
