"""Prepare and validate protocol-v1 workload manifests without executing code."""

from __future__ import annotations

import hashlib
import json
import math
import os
import stat
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, cast

MAX_ARTIFACT_BYTES = 64 * 1024 * 1024
PROTOCOL_VERSION = 1


class PreparationError(ValueError):
    """Invalid or unsafe workload preparation input."""

    def __init__(
        self,
        message: str,
        *,
        missing_artifacts: Sequence[str] = (),
        missing_dependencies: Sequence[str] = (),
    ) -> None:
        super().__init__(message)
        self.missing_artifacts = tuple(missing_artifacts)
        self.missing_dependencies = tuple(missing_dependencies)


@dataclass(frozen=True, slots=True)
class ArtifactRef:
    path: str
    sha256: str
    dependency: bool = False

    def to_dict(self) -> dict[str, str]:
        return {"path": self.path, "sha256": self.sha256}


@dataclass(frozen=True, slots=True)
class ValidationReport:
    valid: bool
    errors: tuple[str, ...] = ()
    missing_artifacts: tuple[str, ...] = ()
    missing_dependencies: tuple[str, ...] = ()
    verified_artifacts: tuple[ArtifactRef, ...] = ()


@dataclass(frozen=True, slots=True)
class PreparedManifest:
    """Typed v1 manifest payload with host-verifiable hashes and review summary."""

    workload_id: str
    protocol_version: int
    _payload_json: str
    artifacts: tuple[ArtifactRef, ...]

    def to_dict(self) -> dict[str, Any]:
        """Return a fresh JSON-compatible manifest object."""
        return cast(dict[str, Any], json.loads(self._payload_json))

    def to_json_bytes(self) -> bytes:
        """Return canonical bytes; pin this exact content in host configuration."""
        return self._payload_json.encode("utf-8") + b"\n"

    @property
    def manifest_sha256(self) -> str:
        return hashlib.sha256(self.to_json_bytes()).hexdigest()

    def approval_summary(self) -> str:
        manifest = self.to_dict()
        resource_limits = manifest.get("resource_limits", {})
        max_runtime = resource_limits.get("max_runtime_seconds")
        lines = [
            f"Workload: {self.workload_id}",
            f"Manifest protocol: {self.protocol_version}",
            f"Execution adapter: {manifest.get('adapter', 'python')}",
            f"Maximum runtime per experiment: {max_runtime if max_runtime is not None else 'not declared; session budget applies'} seconds",
            f"Warmups per run: {manifest.get('warmups', 'not declared')}",
            f"Default repetitions: {manifest.get('repetitions', 'not declared')}",
            f"Maximum repetitions: {manifest.get('max_repetitions', 'not declared')}",
            "Python CPU and memory: no OS-level caps; sampled resource metrics are evidence, not enforcement.",
            f"Verified files: {len(self.artifacts)}",
        ]
        for artifact in self.artifacts:
            category = "dependency" if artifact.dependency else "artifact"
            lines.append(f"- {category}: {artifact.path} (sha256 {artifact.sha256})")
        lines.extend(
            [
                f"Manifest sha256: {self.manifest_sha256}",
                "Preparation does not execute code or grant approval.",
                "A human must review the manifest and explicitly pin it in host configuration before use.",
            ]
        )
        return "\n".join(lines)


def prepare_manifest(
    spec_path: str | Path, project_root: str | Path
) -> PreparedManifest:
    """Resolve paths in a v1 draft and fill or verify each SHA-256 reference.

    The draft uses the host approval convention: ``candidates`` is a mapping from
    IDs to lists of path strings or ``{path, sha256?}`` objects; ``data`` is one
    ref or a list; ``dependencies`` is optional and uses the same ref form.
    Existing v1 workload fields (such as ``entrypoints`` and ``splits``) are
    retained verbatim. No output file is written.
    """
    root = Path(project_root).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise PreparationError("project_root must be a directory")
    try:
        raw = _loads(Path(spec_path).read_bytes())
    except OSError as exc:
        raise PreparationError("Manifest draft is unavailable") from exc
    if not isinstance(raw, dict):
        raise PreparationError("Manifest draft must be a JSON object")
    _check_identity(raw)

    refs: list[ArtifactRef] = []
    missing_artifacts: list[str] = []
    missing_dependencies: list[str] = []
    prepared = dict(raw)
    candidates = raw.get("candidates")
    if not isinstance(candidates, dict) or not candidates:
        raise PreparationError("candidates must be a non-empty object")
    prepared_candidates: dict[str, list[dict[str, str]]] = {}
    for candidate_id, values in candidates.items():
        if not _valid_id(candidate_id):
            raise PreparationError("candidate IDs must be non-empty strings")
        if not isinstance(values, list) or not values:
            raise PreparationError(f"candidate {candidate_id} must list artifacts")
        prepared_candidates[candidate_id] = [
            _prepare_ref(value, root, refs, missing_artifacts, dependency=False)
            for value in values
        ]
    prepared["candidates"] = prepared_candidates

    if "data" in raw:
        data_values, was_list = _as_refs(raw["data"])
        resolved_data = [
            _prepare_ref(value, root, refs, missing_artifacts, dependency=False)
            for value in data_values
        ]
        prepared["data"] = resolved_data if was_list else resolved_data[0]
    if "dependencies" in raw:
        dependency_values, was_list = _as_refs(raw["dependencies"], allow_empty=True)
        resolved_dependencies = [
            _prepare_ref(value, root, refs, missing_dependencies, dependency=True)
            for value in dependency_values
        ]
        prepared["dependencies"] = (
            resolved_dependencies if was_list else resolved_dependencies[0]
        )
    if missing_artifacts or missing_dependencies:
        missing = [*missing_artifacts, *missing_dependencies]
        raise PreparationError(
            "Manifest references missing files: " + ", ".join(missing),
            missing_artifacts=missing_artifacts,
            missing_dependencies=missing_dependencies,
        )

    _validate_ref_shape(prepared)
    payload = _canonical_json(prepared)
    return PreparedManifest(
        workload_id=raw["workload_id"],
        protocol_version=PROTOCOL_VERSION,
        _payload_json=payload,
        artifacts=tuple(refs),
    )


