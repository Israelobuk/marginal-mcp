"""Resolve approved workloads into immutable, verified byte snapshots."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

from marginal.config import MarginalConfig
from marginal.errors import DomainError, ErrorCode

MAX_ARTIFACT_BYTES = 64 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class ApprovedSnapshot:
    workload_id: str
    candidate_id: str
    configuration: Mapping[str, Any]
    manifest_hash: str
    artifacts: Mapping[str, bytes]
    data: bytes
    data_artifacts: Mapping[str, bytes]
    dependencies: bytes
    dependency_artifacts: Mapping[str, bytes]
    data_hash: str
    dependency_hash: str
    candidate_hash: str
    manifest_bytes: bytes


class ApprovalRegistry:
    """Host policy registry; callers can select IDs but cannot approve paths."""

    def __init__(self, config: MarginalConfig) -> None:
        self._config = config
        self._pins = {pin.id: pin for pin in config.approved_manifests}

    def approve_candidate(
        self, workload_id: str, candidate_id: str, configuration: Mapping[str, Any]
    ) -> ApprovedSnapshot:
        pin = self._pins.get(workload_id)
        if pin is None:
            raise DomainError(ErrorCode.NOT_APPROVED, "Workload is not host-approved")
        manifest_path = self._checked_path(pin.path)
        manifest_bytes = self._read_checked(manifest_path)
        checked_bytes = {manifest_path: manifest_bytes}
        manifest_hash = _sha256(manifest_bytes)
        if manifest_hash != pin.sha256:
            raise DomainError(
                ErrorCode.ARTIFACT_CHANGED, "Approved manifest content changed"
            )
        try:
            manifest = json.loads(manifest_bytes)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "Approved manifest is invalid JSON"
            ) from exc
        if not isinstance(manifest, dict) or manifest.get("workload_id") != workload_id:
            raise DomainError(
                ErrorCode.NOT_APPROVED, "Manifest workload ID does not match host pin"
            )
        candidates = manifest.get("candidates")
        if not isinstance(candidates, dict) or candidate_id not in candidates:
            raise DomainError(
                ErrorCode.NOT_APPROVED, "Candidate is not approved for this workload"
            )
        allowed = manifest.get("configurations", {}).get(candidate_id, {})
        if not _configuration_allowed(configuration, allowed):
            raise DomainError(
                ErrorCode.NOT_APPROVED, "Candidate configuration is not approved"
            )

        artifacts: dict[str, bytes] = {}
        for rel_path, expected_hash in _artifact_refs(candidates[candidate_id]):
            safe_path = self._checked_child(manifest_path.parent, rel_path)
            artifacts[rel_path] = self._read_pinned(
                safe_path, expected_hash, checked_bytes
            )
        data_refs = _artifact_refs(manifest.get("data"))
        data_artifacts = {
            rel: self._read_pinned(
                self._checked_child(manifest_path.parent, rel), digest, checked_bytes
            )
            for rel, digest in data_refs
        }
        data_bytes = b"".join(data_artifacts[name] for name in sorted(data_artifacts))
        dep_ref = manifest.get("dependencies", [])
        dependency_artifacts = {
            rel: self._read_pinned(
                self._checked_child(manifest_path.parent, rel), digest, checked_bytes
            )
            for rel, digest in ([] if dep_ref == [] else _artifact_refs(dep_ref))
        }
        dependencies = b"".join(
            dependency_artifacts[name] for name in sorted(dependency_artifacts)
        )
        candidate_hash = _hash_parts(artifacts)
        execution = manifest.get("execution", {}).get(candidate_id)
        if execution is not None:
            try:
                execution_bytes = json.dumps(
                    execution,
                    ensure_ascii=False,
                    allow_nan=False,
                    separators=(",", ":"),
                    sort_keys=True,
                ).encode("utf-8", errors="strict")
            except (TypeError, ValueError, UnicodeError) as exc:
                raise DomainError(
                    ErrorCode.INVALID_ARGUMENT,
                    "Execution configuration is not strict JSON",
                ) from exc
            candidate_hash = hashlib.sha256(
                bytes.fromhex(candidate_hash) + execution_bytes
            ).hexdigest()
        return ApprovedSnapshot(
            workload_id,
            candidate_id,
            _freeze(dict(configuration)),
            manifest_hash,
            MappingProxyType(artifacts),
            data_bytes,
            MappingProxyType(data_artifacts),
            dependencies,
            MappingProxyType(dependency_artifacts),
            _hash_parts(data_artifacts),
            _hash_parts(dependency_artifacts),
            candidate_hash,
            manifest_bytes,
        )

    def _checked_path(self, path: Path) -> Path:
        try:
            resolved = path.resolve(strict=True)
        except OSError as exc:
            raise DomainError(
                ErrorCode.ARTIFACT_CHANGED, "Approved artifact is unavailable"
            ) from exc
        if not _contained(resolved, self._config.workspace_roots):
            raise DomainError(
                ErrorCode.NOT_APPROVED,
                "Approved path is outside configured workspace roots",
            )
        return resolved

    def _checked_child(self, base: Path, value: str) -> Path:
        path = Path(value)
        if not value or path.is_absolute() or ".." in path.parts:
            raise DomainError(
                ErrorCode.NOT_APPROVED, "Manifest artifact path must be relative"
            )
        return self._checked_path(base / path)

    def _read_checked(self, path: Path) -> bytes:
        safe = self._checked_path(path)
        try:
            with safe.open("rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_ARTIFACT_BYTES:
                    raise DomainError(
                        ErrorCode.NOT_APPROVED,
                        "Approved artifact is not a bounded regular file",
                    )
                content = stream.read(MAX_ARTIFACT_BYTES + 1)
                if len(content) > MAX_ARTIFACT_BYTES:
                    raise DomainError(
                        ErrorCode.NOT_APPROVED,
                        "Approved artifact is not a bounded regular file",
                    )
                return content
        except DomainError:
            raise
        except OSError as exc:
            raise DomainError(
                ErrorCode.ARTIFACT_CHANGED, "Approved artifact is unavailable"
            ) from exc

    def _read_pinned(
        self, path: Path, expected_hash: str, cache: dict[Path, bytes]
    ) -> bytes:
        safe = self._checked_path(path)
        value = cache.get(safe)
        if value is None:
            value = self._read_checked(safe)
            cache[safe] = value
        if _sha256(value) != expected_hash:
            raise DomainError(
                ErrorCode.ARTIFACT_CHANGED, "Approved artifact content changed"
            )
        return value


def _contained(path: Path, roots: tuple[Path, ...]) -> bool:
    return any(path == root or root in path.parents for root in roots)


def _configuration_allowed(candidate: Mapping[str, Any], allowed: Any) -> bool:
    if not isinstance(candidate, Mapping) or not isinstance(allowed, dict):
        return False
    if set(candidate) != set(allowed):
        return False
    for key, value in candidate.items():
        choices = allowed[key]
        if (
            not isinstance(choices, list)
            or not choices
            or not any(_json_equal(value, option) for option in choices)
        ):
            return False
    return True


def _json_equal(left: Any, right: Any) -> bool:
    try:
        return json.dumps(
            left, sort_keys=True, separators=(",", ":"), allow_nan=False
        ) == json.dumps(right, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        return False


def _freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


def _artifact_ref(value: Any) -> tuple[str, str]:
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("path"), str)
        or not isinstance(value.get("sha256"), str)
        or len(value["sha256"]) != 64
        or any(char not in "0123456789abcdef" for char in value["sha256"])
    ):
        raise DomainError(
            ErrorCode.INVALID_ARGUMENT,
            "Artifact reference requires a path and pinned sha256",
        )
    return value["path"], value["sha256"]


def _artifact_refs(value: Any) -> list[tuple[str, str]]:
    if isinstance(value, list):
        refs = [_artifact_ref(item) for item in value]
        if not refs or len({name for name, _ in refs}) != len(refs):
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT,
                "Artifact reference list must be non-empty and unique",
            )
        return refs
    return [_artifact_ref(value)]


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _hash_parts(parts: Mapping[str, bytes]) -> str:
    digest = hashlib.sha256()
    for name, value in sorted(parts.items()):
        name_bytes = name.encode("utf-8")
        digest.update(len(name_bytes).to_bytes(8, "big"))
        digest.update(name_bytes)
        digest.update(len(value).to_bytes(8, "big"))
        digest.update(value)
    return digest.hexdigest()
