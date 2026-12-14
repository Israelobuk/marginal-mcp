"""Preflight and run the owner-approved M13 C++ sorting study through MCP."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from marginal.study.m13_rust_sorting import _export_raw_session, _tool_value

WORKLOAD_ID = "m13-int64-sorting-cpp-v1"
MANIFEST_SHA256 = "c72e28ffae69890dde38762793035df26c5245b570e42a2585b1c43f95f652c6"
CPP_SOURCE_SHA256 = "3417c9063ece11fbdd83d0349a22425a39ced3587028b605250d900b01b31a82"
CPP_COMPILER_PATH = "/usr/bin/x86_64-linux-gnu-g++-13"
CPP_COMPILER_VERSION = "x86_64-linux-gnu-g++-13 (Ubuntu 13.3.0-6ubuntu2~24.04.2) 13.3.0"
CPP_COMPILER_SHA256 = "ad9c7cecc1abde5f9da20189dad25b53bf0ff1c6abd7cfed5545455bbd7b1fc7"
CPP_TARGET = "x86_64-linux-gnu"
C_COMPILER_VERSION = "x86_64-linux-gnu-gcc-13 (Ubuntu 13.3.0-6ubuntu2~24.04.2) 13.3.0"
C_COMPILER_SHA256 = "d32b775cee11c3940d0ae8ca0cac87a0ff7d0506792b036100172134e8c0337c"
C_TARGET = "x86_64-linux-gnu"
RUST_COMPILER_PATH = (
    "/home/isobu/.rustup/toolchains/stable-x86_64-unknown-linux-gnu/bin/rustc"
)
RUST_COMPILER_VERSION = "rustc 1.100.1 (20ddd0171 2026-11-25)"
RUST_COMPILER_SHA256 = (
    "4b5fa0c9e8728ad557ac46724cfeee63b8e5849dd3c3e93f9f21ff32967730df"
)
RUST_TARGET = "x86_64-unknown-linux-gnu"

CANDIDATES = {
    "python-sort": "python",
    "numpy-sort": "python",
    "c-qsort": "c",
    "cpp-qsort": "cpp",
    "rust-sort-stable": "rust",
    "rust-sort-unstable": "rust",
    "incorrect-reverse": "python",
}
VALID_CANDIDATES = tuple(
    candidate for candidate in CANDIDATES if candidate != "incorrect-reverse"
)
CANDIDATE_CONFIGURATIONS: dict[str, dict[str, Any]] = {
    **{candidate: {} for candidate in CANDIDATES if not candidate.startswith("rust-")},
    "rust-sort-stable": {"stable": True},
    "rust-sort-unstable": {"stable": False},
}
CANDIDATE_CONFIGURATION_CHOICES: dict[str, dict[str, list[Any]]] = {
    **{candidate: {} for candidate in CANDIDATES if not candidate.startswith("rust-")},
    "rust-sort-stable": {"stable": [True]},
    "rust-sort-unstable": {"stable": [False]},
}
OBJECTIVES = [
    {"metric": "function_latency_ms", "direction": "minimize", "unit": "ms"},
    {"metric": "process_latency_ms", "direction": "minimize", "unit": "ms"},
    {"metric": "cpu_seconds", "direction": "minimize", "unit": "s"},
    {"metric": "peak_rss_bytes", "direction": "minimize", "unit": "bytes"},
]
SEEDS = (20261213, 20261214)
MAX_TRIALS = 24
# The approved Rust run charged 189.2 seconds for 17 experiments (10.7 s median,
# 13.6 s maximum). The 20 planned C++ trials (14 benchmarks, 6 holdouts) receive
# a 1,800-second ceiling: 90 seconds per planned trial on average, about 9.5x the
# prior study's total runtime, with four of 24 trial slots held in reserve.
MAX_RUNTIME_SECONDS = 1800.0
EXPECTED_ADAPTERS = {"python", "c-native", "cpp-native", "rust-native"}
EXPECTED_TOOLCHAINS = {
    ("c", "cc", "fingerprint_matches", C_COMPILER_VERSION),
    ("cpp", "g++", "fingerprint_matches", CPP_COMPILER_VERSION),
    ("rust", "rustc", "fingerprint_matches", RUST_COMPILER_VERSION),
}


def _exception_details(operation: str, error: BaseException) -> dict[str, str]:
    return {
        "operation": operation,
        "exception_type": type(error).__name__,
        "message": str(error),
        "traceback": "".join(
            traceback.format_exception(type(error), error, error.__traceback__)
        ),
    }


def _checkpoint(path: Path, evidence: dict[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_artifact(root: Path, reference: Any) -> tuple[Path, str]:
    if (
        not isinstance(reference, dict)
        or not isinstance(reference.get("path"), str)
        or not isinstance(reference.get("sha256"), str)
        or len(reference["sha256"]) != 64
    ):
        raise ValueError("Prepared manifest contains an invalid artifact reference")
    relative = Path(reference["path"])
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Prepared manifest contains an unsafe artifact path")
    path = (root / relative).resolve(strict=True)
    if not path.is_relative_to(root.resolve(strict=True)) or not path.is_file():
        raise ValueError("Prepared artifact resolves outside the workload directory")
    return path, reference["sha256"]


def _verify_manifest(manifest_path: Path, expected_sha256: str) -> dict[str, Any]:
    """Verify immutable prepared workload bytes, pins, cases, and approved configs."""
    manifest_path = manifest_path.expanduser().resolve(strict=True)
    if _sha256(manifest_path) != expected_sha256:
        raise RuntimeError("Prepared C++ manifest fingerprint does not match the pin")
    root = manifest_path.parent.resolve(strict=True)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("workload_id") != WORKLOAD_ID:
        raise RuntimeError("Prepared manifest has an unexpected workload ID")
    if set(manifest.get("candidates", {})) != set(CANDIDATES):
        raise RuntimeError("Prepared candidate set changed")
    if manifest.get("configurations") != CANDIDATE_CONFIGURATION_CHOICES:
        raise RuntimeError("Prepared candidate configurations changed")
    if manifest.get("evaluator", {}).get("type") != "exact":
        raise RuntimeError("Prepared workload does not use exact correctness")
    if manifest.get("repetitions") != 30:
        raise RuntimeError("Prepared workload repetitions changed from 30")
    if manifest.get("allowed_seeds") != list(SEEDS):
        raise RuntimeError("Prepared optimization seed set changed")
    if manifest.get("seed") != SEEDS[0]:
        raise RuntimeError("Prepared default seed changed")
    if float(manifest.get("resource_limits", {}).get("max_runtime_seconds", 0)) < 75:
        raise RuntimeError(
            "Per-experiment deadline is below the planned trial allowance"
        )
    if not {"optimization", "holdout"}.issubset(manifest.get("splits", {})):
        raise RuntimeError("Prepared workload is missing a required split")

    metrics = manifest.get("metrics", {})
    expected_metrics = {
        "function_latency_ms": "ms",
        "process_latency_ms": "ms",
        "cpu_seconds": "s",
        "peak_rss_bytes": "bytes",
        "function_throughput_per_second": "items/s",
        "process_throughput_per_second": "items/s",
    }
    if metrics != expected_metrics:
        raise RuntimeError("Prepared metric names or units changed")

    artifact_digests: dict[str, str] = {}
    candidate_fingerprints: dict[str, str] = {}
    for candidate, references in manifest["candidates"].items():
        if not isinstance(references, list) or not references:
            raise RuntimeError(f"Candidate {candidate} has no pinned artifacts")
        for reference in references:
            path, expected = _resolve_artifact(root, reference)
            actual = _sha256(path)
            if actual != expected:
                raise RuntimeError(
                    f"Candidate artifact fingerprint changed: {candidate}"
                )
            artifact_digests[candidate] = actual
        canonical = json.dumps(
            sorted((item["path"], item["sha256"]) for item in references),
            separators=(",", ":"),
            ensure_ascii=True,
        )
        candidate_fingerprints[candidate] = hashlib.sha256(
            canonical.encode("utf-8")
        ).hexdigest()
    if artifact_digests.get("cpp-qsort") != CPP_SOURCE_SHA256:
        raise RuntimeError("Prepared C++ qsort source fingerprint changed")

    dependencies = manifest.get("dependencies", [])
    for reference in dependencies:
        path, expected = _resolve_artifact(root, reference)
        if _sha256(path) != expected:
            raise RuntimeError(f"Prepared dependency fingerprint changed: {path.name}")

    execution = manifest.get("execution", {})
    cpp = execution.get("cpp-qsort", {})
    if (
        cpp.get("compiler") != "g++"
        or cpp.get("compiler_path") != CPP_COMPILER_PATH
        or cpp.get("compiler_version") != CPP_COMPILER_VERSION
        or cpp.get("compiler_sha256") != CPP_COMPILER_SHA256
        or cpp.get("target_triple") != CPP_TARGET
        or cpp.get("source") != "sort.cpp"
        or cpp.get("flags") != ["-std=c++20", "-O2", "-Wall", "-Wextra"]
    ):
        raise RuntimeError("Prepared C++ compiler or build configuration changed")
    c_spec = execution.get("c-qsort", {})
    if (
        c_spec.get("compiler") != "cc"
        or c_spec.get("compiler_version") != C_COMPILER_VERSION
        or c_spec.get("compiler_sha256") != C_COMPILER_SHA256
        or c_spec.get("flags") != ["-std=c11", "-O2", "-Wall", "-Wextra"]
    ):
        raise RuntimeError("Prepared C compiler or build configuration changed")
    for candidate in ("rust-sort-stable", "rust-sort-unstable"):
        rust = execution.get(candidate, {})
        if (
            rust.get("compiler") != "rustc"
            or rust.get("compiler_path") != RUST_COMPILER_PATH
            or rust.get("compiler_version") != RUST_COMPILER_VERSION
            or rust.get("compiler_sha256") != RUST_COMPILER_SHA256
            or rust.get("target_triple") != RUST_TARGET
        ):
            raise RuntimeError(f"Prepared Rust toolchain pin changed: {candidate}")

    case_coverage: dict[str, Any] = {}
    observed_case_ids: set[str] = set()
    observed_inputs: set[str] = set()
    for split, expected_name in (
        ("optimization", "optimization-rust.json"),
        ("holdout", "holdout-rust.json"),
    ):
        reference = next(
            (
                item
                for item in manifest.get("data", [])
                if item.get("path") == expected_name
            ),
            None,
        )
        if manifest["splits"].get(split) != expected_name or reference is None:
            raise RuntimeError(f"Prepared {split} split changed")
        case_path, _ = _resolve_artifact(root, reference)
        if _sha256(case_path) != reference["sha256"]:
            raise RuntimeError(f"Prepared {split} case data fingerprint changed")
        cases = json.loads(case_path.read_text(encoding="utf-8"))
        if not isinstance(cases, list) or len(cases) != 30:
            raise RuntimeError(f"Prepared {split} split must contain 30 cases")
        ids = [case.get("id") for case in cases]
        if any(not isinstance(item, str) for item in ids) or len(set(ids)) != 30:
            raise RuntimeError(f"Prepared {split} case IDs are invalid or duplicated")
        boundaries = sum("int64-boundaries" in item for item in ids)
        if boundaries != 6:
            raise RuntimeError(f"Prepared {split} must retain all six int64 cases")
        size_counts = {
            size: sum(item.endswith(f"-n{size}") for item in ids)
            for size in (32, 4096, 65536)
        }
        if set(size_counts.values()) != {10}:
            raise RuntimeError(
                f"Prepared {split} must contain ten cases at each approved size"
            )
        if observed_case_ids.intersection(ids):
            raise RuntimeError("Optimization and holdout case IDs must be disjoint")
        input_fingerprints = {
            json.dumps(case.get("input"), separators=(",", ":"), sort_keys=True)
            for case in cases
        }
        overlapping_inputs = sorted(observed_inputs.intersection(input_fingerprints))
        observed_case_ids.update(ids)
        observed_inputs.update(input_fingerprints)
        case_coverage[split] = {
            "case_count": len(cases),
            "signed_int64_boundary_cases": boundaries,
            "input_case_fingerprints": sorted(input_fingerprints),
            "overlap_with_prior_split_input_fingerprints": overlapping_inputs,
            "case_ids": ids,
        }
    return {
        "manifest_path": str(manifest_path),
        "manifest_sha256": expected_sha256,
        "source_sha256": artifact_digests,
        "candidate_artifact_fingerprints": candidate_fingerprints,
        "case_coverage": case_coverage,
        "approved_configurations": manifest["configurations"],
        "workload_limits": {
            "repetitions": manifest["repetitions"],
            "max_repetitions": manifest.get("max_repetitions"),
            "per_experiment_max_runtime_seconds": manifest["resource_limits"][
                "max_runtime_seconds"
            ],
        },
    }


def _run_bounded(command: list[str]) -> str:
    result = subprocess.run(
        command, check=True, capture_output=True, timeout=8, text=True
    )
    return (result.stdout or result.stderr).strip()


def _verify_local_toolchains(manifest_path: Path) -> dict[str, Any]:
    """Run version/target probes only; never compile or execute a candidate."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    execution = manifest["execution"]
    actual: dict[str, Any] = {}

    cc = shutil.which(execution["c-qsort"]["compiler"])
    if cc is None:
        raise RuntimeError("Pinned C compiler command is not available in PATH")
    c_path = Path(cc).resolve(strict=True)
    c_version = _run_bounded([str(c_path), "--version"]).splitlines()[0]
    c_target = _run_bounded([str(c_path), "-dumpmachine"])
    if (
        _sha256(c_path) != C_COMPILER_SHA256
        or c_version != C_COMPILER_VERSION
        or c_target != C_TARGET
    ):
        raise RuntimeError("Actual C compiler identity differs from the approved pin")
    actual["c"] = {
        "path": str(c_path),
        "version": c_version,
        "sha256": _sha256(c_path),
        "target": c_target,
    }

    for language, path, expected_version, expected_digest, target_args in (
        (
            "cpp",
            CPP_COMPILER_PATH,
            CPP_COMPILER_VERSION,
            CPP_COMPILER_SHA256,
            ["-dumpmachine"],
        ),
        (
            "rust",
            RUST_COMPILER_PATH,
            RUST_COMPILER_VERSION,
            RUST_COMPILER_SHA256,
            ["-vV"],
        ),
    ):
        compiler_path = Path(path).resolve(strict=True)
        version_args = ["--version"]
        version = _run_bounded([str(compiler_path), *version_args]).splitlines()[0]
        digest = _sha256(compiler_path)
        if digest != expected_digest or version != expected_version:
            raise RuntimeError(f"Actual {language} compiler differs from its pin")
        target_output = _run_bounded([str(compiler_path), *target_args])
        target = (
            target_output
            if language == "cpp"
            else next(
                (
                    line.removeprefix("host: ")
                    for line in target_output.splitlines()
                    if line.startswith("host: ")
                ),
                "",
            )
        )
        expected_target = CPP_TARGET if language == "cpp" else RUST_TARGET
        if target != expected_target:
            raise RuntimeError(
                f"Actual {language} compiler target differs from its pin"
            )
        actual[language] = {
            "path": str(compiler_path),
            "version": version,
            "sha256": digest,
            "target": target,
        }
    return actual