def validate_manifest(
    manifest: Mapping[str, Any], project_root: str | Path
) -> ValidationReport:
    """Validate schema and pinned on-disk contents without importing or running them."""
    errors: list[str] = []
    missing_artifacts: list[str] = []
    missing_dependencies: list[str] = []
    verified: list[ArtifactRef] = []
    try:
        root = Path(project_root).expanduser().resolve(strict=True)
        if not root.is_dir():
            raise PreparationError("project_root must be a directory")
        value = dict(manifest)
        _check_identity(value)
        _validate_ref_shape(value)
        for path, expected, dependency in _iter_refs(value):
            try:
                content = _read_project_file(root, path)
            except FileNotFoundError:
                (missing_dependencies if dependency else missing_artifacts).append(path)
                continue
            except (OSError, PreparationError) as exc:
                errors.append(f"{path}: {exc}")
                continue
            actual = hashlib.sha256(content).hexdigest()
            if actual != expected:
                errors.append(f"{path}: SHA-256 mismatch")
            else:
                verified.append(ArtifactRef(path, actual, dependency))
    except (OSError, PreparationError, TypeError, ValueError) as exc:
        errors.append(str(exc))
    return ValidationReport(
        valid=not (errors or missing_artifacts or missing_dependencies),
        errors=tuple(errors),
        missing_artifacts=tuple(missing_artifacts),
        missing_dependencies=tuple(missing_dependencies),
        verified_artifacts=tuple(verified),
    )


def _prepare_ref(
    value: Any,
    root: Path,
    output: list[ArtifactRef],
    missing: list[str],
    *,
    dependency: bool,
) -> dict[str, str]:
    path, expected = _parse_ref(value)
    try:
        content = _read_project_file(root, path)
    except FileNotFoundError:
        missing.append(path)
        return {"path": path, "sha256": expected or "0" * 64}
    digest = hashlib.sha256(content).hexdigest()
    if expected is not None and expected != digest:
        raise PreparationError(f"{path}: supplied SHA-256 does not match file")
    output.append(ArtifactRef(path, digest, dependency))
    return {"path": path, "sha256": digest}


