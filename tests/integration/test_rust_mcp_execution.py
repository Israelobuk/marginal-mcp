"""Exercise a temporary Rust ABI fixture through the real MCP server."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def _payload(result: Any) -> dict[str, Any]:
    if result.isError:
        raise AssertionError(result.content)
    if result.structuredContent is not None:
        return cast(dict[str, Any], result.structuredContent)
    raise AssertionError(result.content)


def _rust_fixture(mode: str) -> str:
    if mode == "echo":
        body = """
    if input_length > output_capacity { return 1; }
    unsafe {
        std::ptr::copy_nonoverlapping(input as *const u8, output as *mut u8, input_length);
        *output_length = input_length;
    }
    0
"""
    elif mode == "malformed":
        body = """
    if output_capacity == 0 { return 1; }
    unsafe { *output = b'{' as c_char; *output_length = 1; }
    0
"""
    elif mode == "panic":
        body = '    panic!("MCP Rust fixture panic")\n'
    elif mode == "timeout":
        body = "    loop { std::hint::spin_loop(); }\n"
    else:
        raise ValueError(mode)
    return f"""use std::ffi::c_char;

#[no_mangle]
pub extern "C" fn marginal_setup(_configuration: *const c_char, _length: usize) -> i32 {{
    0
}}

#[no_mangle]
pub extern "C" fn marginal_run(
    input: *const c_char,
    input_length: usize,
    output: *mut c_char,
    output_capacity: usize,
    output_length: *mut usize,
) -> i32 {{
{body}}}

