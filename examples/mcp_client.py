"""Connect to a local Marginal stdio server and create a benchmark session.

Run with a host-owned config that approves at least one workload::

    uv run --locked --project . python examples/mcp_client.py --config PATH

This example intentionally creates a session only; candidate execution still
requires explicit host approval and an agent's later tool calls.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any, cast

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def _result_value(result: Any) -> dict[str, Any]:
    if result.isError:
        raise RuntimeError(result.content)
    if result.structuredContent is not None:
        return cast(dict[str, Any], result.structuredContent)
    for item in result.content:
        if item.type == "text":
            value = json.loads(item.text)
            if isinstance(value, dict):
                return cast(dict[str, Any], value)
    raise RuntimeError("Marginal returned no structured session result")


async def _run(config: Path, workload_id: str, name: str) -> None:
    root = Path(__file__).resolve().parents[1]
    parameters = StdioServerParameters(
        command="uv",
        args=[
            "run",
            "--locked",
            "--project",
            str(root),
            "marginal",
            "serve",
            "--config",
            str(config.resolve()),
        ],
        cwd=root,
    )
    async with stdio_client(parameters) as (read_stream, write_stream):  # noqa: SIM117
        async with ClientSession(read_stream, write_stream) as client:
            await client.initialize()
            available = {tool.name for tool in (await client.list_tools()).tools}
            if "create_session" not in available:
                raise RuntimeError("Connected server does not expose Marginal tools")
            result = await client.call_tool(
                "create_session",
                {
                    "name": name,
                    "workload_id": workload_id,
                    "objectives": [
                        {
                            "metric": "function_latency_ms",
                            "direction": "minimize",
                            "unit": "ms",
                        }
                    ],
                    "budget": {
                        "max_trials": 10,
                        "max_runtime_seconds": 300.0,
                    },
                },
            )
            print(json.dumps(_result_value(result), indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--workload", required=True, help="host-approved workload ID")
    parser.add_argument("--name", default="Marginal MCP example")
    args = parser.parse_args()
    asyncio.run(_run(args.config, args.workload, args.name))


if __name__ == "__main__":
    main()
