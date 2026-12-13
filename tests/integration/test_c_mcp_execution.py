"""Run an approved C candidate through the real MCP and optimizer lifecycle."""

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

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def _payload(result: Any) -> dict[str, Any]:
    if result.isError:
        raise AssertionError(result.content)
    if result.structuredContent is not None:
        return cast(dict[str, Any], result.structuredContent)
    raise AssertionError(result.content)


def test_c_candidate_executes_through_mcp_and_retains_build_provenance(
    tmp_path: Path, coverage_subprocess_environment: dict[str, str] | None
) -> None:
    compiler = shutil.which("cc")
    if compiler is not None and sys.platform == "linux":
        compiler_executable = Path(compiler).resolve()
        version_result = subprocess.run(
            [str(compiler_executable), "--version"],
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
        compiler_hash = hashlib.sha256(compiler_executable.read_bytes()).hexdigest()
    else:
        compiler_version = "unavailable-on-this-platform"
        compiler_hash = "0" * 64

    async def exercise() -> None:
        root = Path(__file__).resolve().parents[2]
        workspace = tmp_path / "approved-c-workload"
        workspace.mkdir()
        c_source = workspace / "candidate.c"
        c_source.write_text(
            """#include <errno.h>
#include <inttypes.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>

int marginal_setup(const char *json, size_t length) {
    (void)json;
    (void)length;
    return 0;
}

int marginal_run(const char *json, size_t length, char *output,
                 size_t capacity, size_t *output_length) {
    if (length == 0 || length >= 64 || output == NULL || output_length == NULL) {
        return 1;
    }
    char input[64];
    for (size_t i = 0; i < length; ++i) input[i] = json[i];
    input[length] = '\\0';
    errno = 0;
    char *end = NULL;
    intmax_t value = strtoimax(input, &end, 10);
    if (errno != 0 || end != input + length) return 2;
    int written = snprintf(output, capacity, "%" PRIdMAX, value);
    if (written < 0 || (size_t)written >= capacity) return 3;
    *output_length = (size_t)written;
    return 0;
}

int marginal_teardown(void) { return 0; }
""",
            encoding="utf-8",
        )
        crash_source = workspace / "candidate-crash.c"
        crash_source.write_text(
            """#include <signal.h>
#include <stddef.h>

int marginal_setup(const char *json, size_t length) {
    (void)json;
    (void)length;
    return 0;
}

int marginal_run(const char *json, size_t length, char *output,
                 size_t capacity, size_t *output_length) {
    (void)json;
    (void)length;
    (void)output;
    (void)capacity;
    (void)output_length;
    raise(SIGSEGV);
    return 1;
}

int marginal_teardown(void) { return 0; }
""",
            encoding="utf-8",
        )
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
        rows = [
            {"id": "small", "input": 17, "expected": 17},
            {
                "id": "wide-int64",
                "input": 9007199254740993,
                "expected": 9007199254740993,
            },
        ]
        manifest: dict[str, Any] = {
            "protocol_version": 1,
            "workload_id": "m13-c-mcp-fixture",
            "candidates": {
                "python": {
                    "path": "baseline.py",
                    "sha256": hashlib.sha256(python_source.read_bytes()).hexdigest(),
                },
                "c-native": {
                    "path": "candidate.c",
                    "sha256": hashlib.sha256(c_source.read_bytes()).hexdigest(),
                },
                "c-crash": {
                    "path": "candidate-crash.c",
                    "sha256": hashlib.sha256(crash_source.read_bytes()).hexdigest(),
                },
            },
            "entrypoints": {"python": "baseline.py"},
            "execution": {
                "c-native": {
                    "language": "c",
                    "source": "candidate.c",
                    "compiler": "cc",
                    "compiler_version": compiler_version,
                    "compiler_sha256": compiler_hash,
                    "target_architecture": platform.machine(),
                    "operating_system": sys.platform,
                    "flags": ["-std=c11", "-O2", "-Wall", "-Wextra"],
                },
                "c-crash": {
                    "language": "c",
                    "source": "candidate-crash.c",
                    "compiler": "cc",
                    "compiler_version": compiler_version,
                    "compiler_sha256": compiler_hash,
                    "target_architecture": platform.machine(),
                    "operating_system": sys.platform,
                    "flags": ["-std=c11", "-O2", "-Wall", "-Wextra"],
                },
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
            "metrics": {
                "function_latency_ms": "ms",
                "process_latency_ms": "ms",
            },
        }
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
                    f"database_path = {json.dumps(str(tmp_path / 'm13-c.duckdb'))}",
                    "",
                    "[[approved_manifests]]",
                    'id = "m13-c-mcp-fixture"',
                    f"path = {json.dumps(str(manifest_path))}",
                    f'sha256 = "{manifest_hash}"',
                    "",
                )
            ),
            encoding="utf-8",
        )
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
                    "describe_workload", {"workload_ref": "m13-c-mcp-fixture"}
                )
            )
            workload_description = described["workload"]
            assert "c-native" in workload_description["execution_adapters"]
            assert workload_description["toolchains"]
            created = _payload(
                await client.call_tool(
                    "create_session",
                    {
                        "name": "M13 C shared execution contract",
                        "workload_id": "m13-c-mcp-fixture",
                        "objectives": [
                            {
                                "metric": "function_latency_ms",
                                "direction": "minimize",
                                "unit": "ms",
                            }
                        ],
                        "budget": {"max_trials": 4, "max_runtime_seconds": 120.0},
                    },
                )
            )
            session_id = created["session_id"]
            candidates: dict[str, str] = {}
            for name, baseline in (
                ("python", True),
                ("c-native", False),
                ("c-crash", False),
            ):
                registered = _payload(
                    await client.call_tool(
                        "register_candidate",
                        {
                            "session_id": session_id,
                            "implementation_ref": name,
                            "baseline": baseline,
                        },
                    )
                )
                candidates[name] = registered["candidate_id"]
            python_result = _payload(
                await client.call_tool(
                    "benchmark",
                    {
                        "session_id": session_id,
                        "candidate_id": candidates["python"],
                        "request_id": "m13-python",
                        "seed": 19,
                    },
                )
            )
            assert python_result["status"] == "completed"
            assert python_result["correctness"] == "passed"
            c_result = _payload(
                await client.call_tool(
                    "benchmark",
                    {
                        "session_id": session_id,
                        "candidate_id": candidates["c-native"],
                        "request_id": "m13-c-native",
                        "seed": 19,
                    },
                )
            )
            c_available = sys.platform == "linux" and compiler is not None
            if c_available:
                assert c_result["status"] == "completed", (
                    c_result.get("error_code"),
                    c_result.get("warnings"),
                )
                assert c_result["correctness"] == "passed"
                # This temporary fixture exercises crash containment only. It is
                # not a benchmark workload approval or performance measurement.
                crash_result = _payload(
                    await client.call_tool(
                        "benchmark",
                        {
                            "session_id": session_id,
                            "candidate_id": candidates["c-crash"],
                            "request_id": "m13-c-crash",
                            "seed": 19,
                        },
                    )
                )
                assert crash_result["status"] == "failed"
                assert crash_result["error_code"] == "EXECUTION_FAILED"
            else:
                assert c_result["status"] == "failed"
                expected_error = (
                    "UNSUPPORTED_PLATFORM"
                    if sys.platform != "linux"
                    else "TOOLCHAIN_UNAVAILABLE"
                )
                assert c_result["error_code"] == expected_error
            optimized = _payload(
                await client.call_tool("optimize", {"session_id": session_id})
            )
            assert optimized["frontier"]
            holdout_candidate = "c-native" if c_available else "python"
            holdout = _payload(
                await client.call_tool(
                    "validate",
                    {
                        "session_id": session_id,
                        "candidate_id": candidates[holdout_candidate],
                        "request_id": f"m13-{holdout_candidate}-holdout",
                    },
                )
            )
            assert holdout["correctness"] == "passed"
            persisted = _payload(
                await client.call_tool("get_session", {"session_id": session_id})
            )
            c_experiments = [
                experiment
                for experiment in persisted["experiments"]
                if experiment["candidate_id"] == candidates["c-native"]
            ]
            assert len(c_experiments) == (2 if c_available else 1)
            if c_available:
                for experiment in c_experiments:
                    provenance = experiment["attempt_metadata"]["build_provenance"]
                    assert provenance["compiler_version"] == compiler_version
                    assert (
                        provenance["source_sha256"]
                        == hashlib.sha256(c_source.read_bytes()).hexdigest()
                    )
                    assert provenance["artifact_sha256"]
                    build_seconds = experiment["attempt_metadata"]["build_seconds"]
                    assert build_seconds >= 0
                    assert (
                        experiment["attempt_metadata"]["charged_seconds"]
                        >= build_seconds
                    )
            else:
                assert (
                    c_experiments[0]["attempt_metadata"]["error_code"]
                    == c_result["error_code"]
                )

    asyncio.run(exercise())