def _candidate_map(items: list[dict[str, Any]]) -> dict[str, str]:
    found: dict[str, str] = {}
    for item in items:
        ref = item.get("implementation_ref")
        languages = item.get("languages")
        if (
            not isinstance(ref, str)
            or not isinstance(languages, list)
            or len(languages) != 1
            or ref in found
        ):
            raise ValueError("MCP candidate discovery returned an invalid record")
        found[ref] = languages[0]
    return found


def _configuration_map(value: Any) -> dict[str, list[Any]]:
    if not isinstance(value, list):
        raise TypeError("MCP candidate configuration metadata is invalid")
    out: dict[str, list[Any]] = {}
    for item in value:
        if not isinstance(item, list) or len(item) != 2:
            raise ValueError("MCP candidate configuration metadata is invalid")
        name, choices = item
        if not isinstance(name, str) or not isinstance(choices, list) or name in out:
            raise ValueError("MCP candidate configuration metadata is invalid")
        out[name] = choices
    return out


def _reproduce_frontier(records: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Rebuild a seed group's four-objective median frontier from MCP results."""
    eligible: dict[str, tuple[float, ...]] = {}
    excluded: dict[str, str] = {}
    for candidate, record in records.items():
        if record.get("status") != "completed":
            excluded[candidate] = f"experiment status {record.get('status', 'missing')}"
            continue
        if record.get("correctness") != "passed":
            excluded[candidate] = f"correctness {record.get('correctness', 'unknown')}"
            continue
        metrics = {
            item.get("metric"): item
            for item in record.get("metrics", [])
            if isinstance(item, dict)
        }
        values: list[float] = []
        for objective in OBJECTIVES:
            metric = metrics.get(objective["metric"])
            if not isinstance(metric, dict) or metric.get("unit") != objective["unit"]:
                excluded[candidate] = f"missing or incompatible {objective['metric']}"
                break
            try:
                value = float(metric["estimate"])
            except (KeyError, TypeError, ValueError):
                excluded[candidate] = f"invalid {objective['metric']} estimate"
                break
            values.append(value)
        else:
            eligible[candidate] = tuple(values)

    frontier = [
        candidate
        for candidate, point in eligible.items()
        if not any(
            other != candidate
            and all(a <= b for a, b in zip(eligible[other], point, strict=True))
            and any(a < b for a, b in zip(eligible[other], point, strict=True))
            for other in eligible
        )
    ]
    return {
        "frontier": sorted(frontier),
        "objective_order": [item["metric"] for item in OBJECTIVES],
        "objective_vectors": {
            candidate: dict(
                zip((item["metric"] for item in OBJECTIVES), point, strict=True)
            )
            for candidate, point in sorted(eligible.items())
        },
        "excluded": excluded,
        "method": "independent Pareto reconstruction from each seed group's persisted aggregate estimates",
    }


def _attribute_optimizer_snapshot(
    response: dict[str, Any],
    *,
    trigger_seed: int,
    seed_by_experiment_id: dict[str, int],
) -> dict[str, Any]:
    """Keep an optimize call's trigger separate from its actual evidence cohort."""
    evidence_ids_value = response.get("evidence_experiment_ids", [])
    if not isinstance(evidence_ids_value, list) or not all(
        isinstance(item, str) for item in evidence_ids_value
    ):
        raise RuntimeError("optimizer response has malformed evidence experiment IDs")
    evidence_ids = sorted(evidence_ids_value)
    unknown = [item for item in evidence_ids if item not in seed_by_experiment_id]
    if unknown:
        raise RuntimeError(
            f"optimizer response references unknown experiments: {unknown}"
        )
    return {
        "trigger_seed": trigger_seed,
        "evidence_seeds": sorted(
            {seed_by_experiment_id[item] for item in evidence_ids}
        ),
        "evidence_experiment_ids": evidence_ids,
        "recommendation": response,
    }


def _verify_discovery(
    workload: dict[str, Any],
    listing: dict[str, Any],
    *,
    manifest_sha256: str,
    manifest_summary: dict[str, Any],
) -> dict[str, Any]:
    if workload.get("workload_id") != WORKLOAD_ID:
        raise RuntimeError("Actual MCP discovered a different workload")
    if workload.get("manifest_hash") != manifest_sha256:
        raise RuntimeError("Actual MCP manifest fingerprint does not match")
    if workload.get("approval_status") != "approved":
        raise RuntimeError(
            "Host approval is not verified for this exact C++ manifest; no candidate execution is allowed"
        )
    if workload.get("approved_candidate_count") != len(CANDIDATES):
        raise RuntimeError("Actual MCP approved candidate count changed")
    if workload.get("repetitions") != 30 or workload.get("seed") != SEEDS[0]:
        raise RuntimeError("Actual MCP split sampling configuration changed")
    if workload.get("splits") != ["holdout", "optimization"]:
        raise RuntimeError("Actual MCP split set differs from the approved manifest")
    metrics = workload.get("metrics")
    if not isinstance(metrics, list):
        raise TypeError("Actual MCP did not expose the approved metric set")
    metric_units: dict[str, str] = {}
    for item in metrics:
        if (
            not isinstance(item, list)
            or len(item) != 2
            or not all(isinstance(value, str) for value in item)
            or item[0] in metric_units
        ):
            raise RuntimeError("Actual MCP metric metadata is malformed")
        metric_units[item[0]] = item[1]
    if metric_units != {item["metric"]: item["unit"] for item in OBJECTIVES}:
        raise RuntimeError("Actual MCP objective metric units changed")
    _verify_objective_policy(workload)
    adapters = set(workload.get("execution_adapters", []))
    if not EXPECTED_ADAPTERS.issubset(adapters):
        raise RuntimeError(
            "Actual MCP did not discover all required execution adapters"
        )
    toolchains = {
        tuple(item)
        for item in workload.get("toolchains", [])
        if isinstance(item, list) and len(item) == 4
    }
    if not EXPECTED_TOOLCHAINS.issubset(toolchains):
        raise RuntimeError(
            f"Actual MCP compiler identities do not match the pins: {sorted(toolchains)!r}"
        )
    items = listing.get("items", [])
    candidates = _candidate_map(items)
    if candidates != CANDIDATES:
        raise RuntimeError(f"Actual MCP candidate set changed: {candidates!r}")
    discovered: dict[str, Any] = {}
    expected_fingerprints = manifest_summary["candidate_artifact_fingerprints"]
    for item in items:
        name = item["implementation_ref"]
        if item.get("approval_status") != "approved":
            raise RuntimeError(f"Candidate approval is not verified: {name}")
        configurations = _configuration_map(item.get("supported_configurations"))
        if configurations != CANDIDATE_CONFIGURATION_CHOICES[name]:
            raise RuntimeError(f"Approved configuration set changed: {name}")
        fingerprint = item.get("artifact_fingerprint")
        if fingerprint != expected_fingerprints[name]:
            raise RuntimeError(f"Candidate artifact fingerprint changed: {name}")
        discovered[name] = {
            "language": item["languages"][0],
            "approval_status": item["approval_status"],
            "supported_configurations": configurations,
            "artifact_fingerprint": fingerprint,
        }
    return {
        "manifest_sha256": manifest_sha256,
        "approval_status": workload["approval_status"],
        "execution_adapters": sorted(adapters),
        "toolchains": [list(item) for item in sorted(toolchains)],
        "candidates": discovered,
        "case_coverage": manifest_summary["case_coverage"],
    }


def _normalize_objectives(value: Any, *, context: str) -> list[dict[str, str]]:
    if not isinstance(value, list):
        raise TypeError(f"{context} does not expose a valid objective list")
    normalized: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict) or set(item) != {"metric", "direction", "unit"}:
            raise RuntimeError(f"{context} contains a malformed objective")
        if not all(
            isinstance(item[key], str) for key in ("metric", "direction", "unit")
        ):
            raise RuntimeError(f"{context} contains a malformed objective")
        normalized.append(
            {
                "metric": item["metric"],
                "direction": item["direction"],
                "unit": item["unit"],
            }
        )
    return normalized


