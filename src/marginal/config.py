"""Host-owned TOML configuration for approval policy and local storage."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from marginal.errors import DomainError, ErrorCode


@dataclass(frozen=True, slots=True)
class PinnedManifest:
    id: str
    path: Path
    sha256: str


@dataclass(frozen=True, slots=True)
class MarginalConfig:
    source_path: Path
    workspace_roots: tuple[Path, ...]
    database_path: Path
    approved_manifests: tuple[PinnedManifest, ...]


def load_config(path: str | Path) -> MarginalConfig:
    """Read and validate a host-owned TOML configuration file."""
    source = Path(path).expanduser().resolve()
    try:
        raw = tomllib.loads(source.read_text(encoding="utf-8"))
        roots_raw = raw["workspace_roots"]
        db_raw = raw["database_path"]
        manifests_raw = raw.get("approved_manifests", [])
        if not isinstance(roots_raw, list) or not roots_raw:
            raise ValueError("workspace_roots must be a non-empty array")
        if not isinstance(manifests_raw, list):
            raise TypeError("approved_manifests must be an array of tables")
        roots = tuple(_resolve_path(source.parent, value) for value in roots_raw)
        manifests: list[PinnedManifest] = []
        ids: set[str] = set()
        for item in manifests_raw:
            if not isinstance(item, dict):
                raise TypeError("each approved manifest must be a table")
            manifest_id, manifest_path, digest = (
                item["id"],
                item["path"],
                item["sha256"],
            )
            if (
                not isinstance(manifest_id, str)
                or not manifest_id
                or manifest_id in ids
            ):
                raise ValueError("manifest IDs must be unique non-empty strings")
            if (
                not isinstance(digest, str)
                or len(digest) != 64
                or any(c not in "0123456789abcdef" for c in digest)
            ):
                raise ValueError(
                    "manifest sha256 must be 64 lowercase hexadecimal characters"
                )
            ids.add(manifest_id)
            manifests.append(
                PinnedManifest(
                    manifest_id, _resolve_path(source.parent, manifest_path), digest
                )
            )
        return MarginalConfig(
            source, roots, _resolve_path(source.parent, db_raw), tuple(manifests)
        )
    except (OSError, KeyError, TypeError, ValueError, tomllib.TOMLDecodeError) as exc:
        raise DomainError(
            ErrorCode.INVALID_ARGUMENT, "Invalid host configuration"
        ) from exc


def _resolve_path(base: Path, value: Any) -> Path:
    if not isinstance(value, str) or not value:
        raise ValueError("configured paths must be non-empty strings")
    path = Path(value).expanduser()
    return (base / path).resolve() if not path.is_absolute() else path.resolve()