def _read_project_file(root: Path, value: str) -> bytes:
    path = _safe_relative(value)
    target = root.joinpath(*path.parts)
    try:
        resolved = target.resolve(strict=True)
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise PreparationError("file cannot be resolved") from exc
    if resolved != root and root not in resolved.parents:
        raise PreparationError("resolved path escapes project_root")
    try:
        with resolved.open("rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_ARTIFACT_BYTES:
                raise PreparationError("file must be a bounded regular file")
            content = stream.read(MAX_ARTIFACT_BYTES + 1)
    except OSError as exc:
        raise PreparationError("file cannot be read") from exc
    if len(content) > MAX_ARTIFACT_BYTES:
        raise PreparationError("file exceeds artifact size limit")
    return content


def _safe_relative(value: Any) -> PurePosixPath:
    if not isinstance(value, str) or not value or "\x00" in value:
        raise PreparationError("artifact path must be a non-empty relative path")
    normalized = value.replace("\\", "/")
    posix = PurePosixPath(normalized)
    windows = PureWindowsPath(value)
    if (
        posix.is_absolute()
        or windows.is_absolute()
        or windows.drive
        or ".." in posix.parts
        or not posix.parts
    ):
        raise PreparationError("artifact path must stay project-relative")
    return posix


def _parse_ref(value: Any) -> tuple[str, str | None]:
    if isinstance(value, str):
        path, expected = value, None
    elif isinstance(value, Mapping) and set(value).issubset({"path", "sha256"}):
        path_value = value.get("path")
        expected_value = value.get("sha256")
        if not isinstance(path_value, str):
            raise PreparationError("artifact reference requires a path")
        if expected_value is not None and not isinstance(expected_value, str):
            raise PreparationError("artifact sha256 must be a string")
        path, expected = path_value, expected_value
    else:
        raise PreparationError("artifact reference must be a path or path/hash object")
    _safe_relative(path)
    if expected is not None and not _is_hash(expected):
        raise PreparationError("artifact sha256 must be 64 lowercase hex characters")
    return path.replace("\\", "/"), expected


def _as_refs(value: Any, *, allow_empty: bool = False) -> tuple[list[Any], bool]:
    if isinstance(value, list):
        if not value and not allow_empty:
            raise PreparationError("artifact reference list cannot be empty")
        return value, True
    if allow_empty and value == []:
        return [], True
    return [value], False


def _validate_ref_shape(manifest: Mapping[str, Any]) -> None:
    candidates = manifest.get("candidates")
    if not isinstance(candidates, dict) or not candidates:
        raise PreparationError("candidates must be a non-empty object")
    for candidate_id, refs in candidates.items():
        if not _valid_id(candidate_id) or not isinstance(refs, list) or not refs:
            raise PreparationError("each candidate must have a non-empty artifact list")
        _validate_unique_refs(refs)
    for field in ("data", "dependencies"):
        if field not in manifest:
            continue
        refs, _ = _as_refs(manifest[field], allow_empty=field == "dependencies")
        _validate_unique_refs(refs)


def _validate_unique_refs(refs: Sequence[Any]) -> None:
    paths: set[str] = set()
    for ref in refs:
        path, _ = _validate_ref(ref)
        if path in paths:
            raise PreparationError("artifact reference lists must have unique paths")
        paths.add(path)


def _validate_ref(value: Any) -> tuple[str, str]:
    if not isinstance(value, Mapping) or set(value) != {"path", "sha256"}:
        raise PreparationError("artifact ref requires only path and sha256")
    path, digest = value["path"], value["sha256"]
    _safe_relative(path)
    if not _is_hash(digest):
        raise PreparationError("artifact sha256 must be 64 lowercase hex characters")
    return path.replace("\\", "/"), digest


def _iter_refs(manifest: Mapping[str, Any]) -> Iterator[tuple[str, str, bool]]:
    for refs in manifest["candidates"].values():
        for ref in refs:
            path, digest = _validate_ref(ref)
            yield path, digest, False
    for field, dependency in (("data", False), ("dependencies", True)):
        if field not in manifest:
            continue
        refs, _ = _as_refs(manifest[field], allow_empty=dependency)
        for ref in refs:
            path, digest = _validate_ref(ref)
            yield path, digest, dependency


def _check_identity(value: Mapping[str, Any]) -> None:
    version = value.get("protocol_version")
    if (
        isinstance(version, bool)
        or not isinstance(version, int)
        or version != PROTOCOL_VERSION
    ):
        raise PreparationError("unsupported workload protocol_version (expected 1)")
    if not _valid_id(value.get("workload_id")):
        raise PreparationError("workload_id must be a non-empty string")
    adapter = value.get("adapter", "python")
    if not isinstance(adapter, str) or adapter not in {"python", "docker"}:
        raise PreparationError("adapter must be python or docker")
    limits = value.get("resource_limits", {})
    if (
        not isinstance(limits, Mapping)
        or set(limits) - {"max_runtime_seconds"}
        or (
            "max_runtime_seconds" in limits
            and (
                isinstance(limits["max_runtime_seconds"], bool)
                or not isinstance(limits["max_runtime_seconds"], (int, float))
                or not math.isfinite(limits["max_runtime_seconds"])
                or limits["max_runtime_seconds"] <= 0
            )
        )
    ):
        raise PreparationError(
            "resource_limits may contain only a positive finite max_runtime_seconds"
        )
    _strict_json(value)


def _loads(content: bytes) -> Any:
    try:
        return json.loads(content.decode("utf-8"), object_pairs_hook=_unique_pairs)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise PreparationError("Manifest draft is not strict UTF-8 JSON") from exc


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _strict_json(value: Any) -> None:
    try:
        json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise PreparationError("manifest must contain strict JSON values") from exc


def _canonical_json(value: Any) -> str:
    try:
        return json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise PreparationError("manifest must contain strict JSON values") from exc


def _is_hash(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(char in "0123456789abcdef" for char in value)
    )


def _valid_id(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())