#[no_mangle]
pub extern "C" fn marginal_teardown() -> i32 {{
    0
}}
"""


@pytest.mark.skipif(sys.platform != "linux", reason="Rust native adapter is Linux-only")
def test_rust_candidate_executes_through_real_mcp_and_persists_provenance(
    tmp_path: Path, coverage_subprocess_environment: dict[str, str] | None
) -> None:
    configured = os.environ.get("MARGINAL_TEST_RUSTC")
    discovered = configured or shutil.which("rustc")
    if discovered is None:
        pytest.skip("Linux Rust MCP integration requires an installed rustc")
    compiler_path = Path(discovered).resolve(strict=True)
    if compiler_path.name != "rustc":
        pytest.skip(
            "Rust MCP integration needs the actual rustc binary; a rustup proxy was found"
        )
    compiler_hash = hashlib.sha256(compiler_path.read_bytes()).hexdigest()
    version_result = subprocess.run(
        [str(compiler_path), "--version"],
        capture_output=True,
        check=True,
        timeout=5,
        shell=False,
    )
    compiler_version = (
        (version_result.stdout + version_result.stderr)
        .decode("utf-8", errors="replace")
        .splitlines()[0]
    )
    host_result = subprocess.run(
        [str(compiler_path), "-vV"],
        capture_output=True,
        check=True,
        timeout=5,
        shell=False,
    )
    target_triple = next(
        line.removeprefix("host: ")
        for line in (host_result.stdout + host_result.stderr)
        .decode("utf-8", errors="replace")
        .splitlines()
        if line.startswith("host: ")
    )
    source_root = Path(__file__).resolve().parents[2]
    workspace = tmp_path / "rust-mcp-fixture"
    workspace.mkdir()
    source_paths: dict[str, Path] = {}
    for name, mode in (
        ("candidate.rs", "echo"),
        ("malformed.rs", "malformed"),
        ("panic.rs", "panic"),
    ):
        path = workspace / name
        path.write_text(_rust_fixture(mode), encoding="utf-8")
        source_paths[name] = path
    build_failure = workspace / "build-failure.rs"
    build_failure.write_text("this is not valid Rust source\n", encoding="utf-8")
    source_paths["build-failure.rs"] = build_failure
    python_source = workspace / "baseline.py"
    python_source.write_text(
        "def setup(configuration):\n"
        "    return None\n\n"
        "def execute(state, value):\n"
        "    return value\n\n"
        "def teardown(state):\n"
        "    return None\n",
        encoding="utf-8",
    )
    rust_names = {
        "rust-echo": "candidate.rs",
        "rust-malformed": "malformed.rs",
        "rust-panic": "panic.rs",
        "rust-build-failure": "build-failure.rs",
    }
    candidates = {
        "python": [
            {
                "path": python_source.name,
                "sha256": hashlib.sha256(python_source.read_bytes()).hexdigest(),
            }
        ],
        **{
            name: [
                {
                    "path": source_name,
                    "sha256": hashlib.sha256(
                        source_paths[source_name].read_bytes()
                    ).hexdigest(),
                }
            ]
            for name, source_name in rust_names.items()
        },
    }
    rust_execution = {
        "language": "rust",
        "compiler": "rustc",
        "compiler_path": str(compiler_path),
        "compiler_version": compiler_version,
        "compiler_sha256": compiler_hash,
        "target_triple": target_triple,
        "target_architecture": platform.machine(),
        "operating_system": "linux",
        "flags": ["--edition=2021", "-Copt-level=2", "-Cpanic=abort"],
    }
    manifest: dict[str, Any] = {
        "protocol_version": 1,
        "workload_id": "m13-rust-mcp-integration-fixture",
        "candidates": candidates,
        "entrypoints": {"python": "baseline.py"},
        "execution": {
            name: {**rust_execution, "source": source_name}
            for name, source_name in rust_names.items()
        },
        "data": [],
        "configurations": {},
        "splits": {"optimization": "optimization.json", "holdout": "holdout.json"},
        "warmups": 0,
        "repetitions": 1,
        "max_repetitions": 4,
        "seed": 19,
        "allowed_seeds": [19],
        "evaluator": {"type": "exact"},
        "metrics": {"function_latency_ms": "ms", "process_latency_ms": "ms"},
        "resource_limits": {"max_runtime_seconds": 120.0},
    }
    rows = [{"id": "echo-case", "input": [17], "expected": [17]}]
    for split in ("optimization", "holdout"):
        data_path = workspace / f"{split}.json"
        data_path.write_text(json.dumps(rows), encoding="utf-8")
        manifest["data"].append(
            {
                "path": data_path.name,
                "sha256": hashlib.sha256(data_path.read_bytes()).hexdigest(),
            }
        )
    manifest_path = workspace / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    manifest_hash = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    config = tmp_path / "host.toml"
    config.write_text(
        "\n".join(
            (
                f"workspace_roots = [{json.dumps(str(workspace))}]",
                f"database_path = {json.dumps(str(tmp_path / 'rust-mcp.duckdb'))}",
                "",
                "[[approved_manifests]]",
                'id = "m13-rust-mcp-integration-fixture"',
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
            cwd=source_root,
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
                    {"workload_ref": "m13-rust-mcp-integration-fixture"},
                )
            )
            workload = described["workload"]
            assert "rust-native" in workload["execution_adapters"]
            assert (
                "rust",
                "rustc",
                "fingerprint_matches",
                compiler_version,
            ) in [tuple(item) for item in workload["toolchains"]]
            session = _payload(
                await client.call_tool(
                    "create_session",
                    {
                        "name": "M13 Rust real MCP fixture",
                        "workload_id": "m13-rust-mcp-integration-fixture",
                        "objectives": [
                            {
                                "metric": "function_latency_ms",
                                "direction": "minimize",
                                "unit": "ms",
                            }
                        ],
                        "budget": {"max_trials": 5, "max_runtime_seconds": 300.0},
                    },
                )
            )
            session_id = session["session_id"]
            candidate_ids: dict[str, str] = {}
            for implementation_ref in candidates:
                registered = _payload(
                    await client.call_tool(
                        "register_candidate",
                        {
                            "session_id": session_id,
                            "implementation_ref": implementation_ref,
                            "baseline": implementation_ref == "python",
                        },
                    )
                )
                candidate_ids[implementation_ref] = registered["candidate_id"]
            outcomes: dict[str, dict[str, Any]] = {}
            for implementation_ref in candidates:
                outcomes[implementation_ref] = _payload(
                    await client.call_tool(
                        "benchmark",
                        {
                            "session_id": session_id,
                            "candidate_id": candidate_ids[implementation_ref],
                            "request_id": f"rust-fixture-{implementation_ref}",
                            "seed": 19,
                        },
                    )
                )
            assert outcomes["python"]["correctness"] == "passed"
            assert outcomes["rust-echo"]["status"] == "completed"
            assert outcomes["rust-echo"]["correctness"] == "passed"
            assert outcomes["rust-malformed"]["status"] == "failed"
            assert outcomes["rust-malformed"]["error_code"] == "EXECUTION_FAILED"
            assert outcomes["rust-panic"]["status"] == "failed"
            assert outcomes["rust-panic"]["error_code"] == "EXECUTION_FAILED"
            assert outcomes["rust-build-failure"]["status"] == "failed"
            assert outcomes["rust-build-failure"]["error_code"] == "BUILD_FAILED"
            persisted = _payload(
                await client.call_tool("get_session", {"session_id": session_id})
            )
            successful = next(
                experiment
                for experiment in persisted["experiments"]
                if experiment["candidate_id"] == candidate_ids["rust-echo"]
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


@pytest.mark.skipif(sys.platform != "linux", reason="Rust native adapter is Linux-only")
def test_rust_native_invocation_timeout_is_persisted_and_worker_stops(
    tmp_path: Path, coverage_subprocess_environment: dict[str, str] | None
) -> None:
    configured = os.environ.get("MARGINAL_TEST_RUSTC")
    discovered = configured or shutil.which("rustc")
    if discovered is None:
        pytest.skip("Linux Rust MCP integration requires an installed rustc")
    compiler_path = Path(discovered).resolve(strict=True)
    if compiler_path.name != "rustc":
        pytest.skip("Rust MCP timeout integration requires the actual rustc binary")
    compiler_hash = hashlib.sha256(compiler_path.read_bytes()).hexdigest()
    version_result = subprocess.run(
        [str(compiler_path), "--version"],
        capture_output=True,
        check=True,
        timeout=5,
        shell=False,
    )
    compiler_version = (
        (version_result.stdout + version_result.stderr)
        .decode("utf-8", errors="replace")
        .splitlines()[0]
    )
    host_result = subprocess.run(
        [str(compiler_path), "-vV"],
        capture_output=True,
        check=True,
        timeout=5,
        shell=False,
    )
    target_triple = next(
        line.removeprefix("host: ")
        for line in (host_result.stdout + host_result.stderr)
        .decode("utf-8", errors="replace")
        .splitlines()
        if line.startswith("host: ")
    )
    source_root = Path(__file__).resolve().parents[2]
    workspace = tmp_path / "rust-mcp-timeout-fixture"
    workspace.mkdir()
    rust_path = workspace / "timeout.rs"
    rust_path.write_text(_rust_fixture("timeout"), encoding="utf-8")
    rust_hash = hashlib.sha256(rust_path.read_bytes()).hexdigest()
    rows = [{"id": "timeout-case", "input": [1], "expected": [1]}]
    data_files: list[dict[str, str]] = []
    for split in ("optimization", "holdout"):
        data_path = workspace / f"{split}.json"
        data_path.write_text(json.dumps(rows), encoding="utf-8")
        data_files.append(
            {
                "path": data_path.name,
                "sha256": hashlib.sha256(data_path.read_bytes()).hexdigest(),
            }
        )
    manifest = {
        "protocol_version": 1,
        "workload_id": "m13-rust-mcp-timeout-fixture",
        "candidates": {"rust-timeout": [{"path": rust_path.name, "sha256": rust_hash}]},
        "entrypoints": {},
        "execution": {
            "rust-timeout": {
                "language": "rust",
                "source": rust_path.name,
                "compiler": "rustc",
                "compiler_path": str(compiler_path),
                "compiler_version": compiler_version,
                "compiler_sha256": compiler_hash,
                "target_triple": target_triple,
                "target_architecture": platform.machine(),
                "operating_system": "linux",
                "flags": ["--edition=2021", "-Copt-level=2", "-Cpanic=abort"],
            }
        },
        "data": data_files,
        "configurations": {},
        "splits": {"optimization": "optimization.json", "holdout": "holdout.json"},
        "warmups": 0,
        "repetitions": 1,
        "max_repetitions": 1,
        "seed": 23,
        "allowed_seeds": [23],
        "evaluator": {"type": "exact"},
        "metrics": {"function_latency_ms": "ms"},
        "resource_limits": {"max_runtime_seconds": 5.0},
    }
    manifest_path = workspace / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    config = tmp_path / "rust-timeout-host.toml"
    config.write_text(
        "\n".join(
            (
                f"workspace_roots = [{json.dumps(str(workspace))}]",
                f"database_path = {json.dumps(str(tmp_path / 'rust-timeout.duckdb'))}",
                "",
                "[[approved_manifests]]",
                'id = "m13-rust-mcp-timeout-fixture"',
                f"path = {json.dumps(str(manifest_path))}",
                f'sha256 = "{hashlib.sha256(manifest_path.read_bytes()).hexdigest()}"',
                "",
            )
        ),
        encoding="utf-8",
    )

    async def exercise() -> None:
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "marginal", "serve", "--config", str(config)],
            cwd=source_root,
            env=coverage_subprocess_environment,
        )
        async with (
            stdio_client(parameters) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as client,
        ):
            await client.initialize()
            session = _payload(
                await client.call_tool(
                    "create_session",
                    {
                        "name": "M13 Rust timeout fixture",
                        "workload_id": "m13-rust-mcp-timeout-fixture",
                        "objectives": [
                            {
                                "metric": "function_latency_ms",
                                "direction": "minimize",
                                "unit": "ms",
                            }
                        ],
                        "budget": {"max_trials": 1, "max_runtime_seconds": 10.0},
                    },
                )
            )
            registered = _payload(
                await client.call_tool(
                    "register_candidate",
                    {
                        "session_id": session["session_id"],
                        "implementation_ref": "rust-timeout",
                        "baseline": True,
                    },
                )
            )
            started = asyncio.get_running_loop().time()
            timeout = _payload(
                await client.call_tool(
                    "benchmark",
                    {
                        "session_id": session["session_id"],
                        "candidate_id": registered["candidate_id"],
                        "request_id": "rust-mcp-timeout",
                        "seed": 23,
                        "repetitions": 1,
                    },
                )
            )
            assert timeout["status"] == "timeout"
            assert timeout["error_code"] == "TIMEOUT"
            assert asyncio.get_running_loop().time() - started < 8.0
            persisted = _payload(
                await client.call_tool(
                    "get_session", {"session_id": session["session_id"]}
                )
            )
            assert persisted["experiments"][0]["status"] == "timeout"

    asyncio.run(exercise())
