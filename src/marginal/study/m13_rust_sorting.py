"""Run the separately approved M13 Rust sorting comparison through MCP."""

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

import duckdb
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from marginal.config import load_config

WORKLOAD_ID = "m13-int64-sorting-rust-v1"
CANDIDATES = {
    "python-sort": "python",
    "numpy-sort": "python",
    "c-qsort": "c",
    "rust-sort-stable": "rust",
    "rust-sort-unstable": "rust",
    "incorrect-reverse": "python",
}
VALID_CANDIDATES = tuple(name for name in CANDIDATES if name != "incorrect-reverse")
CANDIDATE_CONFIGURATIONS = {
    **{name: {} for name in CANDIDATES if not name.startswith("rust-sort-")},
    "rust-sort-stable": {"stable": True},
    "rust-sort-unstable": {"stable": False},
}
OBJECTIVES = [
    {"metric": "function_latency_ms", "direction": "minimize", "unit": "ms"},
    {"metric": "process_latency_ms", "direction": "minimize", "unit": "ms"},
    {"metric": "cpu_seconds", "direction": "minimize", "unit": "s"},
    {"metric": "peak_rss_bytes", "direction": "minimize", "unit": "bytes"},
]
SEEDS = (20261213, 20261214)


def _exception_details(operation: str, error: BaseException) -> dict[str, str]:
    return {
        "operation": operation,
        "exception_type": type(error).__name__,
        "message": str(error),
        "traceback": "".join(
            traceback.format_exception(type(error), error, error.__traceback__)
        ),
    }


def _tool_value(result: Any, operation: str, arguments: dict[str, Any]) -> Any:
    if result.isError:
        raise RuntimeError(
            json.dumps(
                {
                    "operation": operation,
                    "arguments": arguments,
                    "structured_content": result.structuredContent,
                    "content": result.content,
                },
                sort_keys=True,
                default=str,
            )
        )
    if result.structuredContent is not None:
        return result.structuredContent
    for item in result.content:
        if item.type == "text":
            return json.loads(item.text)
    raise RuntimeError(f"MCP {operation} returned no structured content")