def _verify_objective_policy(
    workload: dict[str, Any], expected: list[dict[str, str]] = OBJECTIVES
) -> dict[str, Any]:
    """Accept an absent workload policy; reject every conflicting declaration."""
    declared = workload.get("objectives_declared")
    actual = workload.get("objectives")
    if not isinstance(declared, bool):
        raise TypeError(
            "Actual MCP does not identify whether workload objectives were declared"
        )
    if declared is False:
        if actual is not None:
            raise RuntimeError("Undeclared MCP objective policy contains values")
        return {"declared": False, "objectives": None}
    if declared is True:
        normalized = _normalize_objectives(actual, context="Actual MCP workload policy")
        if normalized != expected:
            raise RuntimeError(
                "Actual MCP objective policy conflicts with the approved session objectives"
            )
        return {"declared": True, "objectives": normalized}
    raise AssertionError("unreachable objective declaration state")


def _verify_session_objectives(
    payload: dict[str, Any],
    session_id: str,
    expected: list[dict[str, str]] = OBJECTIVES,
) -> dict[str, Any]:
    session = payload.get("session")
    if not isinstance(session, dict):
        raise TypeError("Fresh MCP session readback omitted the persisted session")
    # Persisted session.workload_id is Marginal's internal workload UUID. The
    # create_session response separately echoes the public manifest workload ID.
    if session.get("id") != session_id:
        raise RuntimeError(
            "Fresh MCP session readback does not match the created session"
        )
    actual = _normalize_objectives(
        session.get("objectives"), context="Persisted MCP session objectives"
    )
    if actual != expected:
        raise RuntimeError(
            "Persisted MCP session objectives differ from the approved policy"
        )
    return {"verified": True, "objectives": actual}


