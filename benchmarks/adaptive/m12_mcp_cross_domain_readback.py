"""Freshly retrieve and compare every persisted M12 cross-domain session."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any, cast

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


def _payload(result: Any) -> dict[str, Any]:
    if result.isError:
        raise RuntimeError(str(result.content))
    if result.structuredContent is not None:
        return cast(dict[str, Any], result.structuredContent)
    for item in result.content:
        if item.type == "text":
            value = json.loads(item.text)
            if isinstance(value, dict):
                return cast(dict[str, Any], value)
    raise RuntimeError("MCP response did not contain a JSON object")


async def _run(args: argparse.Namespace) -> None:
    report = cast(dict[str, Any], json.loads(args.study.read_text(encoding="utf-8")))
    if report.get("complete") is not True or len(report.get("runs", [])) != 72:
        raise RuntimeError("study is incomplete or has an unexpected session count")
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "marginal", "serve", "--config", str(args.config)],
        cwd=Path(__file__).resolve().parents[2],
    )
    async with stdio_client(params) as (read_stream, write_stream):  # noqa: SIM117
        async with ClientSession(read_stream, write_stream) as client:
            await client.initialize()
            readbacks: list[dict[str, Any]] = []
            for run in report["runs"]:
                session_id = str(run["session_id"])
                baseline_ref = str(
                    report["verified_approvals"][run["workload_id"]]["baseline"]
                )
                candidate_ids = dict(run["candidate_ids"])
                baseline_id = candidate_ids.get(f"{baseline_ref}[{{}}]")
                if not isinstance(baseline_id, str):
                    raise RuntimeError(  # noqa: TRY004
                        f"baseline registration missing: {session_id}"
                    )
                measured_ids = list(
                    dict.fromkeys(
                        str(row["candidate_id"]) for row in run["experiments"]
                    )
                )
                ordered_ids = ([baseline_id] if baseline_id in measured_ids else []) + [
                    item for item in measured_ids if item != baseline_id
                ]
                compared: dict[str, Any] | None = None
                compare_error: str | None = None
                if len(ordered_ids) >= 2:
                    response = await client.call_tool(
                        "compare",
                        {"session_id": session_id, "candidate_ids": ordered_ids},
                    )
                    if response.isError:
                        compare_error = str(response.content)
                    else:
                        compared = _payload(response)
                state = _payload(
                    await client.call_tool(
                        "get_session", {"session_id": session_id, "limit": 100}
                    )
                )
                expected = {str(row["experiment_id"]) for row in run["experiments"]}
                if isinstance(run["holdout_validation"].get("experiment_id"), str):
                    expected.add(str(run["holdout_validation"]["experiment_id"]))
                actual = {str(row["id"]) for row in state.get("experiments", [])}
                if expected != actual:
                    raise RuntimeError(
                        f"fresh persisted readback mismatch: {session_id}"
                    )
                readbacks.append(
                    {
                        "session_id": session_id,
                        "candidate_ids_compared": ordered_ids,
                        "comparison": compared,
                        "comparison_error": compare_error,
                        "persisted_experiment_ids_verified": True,
                        "experiment_ids": sorted(actual),
                    }
                )
    result = {
        "study": str(args.study),
        "readback_count": len(readbacks),
        "all_experiment_ids_verified": all(
            row["persisted_experiment_ids_verified"] for row in readbacks
        ),
        "comparison_count": sum(row["comparison"] is not None for row in readbacks),
        "comparison_unavailable_count": sum(
            row["comparison"] is None for row in readbacks
        ),
        "sessions": readbacks,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    main()