def _checkpoint(path: Path, evidence: dict[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _export_raw_session(config_path: Path, session_id: str, destination: Path) -> None:
    """Export raw persisted rows through a read-only DuckDB connection."""
    database_path = load_config(config_path).database_path
    session_uuid = session_id
    export: dict[str, Any] = {}
    with duckdb.connect(str(database_path), read_only=True) as connection:
        session_rows = connection.execute(
            "SELECT payload FROM sessions WHERE session_id = ?", [session_uuid]
        ).fetchall()
        if not session_rows:
            raise RuntimeError("Session was not found in the configured database")
        session = json.loads(session_rows[0][0])
        workload_id = session["workload_id"]
        export["sessions"] = [session]
        export["workloads"] = [
            json.loads(row[0])
            for row in connection.execute(
                "SELECT payload FROM workloads WHERE workload_id = ?", [workload_id]
            ).fetchall()
        ]
        for table, key in (("candidates", "session_id"), ("experiments", "session_id")):
            export[table] = [
                json.loads(row[0])
                for row in connection.execute(
                    f"SELECT payload FROM {table} WHERE {key} = ? ORDER BY 1",
                    [session_uuid],
                ).fetchall()
            ]
        export["measurements"] = []
        for experiment_id, metric, sample_index, payload in connection.execute(
            "SELECT m.experiment_id, m.metric, m.sample_index, m.payload "
            "FROM measurements m JOIN experiments e USING (experiment_id) "
            "WHERE e.session_id = ? ORDER BY m.experiment_id, m.metric, m.sample_index",
            [session_uuid],
        ).fetchall():
            item = json.loads(payload)
            item.update(
                experiment_id=str(experiment_id),
                metric=metric,
                sample_index=sample_index,
            )
            export["measurements"].append(item)
        for table in ("aggregates", "results"):
            export[table] = [
                json.loads(row[0])
                for row in connection.execute(
                    f"SELECT t.payload FROM {table} t JOIN experiments e USING (experiment_id) "
                    "WHERE e.session_id = ? ORDER BY 1",
                    [session_uuid],
                ).fetchall()
            ]
        export["recommendations"] = [
            json.loads(row[0])
            for row in connection.execute(
                "SELECT payload FROM recommendations WHERE session_id = ?",
                [session_uuid],
            ).fetchall()
        ]
    destination.write_text(
        json.dumps(export, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def _candidate_map(items: list[dict[str, Any]]) -> dict[str, str]:
    found: dict[str, str] = {}
    for item in items:
        implementation_ref = item.get("implementation_ref")
        languages = item.get("languages")
        if (
            not isinstance(implementation_ref, str)
            or not isinstance(languages, list)
            or len(languages) != 1
            or implementation_ref in found
        ):
            raise ValueError("MCP candidate discovery returned an invalid record")
        found[implementation_ref] = languages[0]
    return found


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
        "manifest_sha256": args.manifest_sha256,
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
                _checkpoint(output, evidence)
                print(f"[{len(evidence['calls'])}] {name} complete", flush=True)
                return response

            description = await call("describe_workload", {"workload_ref": WORKLOAD_ID})
            workload = description.get("workload", {})
            if workload.get("manifest_hash") != args.manifest_sha256:
                raise RuntimeError("Prepared Rust workload fingerprint changed")
            if workload.get("approval_status") != "approved":
                raise RuntimeError("Rust workload is not host-approved")
            listing = await call(
                "list_candidates", {"workload_ref": WORKLOAD_ID, "limit": 50}
            )
            candidates = _candidate_map(listing.get("items", []))
            if candidates != CANDIDATES:
                raise RuntimeError(
                    f"Approved candidate discovery changed: {candidates!r}"
                )
            adapters = workload.get("execution_adapters", [])
            toolchains = workload.get("toolchains", [])
            rust_toolchain = [
                item
                for item in toolchains
                if len(item) >= 4
                and item[0] == "rust"
                and item[1] == "rustc"
                and item[2] == "fingerprint_matches"
                and item[3] == args.rustc_version
            ]
            c_toolchain = [
                item
                for item in toolchains
                if len(item) >= 3
                and item[0] == "c"
                and item[2] == "fingerprint_matches"
            ]
            if "rust-native" not in adapters or not rust_toolchain:
                raise RuntimeError(
                    "Actual MCP discovery did not verify the pinned Rust compiler"
                )
            if "c-native" not in adapters or not c_toolchain:
                raise RuntimeError(
                    "Actual MCP discovery did not verify the comparison C compiler"
                )
            evidence["preflight"] = {
                "manifest_sha256": workload["manifest_hash"],
                "execution_adapters": adapters,
                "toolchains": toolchains,
                "candidates": candidates,
            }
            if not args.execute:
                evidence["workflow_complete"] = True
                _checkpoint(output, evidence)
                return evidence

            session = await call(
                "create_session",
                {
                    "name": "M13 approved Rust sorting comparison",
                    "workload_id": WORKLOAD_ID,
                    "objectives": OBJECTIVES,
                    "constraints": [],
                    "budget": {"max_trials": 20, "max_runtime_seconds": 2400.0},
                },
            )
            session_id = session["session_id"]
            evidence["session_id"] = session_id
            candidate_ids: dict[str, str] = {}
            for implementation_ref in CANDIDATES:
                registered = await call(
                    "register_candidate",
                    {
                        "session_id": session_id,
                        "implementation_ref": implementation_ref,
                        "configuration": CANDIDATE_CONFIGURATIONS[implementation_ref],
                        "baseline": implementation_ref == "python-sort",
                    },
                )
                candidate_ids[implementation_ref] = registered["candidate_id"]
            evidence["candidate_ids"] = candidate_ids

            # Reverse the second block to expose coarse candidate-order effects.
            first_order = tuple(CANDIDATES)
            second_order = tuple(reversed(first_order))
            optimization_results: dict[str, list[dict[str, Any]]] = {
                name: [] for name in CANDIDATES
            }
            for block, (seed, order) in enumerate(
                zip(SEEDS, (first_order, second_order), strict=True), start=1
            ):
                for implementation_ref in order:
                    response = await call(
                        "benchmark",
                        {
                            "session_id": session_id,
                            "candidate_id": candidate_ids[implementation_ref],
                            "request_id": f"m13-rust-b{block}-{implementation_ref}-{uuid4().hex[:8]}",
                            "seed": seed,
                            "repetitions": 30,
                        },
                    )
                    optimization_results[implementation_ref].append(response)
            evidence["optimization_results"] = optimization_results
            await call(
                "compare",
                {
                    "session_id": session_id,
                    "candidate_ids": list(candidate_ids.values()),
                },
            )
            recommendation = await call("optimize", {"session_id": session_id})
            evidence["recommendation"] = recommendation

            holdout_results: dict[str, dict[str, Any]] = {}
            for implementation_ref in VALID_CANDIDATES:
                records = optimization_results[implementation_ref]
                if not records or not all(
                    item.get("status") == "completed"
                    and item.get("correctness") == "passed"
                    for item in records
                ):
                    evidence.setdefault("holdout_skipped", []).append(
                        {
                            "implementation_ref": implementation_ref,
                            "reason": "optimization correctness or completion gate failed",
                        }
                    )
                    continue
                holdout_results[implementation_ref] = await call(
                    "validate",
                    {
                        "session_id": session_id,
                        "candidate_id": candidate_ids[implementation_ref],
                        "request_id": f"m13-rust-holdout-{implementation_ref}-{uuid4().hex[:8]}",
                    },
                )
            evidence["holdout_results"] = holdout_results
            recommendation = await call("optimize", {"session_id": session_id})
            evidence["final_recommendation"] = recommendation
            readback = await call(
                "get_session", {"session_id": session_id, "limit": 100}
            )
            expected_ids = {
                item["response"]["experiment_id"]
                for item in evidence["calls"]
                if item["tool"] in {"benchmark", "validate"}
                and isinstance(item.get("response"), dict)
                and isinstance(item["response"].get("experiment_id"), str)
            }
            readback_ids = {item["id"] for item in readback.get("experiments", [])}
            if expected_ids != readback_ids:
                raise RuntimeError(
                    "Same-server session experiment IDs did not match responses"
                )
            evidence["same_server_readback_experiment_ids_match"] = True
        if args.execute:
            session_id = evidence["session_id"]
            current_operation = "export raw database"
            raw_path = output.with_name("raw-database.json")
            _export_raw_session(config, session_id, raw_path)
            evidence["raw_database_export"] = str(raw_path)
            _checkpoint(output, evidence)

            # Start a second stdio server process to verify persistence independently.
            current_operation = "fresh-server persistence readback"
            async with (
                stdio_client(parameters) as (read_stream, write_stream),
                ClientSession(read_stream, write_stream) as fresh_client,
            ):
                await fresh_client.initialize()
                result = await fresh_client.call_tool(
                    "get_session", {"session_id": session_id, "limit": 100}
                )
                fresh_readback = _tool_value(
                    result,
                    "get_session",
                    {"session_id": session_id, "limit": 100},
                )
                evidence["calls"].append(
                    {
                        "tool": "get_session",
                        "arguments": {"session_id": session_id, "limit": 100},
                        "response": fresh_readback,
                        "fresh_server_process": True,
                    }
                )
                ids = {
                    item["response"]["experiment_id"]
                    for item in evidence["calls"]
                    if item["tool"] in {"benchmark", "validate"}
                    and isinstance(item.get("response"), dict)
                    and isinstance(item["response"].get("experiment_id"), str)
                }
                persisted_ids = {
                    item["id"] for item in fresh_readback.get("experiments", [])
                }
                if ids != persisted_ids:
                    raise RuntimeError(
                        "Fresh-server experiment IDs did not match persisted MCP readback"
                    )
                evidence["fresh_server_readback_ids_match"] = True
                evidence["fresh_server_recommendation"] = fresh_readback.get(
                    "recommendation"
                )
            evidence["workflow_complete"] = True
    except Exception as error:
        evidence.setdefault("errors", []).append(
            _exception_details(current_operation, error)
        )
        _checkpoint(output, evidence)
        raise
    _checkpoint(output, evidence)
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=str(Path(__file__).resolve().parents[3]))
    parser.add_argument(
        "--config", default=str(Path.home() / ".config" / "marginal" / "config.toml")
    )
    parser.add_argument("--output", required=True)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument(
        "--rustc-version", default="rustc 1.100.1 (20ddd0171 2026-11-25)"
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Run after the MCP server confirms the exact host-approved fingerprint",
    )
    args = parser.parse_args()
    try:
        evidence = asyncio.run(_run(args))
    except KeyboardInterrupt:
        return 130
    except Exception as error:  # noqa: BLE001 - preserve unexpected MCP failures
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
