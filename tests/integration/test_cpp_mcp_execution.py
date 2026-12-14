"""Exercise approved C++ execution and provenance through the real MCP server."""

from __future__ import annotations

import asyncio
import hashlib
import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from marginal.study import m13_cpp_sorting


def _payload(result: Any) -> dict[str, Any]:
    if result.isError:
        raise AssertionError(result.content)
    if result.structuredContent is not None:
        return cast(dict[str, Any], result.structuredContent)
    raise AssertionError(result.content)


@pytest.mark.skipif(sys.platform != "linux", reason="C++ native adapter is Linux-only")
def test_cpp_candidate_runs_through_real_mcp_and_retains_provenance(
    tmp_path: Path, coverage_subprocess_environment: dict[str, str] | None
) -> None:
    compiler = shutil.which("g++")
    if compiler is None:
        pytest.skip("Linux C++ MCP integration requires g++")
    compiler_path = Path(compiler).resolve(strict=True)
    compiler_hash = hashlib.sha256(compiler_path.read_bytes()).hexdigest()
    version = subprocess.run(
        [str(compiler_path), "--version"], capture_output=True, check=True, timeout=5
    )
    compiler_version = (version.stdout + version.stderr).decode().splitlines()[0]
    target = subprocess.run(
        [str(compiler_path), "-dumpmachine"], capture_output=True, check=True, timeout=5
    )
    target_triple = target.stdout.decode().strip()
    root = Path(__file__).resolve().parents[2]
    workspace = tmp_path / "cpp-mcp-fixture"
    workspace.mkdir()
    cpp_source = workspace / "abi.cpp"
    cpp_source.write_text(
        "#include <cstddef>\n"
        "#include <cstring>\n"
        'extern "C" int marginal_setup(const char*, std::size_t) { return 0; }\n'
        'extern "C" int marginal_run(const char* in, std::size_t n, char* out, '
        "std::size_t cap, std::size_t* used) {\n"
        "  if (!in || !out || !used || n > cap) return 1;\n"
        "  std::memcpy(out, in, n); *used = n; return 0;\n}\n"
        'extern "C" int marginal_teardown() { return 0; }\n',
        encoding="utf-8",
    )
    broken_source = workspace / "broken.cpp"
    broken_source.write_text("not valid C++ source", encoding="utf-8")
    python_source = workspace / "baseline.py"
    python_source.write_text(
        "def setup(configuration):\n    return None\n\n"
        "def execute(state, value):\n    return value\n\n"
        "def teardown(state):\n    return None\n",
        encoding="utf-8",
    )
    artifacts = {
        "python-abi-echo": python_source,
        "cpp-abi-fixture": cpp_source,
        "cpp-build-failure": broken_source,
    }
    candidates = {
        name: [
            {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        ]
        for name, path in artifacts.items()
    }
    cpp_build = {
        "language": "cpp",
        "compiler": "g++",
        "compiler_path": str(compiler_path),
        "compiler_version": compiler_version,
        "compiler_sha256": compiler_hash,
        "target_triple": target_triple,
        "target_architecture": platform.machine(),
        "operating_system": "linux",
        "flags": ["-std=c++20", "-O2", "-Wall", "-Wextra"],
    }
    manifest = {
        "protocol_version": 1,
        "workload_id": "m13-cpp-mcp-integration-fixture",
        "candidates": candidates,
        "entrypoints": {"python-abi-echo": "baseline.py"},
        "execution": {
            "cpp-abi-fixture": {**cpp_build, "source": "abi.cpp"},
            "cpp-build-failure": {**cpp_build, "source": "broken.cpp"},
        },
        "data": [],
        "configurations": {},
        "splits": {"optimization": "optimization.json", "holdout": "holdout.json"},
        "warmups": 0,
        "repetitions": 1,
        "max_repetitions": 1,
        "seed": 19,
        "allowed_seeds": [19],
        "evaluator": {"type": "exact"},
        "metrics": {"function_latency_ms": "ms", "process_latency_ms": "ms"},
        "resource_limits": {"max_runtime_seconds": 120.0},
    }
    rows = [{"id": "abi-echo", "input": [3, -2, 8, 1], "expected": [3, -2, 8, 1]}]
    for split in ("optimization", "holdout"):
        data = workspace / f"{split}.json"
        data.write_text(json.dumps(rows), encoding="utf-8")
        manifest["data"].append(
            {"path": data.name, "sha256": hashlib.sha256(data.read_bytes()).hexdigest()}
        )
    manifest_path = workspace / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    manifest_hash = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    config = tmp_path / "host.toml"
    config.write_text(
        "\n".join(
            (
                f"workspace_roots = [{json.dumps(str(workspace))}]",
                f"database_path = {json.dumps(str(tmp_path / 'cpp-mcp.duckdb'))}",
                "",
                "[[approved_manifests]]",
                'id = "m13-cpp-mcp-integration-fixture"',
                f"path = {json.dumps(str(manifest_path))}",
                f'sha256 = "{manifest_hash}"',
                "",
            )
        ),
        encoding="utf-8",
    )

    async def exercise() -> None:
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "marginal", "serve", "--config", str(config)],
            cwd=root,
            env=coverage_subprocess_environment,
        )
        async with (
            stdio_client(parameters) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as client,
        ):
            await client.initialize()
            described = _payload(
                await client.call_tool(
                    "describe_workload",
                    {"workload_ref": "m13-cpp-mcp-integration-fixture"},
                )
            )
            workload = described["workload"]
            assert workload["objectives_declared"] is False
            assert workload["objectives"] is None
            catalog = _payload(
                await client.call_tool(
                    "list_candidates",
                    {
                        "workload_ref": "m13-cpp-mcp-integration-fixture",
                        "limit": 50,
                    },
                )
            )
            discovered_candidates = {
                item["implementation_ref"]: item for item in catalog["items"]
            }
            assert set(discovered_candidates) == set(candidates)
            assert all(
                item["approval_status"] == "approved"
                and len(item["artifact_fingerprint"]) == 64
                for item in discovered_candidates.values()
            )
            assert "cpp-native" in workload["execution_adapters"]
            assert (
                "cpp",
                "g++",
                "fingerprint_matches",
                compiler_version,
            ) in [tuple(item) for item in workload["toolchains"]]
            objective_policy = [
                {
                    "metric": "function_latency_ms",
                    "direction": "minimize",
                    "unit": "ms",
                }
            ]
            assert m13_cpp_sorting._verify_objective_policy(
                workload, expected=objective_policy
            ) == {"declared": False, "objectives": None}
            session = _payload(
                await client.call_tool(
                    "create_session",
                    {
                        "name": "C++ actual MCP integration",
                        "workload_id": "m13-cpp-mcp-integration-fixture",
                        "objectives": objective_policy,
                        "budget": {"max_trials": 3, "max_runtime_seconds": 300.0},
                    },
                )
            )
            assert session["workload_id"] == "m13-cpp-mcp-integration-fixture"
            session_id = session["session_id"]
            session_readback = _payload(
                await client.call_tool("get_session", {"session_id": session_id})
            )
            assert m13_cpp_sorting._verify_session_objectives(
                session_readback,
                session_id,
                objective_policy,
            )["verified"]
            candidate_ids = {}
            for name in candidates:
                registered = _payload(
                    await client.call_tool(
                        "register_candidate",
                        {
                            "session_id": session_id,
                            "implementation_ref": name,
                            "baseline": name == "python-abi-echo",
                        },
                    )
                )
                candidate_ids[name] = registered["candidate_id"]
            outcomes = {}
            for name in candidates:
                outcomes[name] = _payload(
                    await client.call_tool(
                        "benchmark",
                        {
                            "session_id": session_id,
                            "candidate_id": candidate_ids[name],
                            "request_id": f"cpp-fixture-{name}",
                            "seed": 19,
                        },
                    )
                )
            assert outcomes["python-abi-echo"]["correctness"] == "passed"
            assert outcomes["cpp-abi-fixture"]["correctness"] == "passed"
            assert outcomes["cpp-build-failure"]["error_code"] == "BUILD_FAILED"
            persisted = _payload(
                await client.call_tool("get_session", {"session_id": session_id})
            )
            successful = next(
                item
                for item in persisted["experiments"]
                if item["candidate_id"] == candidate_ids["cpp-abi-fixture"]
            )
            provenance = successful["attempt_metadata"]["build_provenance"]
            assert provenance["compiler_path"] == str(compiler_path)
            assert provenance["compiler_version"] == compiler_version
            assert provenance["compiler_sha256"] == compiler_hash
            assert provenance["target_triple"] == target_triple
            assert provenance["artifact_sha256"]
            assert provenance["build_seconds"] >= 0
            assert (
                successful["attempt_metadata"]["charged_seconds"]
                >= provenance["build_seconds"]
            )

    asyncio.run(exercise())
