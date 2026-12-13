"""Standalone actual-MCP runner for the host-approved M13 C sorting study."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

WORKLOAD_ID = "m13-int64-sorting-v1"
MANIFEST_SHA256 = "f7272a3f34d0c12fba59815e314bcf7c650da7a9ebc39c43d7a44bcdab0eb39d"
EXPECTED_CANDIDATES = {
    "python-sort": "python",
    "numpy-sort": "python",
    "c-qsort": "c",
    "incorrect-reverse": "python",
}
OBJECTIVES = [
    {"metric": "function_latency_ms", "direction": "minimize", "unit": "ms"},
    {"metric": "process_latency_ms", "direction": "minimize", "unit": "ms"},
    {"metric": "cpu_seconds", "direction": "minimize", "unit": "s"},
    {"metric": "peak_rss_bytes", "direction": "minimize", "unit": "bytes"},
]


def _candidate_map(candidates: list[dict[str, Any]]) -> dict[str, str]:
    """Map MCP discovery records by their public implementation_ref field."""
    found: dict[str, str] = {}
    for candidate in candidates:
        implementation_ref = candidate.get("implementation_ref")
        languages = candidate.get("languages")
        if (
            not isinstance(implementation_ref, str)
            or not isinstance(languages, list)
            or len(languages) != 1
            or not isinstance(languages[0], str)
            or implementation_ref in found
        ):
            raise ValueError("MCP candidate discovery returned an invalid record")
        found[implementation_ref] = languages[0]
    return found


def _exception_details(operation: str, error: BaseException) -> dict[str, str]:
    """Keep exception class, text and stack for actionable failed runs."""
    return {
        "operation": operation,
        "exception_type": type(error).__name__,
        "message": str(error),
        "traceback": "".join(
            traceback.format_exception(type(error), error, error.__traceback__)
        ),
    }


def _jsonable(value: Any) -> Any:
    try:
        json.dumps(value)
    except (TypeError, ValueError):
        return repr(value)
    return value


def _tool_value(result: Any, operation: str, arguments: dict[str, Any]) -> Any:
    if result.isError:
        details = {
            "operation": operation,
            "arguments": arguments,
            "is_error": True,
            "structured_content": _jsonable(result.structuredContent),
            "content": _jsonable(result.content),
        }
        raise RuntimeError(json.dumps(details, sort_keys=True, default=str))
    if result.structuredContent is not None:
        return result.structuredContent
    for item in result.content:
        if item.type == "text":
            return json.loads(item.text)
    raise RuntimeError(f"MCP {operation} returned no structured content")


def _candidate_id(payload: Any) -> str:
    value = payload.get("candidate_id") if isinstance(payload, dict) else None
    if not isinstance(value, str):
        raise TypeError("register_candidate did not return candidate_id")
    return value


async def _run(args: argparse.Namespace) -> dict[str, Any]:
    output = Path(args.output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    project = Path(args.project).expanduser().resolve(strict=True)
    config = Path(args.config).expanduser().resolve(strict=True)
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
    evidence: dict[str, Any] = {
        "started_at_utc": datetime.now(UTC).isoformat(),
        "workload_id": WORKLOAD_ID,
        "manifest_sha256": MANIFEST_SHA256,
        "project": str(project),
        "config": str(config),
        "mode": "execute" if args.execute else "preflight",
        "calls": [],
        "workflow_complete": False,
    }
    current_operation = "start MCP server"
    try:
        async with (
            stdio_client(parameters) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as client,
        ):
            await client.initialize()

            async def call(name: str, values: dict[str, Any]) -> Any:
                nonlocal current_operation
                current_operation = name
                try:
                    result = await client.call_tool(name, values)
                    response = _tool_value(result, name, values)
                except Exception as error:
                    details = _exception_details(name, error)
                    details["arguments"] = json.dumps(values, sort_keys=True)
                    evidence.setdefault("errors", []).append(details)
                    raise
                evidence["calls"].append(
                    {"tool": name, "arguments": values, "response": response}
                )
                return response

            description = await call("describe_workload", {"workload_ref": WORKLOAD_ID})
            workload = description.get("workload", {})
            if workload.get("manifest_hash") != MANIFEST_SHA256:
                raise RuntimeError("Approved workload manifest fingerprint changed")
            if workload.get("approval_status") != "approved":
                raise RuntimeError("M13 sorting workload is not host-approved")
            discovery = await call(
                "list_candidates", {"workload_ref": WORKLOAD_ID, "limit": 50}
            )
            discovered = _candidate_map(discovery.get("items", []))
            if discovered != EXPECTED_CANDIDATES:
                raise RuntimeError(
                    f"Approved candidate discovery changed: {discovered!r}"
                )
            adapters = workload.get("execution_adapters", [])
            toolchains = workload.get("toolchains", [])
            c_toolchain = [
                item
                for item in toolchains
                if len(item) >= 3
                and item[0] == "c"
                and item[2] == "fingerprint_matches"
            ]
            if "c-native" not in adapters or not c_toolchain:
                raise RuntimeError(
                    "Actual MCP discovery did not verify the approved C adapter and compiler"
                )
            evidence["preflight"] = {
                "manifest_sha256": workload["manifest_hash"],
                "execution_adapters": adapters,
                "toolchains": toolchains,
                "candidates": discovered,
            }
            if not args.execute:
                evidence["workflow_complete"] = True
                output.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n")
                return evidence

            session = await call(
                "create_session",
                {
                    "name": "M13 approved int64 sorting exhaustive",
                    "workload_id": WORKLOAD_ID,
                    "objectives": OBJECTIVES,
                    "constraints": [],
                    "budget": {"max_trials": 12, "max_runtime_seconds": 1200.0},
                },
            )
            session_id = session["session_id"]
            evidence["session_id"] = session_id
            candidates: dict[str, str] = {}
            for implementation_ref in EXPECTED_CANDIDATES:
                registered = await call(
                    "register_candidate",
                    {
                        "session_id": session_id,
                        "implementation_ref": implementation_ref,
                        "configuration": {},
                        "baseline": implementation_ref == "python-sort",
                    },
                )
                candidates[implementation_ref] = _candidate_id(registered)
            evidence["candidate_ids"] = candidates
            for implementation_ref in EXPECTED_CANDIDATES:
                await call(
                    "benchmark",
                    {
                        "session_id": session_id,
                        "candidate_id": candidates[implementation_ref],
                        "request_id": f"m13-benchmark-{implementation_ref}-{uuid4().hex[:8]}",
                        "seed": 20261213,
                        "repetitions": 15,
                    },
                )
            await call(
                "compare",
                {
                    "session_id": session_id,
                    "candidate_ids": list(candidates.values()),
                },
            )
            recommendation = await call("optimize", {"session_id": session_id})
            frontier = recommendation.get("frontier", [])
            frontier_ids = [item for item in frontier if item in candidates.values()]
            if not frontier_ids:
                raise RuntimeError(
                    "Optimization returned no eligible frontier candidates"
                )
            for candidate_id in frontier_ids:
                implementation_ref = next(
                    name for name, value in candidates.items() if value == candidate_id
                )
                await call(
                    "validate",
                    {
                        "session_id": session_id,
                        "candidate_id": candidate_id,
                        "request_id": f"m13-holdout-{implementation_ref}-{uuid4().hex[:8]}",
                    },
                )
            readback = await call(
                "get_session", {"session_id": session_id, "limit": 50}
            )
            expected_experiments = {
                item["response"]["experiment_id"]
                for item in evidence["calls"]
                if item["tool"] in {"benchmark", "validate"}
                and isinstance(item.get("response"), dict)
                and isinstance(item["response"].get("experiment_id"), str)
            }
            readback_experiments = {
                item["id"] for item in readback.get("experiments", [])
            }
            if expected_experiments != readback_experiments:
                raise RuntimeError(
                    "Fresh MCP readback experiment IDs differ from the run responses"
                )
            evidence["readback_id_match"] = True
            evidence["workflow_complete"] = True
    except Exception as error:
        evidence.setdefault("errors", []).append(
            _exception_details(current_operation, error)
        )
        output.write_text(
            json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n"
        )
        raise
    output.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n"
    )
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    project_default = Path(__file__).resolve().parents[3]
    parser.add_argument("--project", default=str(project_default))
    parser.add_argument(
        "--config",
        default=str(Path.home() / ".config" / "marginal" / "config.toml"),
    )
    parser.add_argument(
        "--output", required=True, help="Path for the MCP call/readback evidence JSON"
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Run the exhaustive approved candidate study after the actual MCP preflight",
    )
    args = parser.parse_args()
    try:
        evidence = asyncio.run(_run(args))
    except KeyboardInterrupt:
        return 130
    except Exception as error:  # noqa: BLE001 - retain unexpected MCP failures
        print(json.dumps(_exception_details("study runner", error), indent=2))
        return 1
    print(
        json.dumps(
            {"workflow_complete": evidence["workflow_complete"], "output": args.output},
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
