"""Host-side project setup and inspection commands."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import shutil
import stat
import sys
from pathlib import Path
from typing import Any

from marginal.config import load_config
from marginal.core.approval import ApprovalRegistry
from marginal.errors import DomainError

_MAX_MANIFEST_BYTES = 64 * 1024 * 1024


def initialize_project(project_root: Path) -> tuple[Path, Path]:
    """Create project-local state without replacing existing configuration."""
    root = project_root.expanduser().resolve()
    if not root.is_dir():
        raise ValueError("project root must be an existing directory")
    state = root / ".marginal"
    config = state / "config.toml"
    if config.exists():
        raise FileExistsError("Marginal project configuration already exists")
    state.mkdir(parents=True, exist_ok=True)
    (state / "workloads").mkdir(exist_ok=True)
    config.write_text(
        'workspace_roots = [".."]\n'
        'database_path = "history.duckdb"\n'
        "\n"
        "# Workloads remain unapproved until a host runs `marginal approve`.\n",
        encoding="utf-8",
    )
    return config, state / "workloads"


def inspect_approved_workloads(config_path: Path) -> list[dict[str, Any]]:
    """Read host-approved workload summaries without creating a session."""
    config = load_config(config_path)
    registry = ApprovalRegistry(config)
    found: list[dict[str, Any]] = []
    for pin in config.approved_manifests:
        manifest = _read_manifest(pin.path, pin.sha256)
        _validate_execution_policy(manifest, config.execution_backend)
        candidates = manifest.get("candidates")
        configurations = manifest.get("configurations", {})
        if not isinstance(candidates, dict) or not isinstance(configurations, dict):
            raise TypeError("approved workload manifest is invalid")
        candidate_rows = []
        for candidate_id in candidates:
            candidate_config = _first_configuration(
                configurations.get(candidate_id, {})
            )
            snapshot = registry.approve_candidate(
                pin.id, candidate_id, candidate_config
            )
            if snapshot.manifest_hash != pin.sha256:
                raise ValueError("approved manifest fingerprint changed")
            candidate_rows.append(
                {
                    "candidate_id": candidate_id,
                    "description": _candidate_description(manifest, candidate_id),
                    "configurations": configurations.get(candidate_id, {}),
                    "artifact_fingerprint": snapshot.candidate_hash,
                    "approval_status": "approved",
                    "historical_measurements_available": False,
                    "artifact_count": len(snapshot.artifacts),
                }
            )
        found.append(
            {
                "workload_id": pin.id,
                "description": str(manifest.get("description", "")),
                "execution_adapters": [str(manifest.get("adapter", "python"))],
                "metrics": manifest.get("metrics", {}),
                "evaluation": manifest.get("evaluator", {}),
                "candidate_count": len(candidate_rows),
                "approval_status": "approved",
                "manifest_fingerprint": pin.sha256,
                "candidates": candidate_rows,
            }
        )
    return found


def _validate_execution_policy(manifest: dict[str, Any], host_backend: str) -> None:
    adapter = manifest.get("adapter", "python")
    if adapter not in {"python", "docker"} or adapter != host_backend:
        raise ValueError("approved workload adapter does not match host backend")
    limits = manifest.get("resource_limits", {})
    runtime = limits.get("max_runtime_seconds") if isinstance(limits, dict) else None
    if (
        not isinstance(limits, dict)
        or set(limits) - {"max_runtime_seconds"}
        or (
            runtime is not None
            and (
                isinstance(runtime, bool)
                or not isinstance(runtime, (int, float))
                or not math.isfinite(runtime)
                or runtime <= 0
            )
        )
    ):
        raise ValueError("approved workload resource limits are invalid")


def doctor(
    config_path: Path, mcp_config_path: Path | None = None
) -> tuple[list[str], int]:
    """Run read-only host diagnostics and return messages plus exit status."""
    messages: list[str] = []
    healthy = True

    def check(name: str, passed: bool, detail: str) -> None:
        nonlocal healthy
        healthy &= passed
        messages.append(f"{'OK' if passed else 'FAIL'} {name}: {detail}")

    check(
        "Python",
        sys.version_info[:2] == (3, 12),
        f"{sys.version_info.major}.{sys.version_info.minor}",
    )
    missing = [
        package
        for package in ("mcp", "pydantic", "duckdb", "numpy", "scipy")
        if importlib.util.find_spec(package) is None
    ]
    check(
        "Dependencies",
        not missing,
        "runtime dependencies available"
        if not missing
        else "missing " + ", ".join(missing),
    )
    mcp_config_ok = mcp_config_path is None or _valid_mcp_config(mcp_config_path)
    check(
        "MCP configuration",
        mcp_config_ok,
        "not provided; optional check skipped"
        if mcp_config_path is None
        else "valid local stdio config"
        if mcp_config_ok
        else "missing or invalid MCP config",
    )

    try:
        config = load_config(config_path)
    except DomainError:
        check(
            "Host configuration",
            False,
            "invalid host config; run marginal approve with a valid config",
        )
        return messages, 1
    check("Host configuration", True, "configuration parsed")
    db_parent = config.database_path.parent
    writable = db_parent.is_dir() and os.access(db_parent, os.W_OK)
    check(
        "Database accessibility",
        writable,
        "database directory is writable"
        if writable
        else "database directory is missing or not writable",
    )

    try:
        workloads = inspect_approved_workloads(config_path)
    except (DomainError, OSError, ValueError, json.JSONDecodeError):
        check(
            "Manifests and fingerprints",
            False,
            "approved manifest or artifact fingerprint is invalid",
        )
        workloads = []
    else:
        check(
            "Manifests and fingerprints",
            True,
            f"{len(workloads)} approved workload(s) verified"
            if workloads
            else "no approved workloads configured yet; this is valid for a new project",
        )
    adapters = {
        adapter for workload in workloads for adapter in workload["execution_adapters"]
    }
    adapter_ok = all(
        (adapter == "python" and shutil.which(sys.executable) is not None)
        or (
            adapter == "docker"
            and sys.platform == "linux"
            and shutil.which("docker") is not None
        )
        for adapter in adapters
    )
    check(
        "Execution adapters",
        adapter_ok,
        "configured adapters are available"
        if adapters and adapter_ok
        else "no approved workload adapters need checking yet"
        if not adapters
        else "one or more configured adapters are unavailable",
    )
    return messages, 0 if healthy else 1


def _read_manifest(path: Path, expected_hash: str) -> dict[str, Any]:
    resolved = path.resolve(strict=True)
    with resolved.open("rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_MANIFEST_BYTES:
            raise ValueError("manifest exceeds size limit")
        raw = stream.read(_MAX_MANIFEST_BYTES + 1)
    if (
        len(raw) > _MAX_MANIFEST_BYTES
        or hashlib.sha256(raw).hexdigest() != expected_hash
    ):
        raise ValueError("manifest fingerprint mismatch")
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise TypeError("manifest must contain a JSON object")
    return result


def _first_configuration(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise TypeError("candidate configuration policy is invalid")
    return {
        key: values[0]
        for key, values in value.items()
        if isinstance(values, list) and values
    }


def _candidate_description(manifest: dict[str, Any], candidate_id: str) -> str:
    metadata = manifest.get("candidate_metadata", {})
    entry = metadata.get(candidate_id, {}) if isinstance(metadata, dict) else {}
    description = entry.get("description", "") if isinstance(entry, dict) else ""
    return description if isinstance(description, str) else ""


def _valid_mcp_config(path: Path) -> bool:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    return isinstance(value, dict) and isinstance(value.get("mcpServers"), dict)