async def _run(args: argparse.Namespace) -> dict[str, Any]:
    output = Path(args.output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    project = Path(args.project).expanduser().resolve(strict=True)
    config = Path(args.config).expanduser().resolve(strict=True)
    manifest_path = Path(args.manifest).expanduser().resolve(strict=True)
    manifest_sha256 = args.manifest_sha256
    try:
        if manifest_sha256 != MANIFEST_SHA256:
            raise RuntimeError(
                "Runner is pinned to the owner-prepared C++ manifest digest"
            )
        manifest_summary = _verify_manifest(manifest_path, manifest_sha256)
        local_toolchains = _verify_local_toolchains(manifest_path)
    except Exception as error:
        _checkpoint(
            output,
            {
                "started_at_utc": datetime.now(UTC).isoformat(),
                "workload_id": WORKLOAD_ID,
                "manifest_sha256": manifest_sha256,
                "mode": "execute" if args.execute else "preflight",
                "candidate_execution_started": False,
                "preflight_error": _exception_details("local preflight", error),
                "workflow_complete": False,
            },
        )
        raise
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
        "manifest_sha256": manifest_sha256,
        "mode": "execute" if args.execute else "preflight",
        "project": str(project),
        "config": str(config),
        "manifest_preflight": manifest_summary,
        "local_compiler_preflight": local_toolchains,
        "calls": [],
        "workflow_complete": False,
        "candidate_execution_started": False,
    }
    _checkpoint(output, evidence)
    current_operation = "start actual Marginal MCP server"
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
                    _checkpoint(output, evidence)
                    print(
                        f"[{len(evidence['calls']) + 1}] {name} failed: "
                        f"{type(error).__name__}: {error}",
                        flush=True,
                    )
                    raise
                evidence["calls"].append(
                    {"tool": name, "arguments": values, "response": response}
                )
                _checkpoint(output, evidence)
                print(f"[{len(evidence['calls'])}] {name} complete", flush=True)
                return response

            described = await call("describe_workload", {"workload_ref": WORKLOAD_ID})
            listing = await call(
                "list_candidates", {"workload_ref": WORKLOAD_ID, "limit": 50}
            )
            workload = described.get("workload", {})
            discovery = _verify_discovery(
                workload,
                listing,
                manifest_sha256=manifest_sha256,
                manifest_summary=manifest_summary,
            )
            evidence["mcp_preflight"] = discovery
            if not args.execute:
                evidence["workflow_complete"] = True
                evidence["preflight_only"] = True
                _checkpoint(output, evidence)
                return evidence

            # This branch is reachable only after both the exact digest and host
            # approval status have been confirmed through the actual MCP server.
            session = await call(
                "create_session",
                {
                    "name": "M13 approved C++ sorting comparison",
                    "workload_id": WORKLOAD_ID,
                    "objectives": OBJECTIVES,
                    "constraints": [],
                    "budget": {
                        "max_trials": MAX_TRIALS,
                        "max_runtime_seconds": MAX_RUNTIME_SECONDS,
                    },
                },
            )
            if session.get("workload_id") != WORKLOAD_ID:
                raise RuntimeError("MCP created a session for a different workload")
            session_id = session["session_id"]
            evidence["session_id"] = session_id
            persisted_session = await call(
                "get_session", {"session_id": session_id, "limit": 1}
            )
            evidence["session_objectives"] = _verify_session_objectives(
                persisted_session, session_id
            )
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
            _checkpoint(output, evidence)

            first_order = tuple(CANDIDATES)
            second_order = tuple(reversed(first_order))
            all_benchmark_ids: list[str] = []
            seed_by_experiment_id: dict[str, int] = {}
            block_records: dict[str, dict[str, dict[str, Any]]] = {}
            block_comparisons: dict[str, Any] = {}
            block_recommendations: dict[str, Any] = {}
            block_frontiers: dict[str, Any] = {}
            for block, (seed, order) in enumerate(
                zip(SEEDS, (first_order, second_order), strict=True), start=1
            ):
                if not evidence["candidate_execution_started"]:
                    evidence["candidate_execution_started"] = True
                    _checkpoint(output, evidence)
                records: dict[str, dict[str, Any]] = {}
                for candidate in order:
                    request_id = f"m13-cpp-b{block}-{candidate}-{uuid4().hex[:8]}"
                    try:
                        response = await call(
                            "benchmark",
                            {
                                "session_id": session_id,
                                "candidate_id": candidate_ids[candidate],
                                "request_id": request_id,
                                "seed": seed,
                                "repetitions": 30,
                            },
                        )
                    except Exception as error:  # noqa: BLE001 - retain the failed trial
                        response = {
                            "status": "mcp_error",
                            "correctness": "unknown",
                            "request_id": request_id,
                            "error": _exception_details("benchmark", error),
                        }
                    records[candidate] = response
                    experiment_id = response.get("experiment_id")
                    if isinstance(experiment_id, str):
                        all_benchmark_ids.append(experiment_id)
                        seed_by_experiment_id[experiment_id] = seed
                    _checkpoint(output, evidence)
                block_records[str(seed)] = records
                block_frontiers[str(seed)] = _reproduce_frontier(records)
                group_ids = [
                    response["experiment_id"]
                    for candidate, response in records.items()
                    if isinstance(response.get("experiment_id"), str)
                    and response.get("status") == "completed"
                ]
                if len(group_ids) == len(CANDIDATES):
                    try:
                        block_comparisons[str(seed)] = await call(
                            "compare",
                            {
                                "session_id": session_id,
                                "candidate_ids": [
                                    candidate_ids[name] for name in CANDIDATES
                                ],
                                "experiment_ids": group_ids,
                            },
                        )
                    except Exception as error:  # noqa: BLE001 - retain analysis failures
                        evidence.setdefault("block_analysis_warnings", []).append(
                            {
                                "seed": seed,
                                "reason": "group comparison failed; preserve the raw evidence and analyze this seed independently",
                                "error": _exception_details("compare", error),
                            }
                        )
                    try:
                        recommendation = await call(
                            "optimize", {"session_id": session_id}
                        )
                        block_recommendations[str(seed)] = (
                            _attribute_optimizer_snapshot(
                                recommendation,
                                trigger_seed=seed,
                                seed_by_experiment_id=seed_by_experiment_id,
                            )
                        )
                    except Exception as error:  # noqa: BLE001 - retain optimizer failures
                        evidence.setdefault("block_analysis_warnings", []).append(
                            {
                                "seed": seed,
                                "reason": "session optimizer snapshot failed; raw group data remains available for independent frontier reconstruction",
                                "error": _exception_details("optimize", error),
                            }
                        )
                else:
                    evidence.setdefault("block_analysis_warnings", []).append(
                        {
                            "seed": seed,
                            "reason": "not all seven planned benchmark experiments returned persisted IDs",
                            "experiment_count": len(group_ids),
                        }
                    )
                print(
                    f"optimization block {block}/2 finished: seed={seed}, "
                    f"experiments={len(group_ids)}/7",
                    flush=True,
                )
            evidence["optimization_results"] = block_records
            evidence["block_comparisons"] = block_comparisons
            evidence["block_optimizer_snapshots"] = block_recommendations
            evidence["independent_block_frontiers"] = block_frontiers
            _checkpoint(output, evidence)

            holdout_results: dict[str, dict[str, Any]] = {}
            for candidate in VALID_CANDIDATES:
                block_candidate_records = [
                    block_records[str(seed)].get(candidate, {}) for seed in SEEDS
                ]
                if not all(
                    item.get("status") == "completed"
                    and item.get("correctness") == "passed"
                    for item in block_candidate_records
                ):
                    evidence.setdefault("holdout_skipped", []).append(
                        {
                            "implementation_ref": candidate,
                            "reason": "one or both optimization experiments were incomplete or failed exact correctness",
                        }
                    )
                    continue
                request_id = f"m13-cpp-holdout-{candidate}-{uuid4().hex[:8]}"
                try:
                    response = await call(
                        "validate",
                        {
                            "session_id": session_id,
                            "candidate_id": candidate_ids[candidate],
                            "request_id": request_id,
                        },
                    )
                except Exception as error:  # noqa: BLE001 - retain holdout failures
                    response = {
                        "status": "mcp_error",
                        "correctness": "unknown",
                        "request_id": request_id,
                        "error": _exception_details("validate", error),
                    }
                holdout_results[candidate] = response
            evidence["holdout_results"] = holdout_results
            try:
                final_recommendation = await call(
                    "optimize", {"session_id": session_id}
                )
                evidence["final_recommendation"] = final_recommendation
            except Exception as error:  # noqa: BLE001 - retain final optimizer failure
                evidence["final_recommendation_error"] = _exception_details(
                    "optimize", error
                )
            same_server = await call(
                "get_session", {"session_id": session_id, "limit": 100}
            )
            expected_response_ids = {
                response["experiment_id"]
                for group in block_records.values()
                for response in group.values()
                if isinstance(response.get("experiment_id"), str)
            }
            expected_response_ids.update(
                response["experiment_id"]
                for response in holdout_results.values()
                if isinstance(response.get("experiment_id"), str)
            )
            same_ids = {item["id"] for item in same_server.get("experiments", [])}
            if not expected_response_ids.issubset(same_ids):
                raise RuntimeError(
                    "MCP readback omitted one or more returned experiment IDs"
                )
            evidence["same_server_experiment_ids"] = sorted(same_ids)
            evidence["same_server_readback_ids_match"] = (
                expected_response_ids == same_ids
            )
            evidence["same_server_readback_recommendation"] = same_server.get(
                "recommendation"
            )
        # Study server has closed before the raw database export and reconnect.
        current_operation = "export raw database"
        raw_path = output.with_name("raw-database.json")
        _export_raw_session(config, session_id, raw_path)
        evidence["raw_database_export"] = str(raw_path)
        _checkpoint(output, evidence)

        current_operation = "fresh-server persistence readback"
        async with (
            stdio_client(parameters) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as fresh_client,
        ):
            await fresh_client.initialize()
            fresh = _tool_value(
                await fresh_client.call_tool(
                    "get_session", {"session_id": session_id, "limit": 100}
                ),
                "get_session",
                {"session_id": session_id, "limit": 100},
            )
        fresh_ids = {item["id"] for item in fresh.get("experiments", [])}
        same_ids = set(evidence["same_server_experiment_ids"])
        if fresh_ids != same_ids:
            raise RuntimeError(
                "Fresh MCP server experiment IDs differ from the study readback"
            )
        if (
            fresh.get("recommendation")
            != evidence["same_server_readback_recommendation"]
        ):
            raise RuntimeError(
                "Fresh MCP server recommendation differs from persisted readback"
            )
        evidence["fresh_server_readback"] = {
            "experiment_ids": sorted(fresh_ids),
            "recommendation": fresh.get("recommendation"),
            "experiment_ids_match": True,
            "recommendation_match": True,
        }
        evidence["workflow_complete"] = True
        _checkpoint(output, evidence)
        return evidence
    except Exception as error:
        evidence.setdefault("errors", []).append(
            _exception_details(current_operation, error)
        )
        _checkpoint(output, evidence)
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=str(Path(__file__).resolve().parents[3]))
    parser.add_argument(
        "--config", default=str(Path.home() / ".config/marginal/config.toml")
    )
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--manifest-sha256", default=MANIFEST_SHA256)
    parser.add_argument("--output", required=True)
    parser.add_argument(
        "--execute",
        action="store_true",
        help=(
            "Run only when actual MCP discovery confirms host approval of the exact "
            "pinned manifest and all candidate/compiler fingerprints"
        ),
    )
    args = parser.parse_args()
    try:
        evidence = asyncio.run(_run(args))
    except KeyboardInterrupt:
        return 130
    except Exception as error:  # noqa: BLE001 - retain full protocol/build context
        print(json.dumps(_exception_details("C++ study runner", error), indent=2))
        return 1
    print(
        json.dumps(
            {
                "workflow_complete": evidence["workflow_complete"],
                "mode": evidence["mode"],
                "candidate_execution_started": evidence["candidate_execution_started"],
                "output": args.output,
            },
            indent=2,
        ),
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
